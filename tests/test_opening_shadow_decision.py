import asyncio
import importlib
import json
import sys
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from threading import Event

import pytest
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve


@pytest.fixture
def shadow(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_opening_shadow_decision")


def test_cutoff_writer_keeps_the_first_decision_across_a_retry(shadow, monkeypatch, tmp_path):
    publication = importlib.import_module("opening_receipt_publication")
    session = date(2026, 12, 7)
    opening, _ = shadow.opening_bounds(session, minutes=shadow.MODEL_MINUTES)
    cutoff = opening + shadow.MODEL_MINUTES * shadow.MINUTE
    tick = timedelta(microseconds=1)
    clock = cutoff - tick
    root = tmp_path.resolve()
    monkeypatch.setattr(shadow, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "now_utc", lambda: clock)
    assert shadow.run_due(root, session) == {"status": "outside_decision_window"}
    assert not (root / shadow.ARCHIVE).exists()

    path = shadow.opening_archive(root, session, shadow.MODEL_MINUTES) / "attempt"
    path.mkdir(parents=True)
    shadow.write_json(
        path / shadow.CAPTURE_START_FILE,
        {
            "session_date_et": session.isoformat(),
            "feed": shadow.FEED,
            "started_at": (opening - shadow.MINUTE).isoformat(),
        },
    )
    tail = path / "frames.jsonl"
    tail.write_text("unrelated bytes that follow the committed prefix\n")
    prefix = importlib.import_module("probe_alpaca_stream").CutoffPrefix(cutoff)
    observed = cutoff + tick
    shadow.write_json(
        path / shadow.LIVE_CUTOFF_FILE,
        prefix.snapshot(session, opening, observed, shadow.MODEL_MINUTES),
    )
    assert shadow.read_prefix(root, session, cutoff) == {"status": "pending"}
    clock = observed
    entry = shadow.run_due(root, session)
    assert entry["evidence"]["status"] == "verified"
    assert entry["evidence"]["initial_bars_by_symbol"] == {"XLF": 0, "SPY": 0}
    assert entry["decision"]["visible_data_hash"] == sha256(b"").hexdigest()
    assert entry["decision"]["no_trade_reason"] == "opening_bars_unavailable"
    assert entry["decision"]["proposed_side"] == "none"
    assert shadow.stamp(entry["decision"]["available_at"]) == observed
    assert entry["published_at_utc"] == observed.isoformat()

    clock += timedelta(minutes=4)
    monkeypatch.setattr(
        shadow, "read_prefix", lambda *_: pytest.fail("Retry inspected new evidence")
    )
    assert shadow.run_due(root, session) == entry


def test_missing_cutoff_prefix_still_records_an_abstention(shadow, monkeypatch, tmp_path):
    publication = importlib.import_module("opening_receipt_publication")
    session = date(2026, 12, 8)
    opening, deadline = shadow.opening_bounds(session, minutes=shadow.MODEL_MINUTES)
    clock = opening + shadow.MODEL_MINUTES * shadow.MINUTE
    monkeypatch.setattr(shadow, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "now_utc", lambda: clock)

    def wait(_):
        nonlocal clock
        clock = deadline

    monkeypatch.setattr(shadow, "sleep", wait)
    entry = shadow.run_due(tmp_path.resolve(), session)
    assert entry["evidence"] == {"status": "unavailable"}
    assert entry["decision"]["no_trade_reason"] == "opening_cutoff_unavailable"
    assert entry["decision"]["proposed_side"] == "none"
    assert entry["published_at_utc"] == deadline.isoformat()


def test_keepalive_records_a_reply_without_market_messages_and_resets_on_reconnect(shadow):
    transport = importlib.import_module("opening_transport_clock")

    async def quiet_connection(socket):
        await socket.wait_closed()

    async def read_keepalive():
        async with serve(quiet_connection, "127.0.0.1", 0, ping_interval=None) as server:
            port = server.sockets[0].getsockname()[1]
            async with connect(
                f"ws://127.0.0.1:{port}",
                create_connection=transport.KeepaliveConnection,
                ping_interval=0.01,
                proxy=None,
            ) as client:
                subscribed = shadow.now_utc()
                client.keepalive_samples = []
                async with asyncio.timeout(3):
                    while not any(
                        "pong_observed_at_utc" in item for item in client.keepalive_samples
                    ):
                        await asyncio.sleep(0.002)
                cutoff = shadow.now_utc() + timedelta(microseconds=1)
                return subscribed, cutoff, client.keepalive_samples.copy()

    subscribed, cutoff, samples = asyncio.run(read_keepalive())
    first = subscribed.isoformat()
    epochs = [{"subscription_at_utc": first, "samples": samples}]
    prefix = transport.transport_prefix(epochs, cutoff)
    evidence = transport.transport_at_cutoff(prefix, [subscribed], first, cutoff)
    assert evidence["last_reply"]["round_trip_ns"] >= 0
    assert shadow.stamp(evidence["last_reply"]["pong_observed_at_utc"]) >= subscribed

    assert transport.transport_at_cutoff(prefix, [subscribed], None, cutoff) == {
        "status": "no_active_subscription"
    }
    second = cutoff.isoformat()
    prefix.append({"subscription_at_utc": second, "samples": []})
    assert transport.transport_at_cutoff(prefix, [subscribed, cutoff], second, cutoff) == {
        "status": "awaiting_sample",
        "subscription_at_utc": second,
    }


@pytest.mark.parametrize("fail_publication", [False, True])
def test_h1_reader_uses_the_published_cutoff_and_reconciles_the_45_minute_archive(
    shadow, monkeypatch, tmp_path, fail_publication
):
    probe = importlib.import_module("probe_alpaca_stream")
    publication = importlib.import_module("opening_receipt_publication")
    session = date(2026, 12, 11)
    opening, deadline = probe.opening_bounds(session, minutes=probe.RESEARCH_MINUTES)
    cutoff = opening + probe.H1_ENTRY_MINUTES * probe.MINUTE
    tick = timedelta(microseconds=1)
    root = tmp_path.resolve()
    archive = probe.opening_archive(root, session, probe.RESEARCH_MINUTES) / "iex-test"
    archive.mkdir(parents=True)

    class Clock(datetime):
        current = opening - probe.MINUTE

        @classmethod
        def now(cls, _):
            return cls.current

    checkpoint_written = Event()

    async def run_capture():
        before = Clock.current
        channels = probe.requested_channels(True, True, include_quotes=True)
        messages = [
            (before, [{"T": "success", "msg": "connected"}]),
            (before, [{"T": "success", "msg": "authenticated"}]),
            (opening, [{"T": "subscription", **channels}]),
        ]
        for offset in range(probe.RESEARCH_MINUTES):
            start = opening + offset * probe.MINUTE
            received = start + probe.MINUTE + tick
            messages.append(
                (
                    received,
                    [
                        {
                            "T": "b",
                            "S": symbol,
                            "t": start.isoformat(),
                            "o": 100,
                            "h": 101,
                            "l": 99,
                            "c": 100,
                            "v": 10,
                        }
                        for symbol in probe.SYMBOLS
                    ],
                )
            )
        quote = {
            "T": "q",
            "S": "XLF",
            "t": (cutoff - 2 * tick).isoformat(),
            "bx": "V",
            "bp": 99,
            "bs": 5,
            "ax": "V",
            "ap": 101,
            "as": 5,
        }
        halt = {"T": "s", "S": "XLF", "z": "B", "sc": "2", "t": quote["t"]}
        messages.extend(
            [
                (
                    cutoff - 3 * tick,
                    [{**quote, "S": "SPY", "t": (cutoff - 4 * tick).isoformat()}],
                ),
                (cutoff - tick, [quote, halt, {**quote, "S": "SPY", "ap": 98}]),
                (cutoff, [{**quote, "t": cutoff.isoformat(), "bp": 100}]),
                (cutoff + 2 * tick, [{**halt, "sc": "3", "t": (cutoff + tick).isoformat()}]),
                (cutoff + 4 * tick, [{**quote, "t": (cutoff + 3 * tick).isoformat()}]),
            ]
        )
        messages.sort(key=lambda item: item[0])
        messages.append((deadline + tick, [{"T": "q"}]))

        class Stream:
            frames = iter(messages)

            def __init__(self, *, record_transport):
                assert record_transport

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                pass

            async def send(self, _):
                pass

            async def recv(self):
                if Clock.current == cutoff:
                    assert await asyncio.to_thread(checkpoint_written.wait, 5)
                if Clock.current == cutoff + 4 * tick:
                    tape = (archive / probe.QUOTE_FRAMES_FILE).read_bytes()
                    frame = json.loads(tape.splitlines()[-1])
                    assert frame["received_at"] == Clock.current.isoformat()
                    assert frame["subscription_at_utc"] == opening.isoformat()
                    assert not (archive / "manifest.json").exists()
                Clock.current, payload = next(self.frames)
                if Clock.current == cutoff - 3 * tick:
                    self.keepalive_samples.append(
                        {
                            "ping_started_at_utc": (cutoff - timedelta(seconds=2)).isoformat(),
                            "pong_observed_at_utc": (cutoff - timedelta(seconds=1)).isoformat(),
                            "round_trip_ns": 1_000_000_000,
                        }
                    )
                if Clock.current == cutoff - tick:
                    self.keepalive_samples.append(
                        {"ping_started_at_utc": Clock.current.isoformat()}
                    )
                if Clock.current == cutoff + tick:
                    self.keepalive_samples[-1].update(
                        pong_observed_at_utc=Clock.current.isoformat(), round_trip_ns=2_000
                    )
                return json.dumps(payload)

        monkeypatch.setattr(probe, "websocket", Stream)
        return await probe.capture(
            archive,
            session,
            opening,
            deadline,
            probe.Credentials("key", "secret"),
            minutes=probe.RESEARCH_MINUTES,
            include_quotes=True,
            include_updates=True,
            include_status=True,
            record_frame_commits=True,
            record_h1_entry_cutoff=True,
        )

    monkeypatch.setattr(probe, "datetime", Clock)
    publication_clock = None
    monkeypatch.setattr(publication, "now_utc", lambda: publication_clock or Clock.current)
    if fail_publication:

        def fail(*_):
            checkpoint_written.set()
            raise OSError("test checkpoint publication failure")

        monkeypatch.setattr(probe, "publish_timed_report", fail)
    else:

        def publish_checkpoint(path, receipt):
            nonlocal publication_clock
            synced = receipt["market_context"]["quote_prefix_fsync_return_at_utc"]
            publication_clock = shadow.stamp(synced) + tick
            try:
                publication.publish_timed_report(path, receipt)
            finally:
                checkpoint_written.set()

        monkeypatch.setattr(probe, "publish_timed_report", publish_checkpoint)
    assert asyncio.run(run_capture()) == 0
    legacy = importlib.import_module("verify_alpaca_stream").verify_attempt(
        archive,
        session,
        opening,
        deadline,
        minutes=probe.RESEARCH_MINUTES,
    )
    assert legacy["status"] == "verified" and "live_cutoff_observation" not in legacy
    if fail_publication:
        raw_manifest = (archive / "manifest.json").read_bytes()
        manifest = json.loads(raw_manifest)
        assert manifest["h1_entry_cutoff_sha256"] is None
        assert manifest["h1_entry_publication_error"] == "test checkpoint publication failure"
        _, decision_deadline = probe.opening_bounds(session, minutes=probe.H1_ENTRY_MINUTES)
        before_finish = shadow.reconcile_h1(root, session, deadline)
        assert before_finish["handoff"]["status"] == "capture_manifest_unavailable"
        after_finish = shadow.reconcile_h1(root, session, Clock.current)
        assert after_finish["status"] == "requires_review"
        assert after_finish["handoff"] == {
            "status": "publisher_failed",
            "publication_error": "test checkpoint publication failure",
            "capture_finished_at_utc": Clock.current.isoformat(),
            "manifest_sha256": sha256(raw_manifest).hexdigest(),
            "decision_deadline_utc": decision_deadline.isoformat(),
            "reader_checked_at_utc": None,
        }
        legacy = shadow.reconcile_h1(root, session, Clock.current, legacy=True)
        assert legacy["scope"] == shadow.H1_LEGACY_AUDIT_SCOPE
        assert "handoff" not in legacy
        return
    receipt_path = archive / probe.H1_ENTRY_CUTOFF_FILE
    _, available = publication.read_timed_report(receipt_path, Clock.current)
    assert shadow.read_prefix(root, session, available - tick, shadow.H1_ENTRY) == {
        "status": "pending"
    }
    report = shadow.read_prefix(root, session, available, shadow.H1_ENTRY)
    assert report["cutoff_at_utc"] == cutoff.isoformat()
    assert report["checkpoint_available_at_utc"] == available.isoformat()
    assert report["initial_bars_by_symbol"] == {"XLF": 30, "SPY": 30}
    assert not report["complete_initial_grid"]
    assert report["frames_prefix_bytes"] < (archive / "frames.jsonl").stat().st_size
    assert report["market_context"]["quote_frame_count"] == 2
    assert report["market_context"]["quote_subscription_in_frames"]
    assert report["quote_evidence_at_cutoff"]["connection_state"] == "subscribed"
    assert report["quote_evidence_at_cutoff"]["symbols"]["XLF"] == {
        "quote_event_at_utc": (cutoff - 2 * tick).isoformat(),
        "first_receipt_at_utc": (cutoff - tick).isoformat(),
        "event_age_ns": 2000,
        "event_in_completed_minute": True,
        "status": "two_sided_quote",
        "bid": "99",
        "ask": "101",
        "spread_bps": "200",
    }
    assert report["quote_evidence_at_cutoff"]["symbols"]["SPY"]["status"] == "unusable_quote"
    assert report["trading_status_at_cutoff"]["symbols"]["XLF"]["state"] == "exchange_halt"
    assert report["transport_evidence_at_cutoff"] == {
        "status": "ping_pending",
        "subscription_at_utc": opening.isoformat(),
        "last_ping_started_at_utc": (cutoff - tick).isoformat(),
        "last_reply_age_us": 1_000_000,
        "last_reply": {
            "ping_started_at_utc": (cutoff - timedelta(seconds=2)).isoformat(),
            "pong_observed_at_utc": (cutoff - timedelta(seconds=1)).isoformat(),
            "round_trip_ns": 1_000_000_000,
        },
    }
    monkeypatch.setattr(shadow, "now_utc", lambda: publication_clock)
    decision = shadow.run_due(root, session, shadow.H1_ENTRY)
    assert decision["decision"]["no_trade_reason"] == "opening_bars_unavailable"
    assert decision["decision"]["proposed_side"] == "none"
    assert decision["visible_data_hash_basis"] == "h1_cutoff_receipt_sha256"
    assert decision["decision"]["visible_data_hash"] == report["receipt_sha256"]
    assert decision["market_readiness"] == {
        "status": "blocked",
        "order_symbol": "XLF",
        "blockers": {
            "opening_bar_grid": "incomplete_or_ambiguous",
            "order_symbol_exchange_status": "exchange_halt",
        },
        "unreviewed_limits": [
            "max_quote_age_seconds",
            "max_spread_bps",
            "heartbeat_timeout_seconds",
        ],
    }
    assert decision["evidence"]["receipt_sha256"] == report["receipt_sha256"]
    assert not (root / shadow.ARCHIVE).exists()
    before = shadow.reconcile_h1(root, session, available - tick)
    assert before["status"] == "pending" and before["decision"] == {"status": "pending"}
    publication_clock = Clock.current
    assert shadow.run_due(root, session, shadow.H1_ENTRY) == decision
    archived = shadow.verify_entry_after_capture(root, session, Clock.current)
    assert archived["archive_verification"] == "verified"
    reconciled = shadow.reconcile_h1(root, session, Clock.current)
    assert reconciled["status"] == "reproduced"
    assert reconciled["decision"]["evidence_checked_at_utc"] == available.isoformat()
    assert reconciled["decision"]["published_by_deadline"]
    assert reconciled["decision"]["deadline_status"] == "on_time"
    assert reconciled["decision"]["publication_confirmed_at_utc"] == available.isoformat()
    assert reconciled["decision"]["cutoff_receipt_sha256"] == archived["receipt_sha256"]
    assert reconciled["decision"]["market_readiness"] == decision["market_readiness"]
    assert reconciled["handoff"]["status"] == "checkpoint_available"
    assert reconciled["handoff"]["checkpoint_observed_at_utc"] == cutoff.isoformat()
    assert reconciled["handoff"]["checkpoint_available_at_utc"] == available.isoformat()
    assert reconciled["handoff"]["reader_checked_at_utc"] == available.isoformat()
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "observe_opening_shadow_decision.py",
            "reconcile-h1",
            "--session",
            session.isoformat(),
            "--root",
            str(root),
            "--retain",
        ],
    )
    assert shadow.main() == 0
    directory = root / shadow.H1_ENTRY.archive / session.isoformat() / "reconciliation"
    path = directory / f"{Clock.current:%Y%m%dT%H%M%S%fZ}.json"
    assert publication.read_timed_report(path, Clock.current - tick) is None
    raw, _ = publication.read_timed_report(path, Clock.current)
    assert json.loads(raw) == reconciled

    quote_path = archive / probe.QUOTE_FRAMES_FILE
    original_quotes = quote_path.read_bytes()
    quote_path.write_bytes(original_quotes + b"\n")
    assert shadow.read_prefix(root, session, available, shadow.H1_ENTRY) == report
    with pytest.raises(ValueError, match="quote archive differs"):
        shadow.verify_entry_after_capture(root, session, Clock.current)
    quote_path.write_bytes(b"!" + original_quotes[1:])
    invalid = shadow.read_prefix(root, session, available, shadow.H1_ENTRY)
    assert invalid == {
        "status": "invalid",
        "reason": "H1 quote prefix checksum or boundary mismatch",
    }
    quote_path.write_bytes(original_quotes)

    manifest = archive / "manifest.json"
    completed = manifest.read_bytes()
    changed = json.loads(completed)
    changed["h1_transport_epochs"][0]["samples"][0]["round_trip_ns"] += 1
    manifest.write_text(json.dumps(changed))
    with pytest.raises(ValueError, match="keepalive prefix differs"):
        shadow.verify_entry_after_capture(root, session, Clock.current)
    corrupt = {**json.loads(completed), "h1_entry_publication_sha256": "0" * 64}
    manifest.write_text(json.dumps(corrupt))
    with pytest.raises(ValueError, match="differ from the completed capture manifest"):
        shadow.verify_entry_after_capture(root, session, Clock.current)
    isolated = shadow.reconcile_h1(root, session, Clock.current)
    assert isolated["status"] == "requires_review"
    assert isolated["capture"]["status"] == "invalid"
    assert isolated["decision"]["status"] == "reproduced"
    manifest.write_bytes(completed)

    decision_path = root / shadow.H1_ENTRY.archive / session.isoformat() / "decision.json"
    marker = publication.marker_for(decision_path)
    previous = shadow.replace(shadow.H1_ENTRY, scope=shadow.H1_PREVIOUS_SCOPE)
    code_hash = sha256(b"older reader bundle").hexdigest()
    older = shadow.decision_record(
        session, cutoff, report, available, previous, available, code_version=code_hash
    )
    for changed in (older, {**older, "market_readiness": decision["market_readiness"]}):
        decision_path.write_text(json.dumps(changed))
        metadata = json.loads(marker.read_bytes())
        metadata["report_sha256"] = sha256(decision_path.read_bytes()).hexdigest()
        marker.write_text(json.dumps(metadata))
        outcome = shadow.reconcile_h1(root, session, Clock.current)["decision"]
        assert outcome["status"] == ("reproduced" if changed is older else "invalid")

    stripped = {
        key: value
        for key, value in decision.items()
        if key
        not in {
            "published_at_utc",
            "publication_confirmed_at_utc",
            "deadline_status",
            "market_readiness",
        }
    }
    decision_path.write_text(json.dumps(stripped))
    metadata["report_sha256"] = sha256(decision_path.read_bytes()).hexdigest()
    marker.write_text(json.dumps(metadata))
    assert shadow.reconcile_h1(root, session, Clock.current)["decision"]["status"] == "invalid"


def test_market_readiness_reports_order_symbol_and_threshold_review(shadow):
    evidence = {
        "status": "verified",
        "complete_initial_grid": True,
        "quote_evidence_at_cutoff": {
            "connection_state": "subscribed",
            "continuous_subscription_from_open": True,
            "symbols": {"XLF": {"status": "two_sided_quote"}, "SPY": {"status": "unusable_quote"}},
            "event_after_receipt_count": {"XLF": 0, "SPY": 1},
        },
        "trading_status_at_cutoff": {"symbols": {"XLF": {"state": "resumed"}}},
        "transport_evidence_at_cutoff": {
            "status": "reply_observed",
            "last_reply": {"round_trip_ns": 1000},
        },
    }
    report = shadow.market_readiness(evidence)
    assert report["status"] == "awaiting_limit_review"
    assert report["blockers"] == {}
    evidence["quote_evidence_at_cutoff"]["continuous_subscription_from_open"] = False
    assert shadow.market_readiness(evidence)["blockers"] == {
        "subscription_continuity": "continuous_opening_subscription_unverified",
    }
    prior = shadow.saved_checkpoint({"scope": shadow.H1_DEADLINE_SCOPE}, shadow.H1_ENTRY)
    session = date(2026, 12, 11)
    opening, deadline = shadow.opening_bounds(session, minutes=shadow.H1_ENTRY.input_minutes)
    cutoff = opening + shadow.H1_ENTRY.input_minutes * shadow.MINUTE
    evidence.update(frames_prefix_sha256="1" * 64, receipt_sha256="2" * 64)
    current = shadow.decision_record(
        session, cutoff, evidence, cutoff, shadow.H1_ENTRY, deadline=deadline
    )
    assert current["decision"]["no_trade_reason"] == "opening_market_evidence_blocked"
    older = shadow.decision_record(session, cutoff, evidence, cutoff, prior, deadline=deadline)
    assert older["decision"]["no_trade_reason"] == "observation_only"
    assert older["decision_deadline_utc"] == current["decision_deadline_utc"]
    assert older["market_readiness"]["status"] == "awaiting_limit_review"
    evidence["quote_evidence_at_cutoff"]["continuous_subscription_from_open"] = True
    evidence["quote_evidence_at_cutoff"]["symbols"]["XLF"]["status"] = "conflicting_quotes"
    evidence["quote_evidence_at_cutoff"]["event_after_receipt_count"]["XLF"] = 1
    evidence["trading_status_at_cutoff"]["symbols"]["XLF"]["state"] = "exchange_status_unverified"
    evidence["transport_evidence_at_cutoff"] = {"status": "ping_pending"}
    assert shadow.market_readiness(evidence)["blockers"] == {
        "order_symbol_quote": "conflicting_quotes",
        "order_symbol_quote_clock": "exchange_time_after_receipt",
        "order_symbol_exchange_status": "exchange_status_unverified",
        "transport_reply": "ping_pending",
    }


def test_h1_cutoff_excludes_a_connection_lost_before_slow_teardown(shadow, monkeypatch, tmp_path):
    probe = importlib.import_module("probe_alpaca_stream")
    publication = importlib.import_module("opening_receipt_publication")
    session = date(2026, 12, 11)
    opening, deadline = probe.opening_bounds(session, minutes=probe.RESEARCH_MINUTES)
    cutoff = opening + probe.H1_ENTRY_MINUTES * probe.MINUTE
    tick = timedelta(milliseconds=1)
    failed = cutoff - tick
    root = tmp_path.resolve()
    archive = probe.opening_archive(root, session, probe.RESEARCH_MINUTES) / "disconnected"
    archive.mkdir(parents=True)

    class Clock(datetime):
        current = opening - probe.MINUTE

        @classmethod
        def now(cls, _):
            return cls.current

    quote = {
        "T": "q",
        "S": "XLF",
        "t": (failed - 2 * tick).isoformat(),
        "bx": "V",
        "bp": 99,
        "bs": 5,
        "ax": "V",
        "ap": 101,
        "as": 5,
    }
    channels = [{"T": "subscription", **probe.requested_channels(True, True, include_quotes=True)}]

    class Stream:
        def __init__(self, first):
            self.first = first
            self.frames = iter([quote] if first else [])

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            if self.first:
                Clock.current = cutoff + tick

        async def recv(self):
            payload = next(self.frames, None)
            if payload is not None:
                Clock.current = failed - tick
                return json.dumps([payload])
            if self.first:
                Clock.current = failed
                raise OSError("injected connection loss")
            Clock.current = deadline + tick
            return json.dumps([quote])

    async def subscribe(stream, *_args, **_kwargs):
        Clock.current = opening if stream.first else cutoff + 2 * tick
        return {"received_at": Clock.current.isoformat(), "raw": json.dumps(channels)}

    streams = iter([Stream(True), Stream(False)])
    monkeypatch.setattr(probe, "datetime", Clock)
    monkeypatch.setattr(probe, "websocket", lambda **_: next(streams))
    monkeypatch.setattr(probe, "subscribe", subscribe)
    monkeypatch.setattr(publication, "now_utc", lambda: Clock.current)
    assert (
        asyncio.run(
            probe.capture(
                archive,
                session,
                opening,
                deadline,
                probe.Credentials("key", "secret"),
                minutes=probe.RESEARCH_MINUTES,
                include_updates=True,
                include_status=True,
                include_quotes=True,
                record_frame_commits=True,
                record_h1_entry_cutoff=True,
            )
        )
        == 1
    )

    manifest = json.loads((archive / "manifest.json").read_bytes())
    assert manifest["status_interruptions_at"] == [failed.isoformat()]
    assert len(manifest["subscriptions_at"]) == 2
    report = shadow.verify_entry_after_capture(root, session, Clock.current)
    assert report["archive_verification"] == "verified"
    assert report["market_context"]["status_interruptions_at"] == [failed.isoformat()]
    quotes = report["quote_evidence_at_cutoff"]
    assert quotes["connection_state"] == "no_active_subscription"
    assert quotes["symbols"]["XLF"]["status"] == "no_visible_quote"
    assert report["transport_evidence_at_cutoff"] == {"status": "no_active_subscription"}


def test_h1_reconciliation_keeps_a_late_receipt_out_of_the_saved_abstention(
    shadow, monkeypatch, tmp_path
):
    probe = importlib.import_module("probe_alpaca_stream")
    publication = importlib.import_module("opening_receipt_publication")
    session = date(2026, 12, 11)
    opening, deadline = probe.opening_bounds(session, minutes=probe.H1_ENTRY_MINUTES)
    cutoff = opening + probe.H1_ENTRY_MINUTES * probe.MINUTE
    root = tmp_path.resolve()
    clock = cutoff
    monkeypatch.setattr(shadow, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "now_utc", lambda: clock)

    def wait(_):
        nonlocal clock
        clock = deadline

    monkeypatch.setattr(shadow, "sleep", wait)
    saved = shadow.run_due(root, session, shadow.H1_ENTRY)
    assert saved["evidence_checked_at_utc"] == cutoff.isoformat()
    assert saved["decision"]["no_trade_reason"] == "opening_cutoff_unavailable"
    assert saved["market_readiness"]["blockers"] == {"cutoff_receipt": "unavailable"}
    assert saved["visible_data_hash_basis"] == "empty_evidence_sha256"

    path = probe.opening_archive(root, session, probe.RESEARCH_MINUTES) / "late"
    path.mkdir(parents=True)
    shadow.write_json(
        path / probe.CAPTURE_START_FILE,
        {
            "session_date_et": session.isoformat(),
            "feed": probe.FEED,
            "started_at": (opening - probe.MINUTE).isoformat(),
        },
    )
    (path / "frames.jsonl").write_bytes(b"")
    clock += timedelta(microseconds=1)
    receipt = probe.CutoffPrefix(cutoff).snapshot(session, opening, clock, probe.H1_ENTRY_MINUTES)
    publication.publish_timed_report(path / probe.H1_ENTRY_CUTOFF_FILE, receipt)

    report = shadow.reconcile_h1(root, session, clock)
    assert report["status"] == "requires_review"
    assert shadow.reconcile_h1(root, session, clock, legacy=True)["status"] == (
        "abstention_reproduced"
    )
    assert report["capture"]["status"] == "verified"
    assert report["decision"]["evidence_status"] == "unavailable"
    assert report["decision"]["cutoff_receipt_sha256"] is None
    assert report["handoff"] == {
        "status": "checkpoint_late",
        "checkpoint_observed_at_utc": clock.isoformat(),
        "checkpoint_available_at_utc": clock.isoformat(),
        "decision_deadline_utc": deadline.isoformat(),
        "reader_checked_at_utc": cutoff.isoformat(),
    }

    decision_path = root / shadow.H1_ENTRY.archive / session.isoformat() / "decision.json"
    raw = json.loads(decision_path.read_bytes())
    raw["decision"]["no_trade_reason"] = "observation_only"
    decision_path.write_text(json.dumps(raw))
    marker = publication.marker_for(decision_path)
    metadata = json.loads(marker.read_bytes())
    metadata["report_sha256"] = sha256(decision_path.read_bytes()).hexdigest()
    marker.write_text(json.dumps(metadata))
    assert shadow.reconcile_h1(root, session, clock)["decision"]["status"] == "invalid"


@pytest.mark.parametrize(
    ("delay", "expected"),
    [
        ("processing", "processing_finished_late"),
        ("read_back", "publication_confirmed_late"),
        ("crash", "publication_unconfirmed"),
        ("none", "on_time"),
    ],
)
def test_h1_reconciles_the_deadline_independently_of_verified_evidence(
    shadow, monkeypatch, tmp_path, capsys, delay, expected
):
    publication = importlib.import_module("opening_receipt_publication")
    session = date(2026, 12, 11)
    opening, deadline = shadow.opening_bounds(session, minutes=shadow.H1_ENTRY.input_minutes)
    cutoff = opening + shadow.H1_ENTRY.input_minutes * shadow.MINUTE
    tick = timedelta(microseconds=1)
    started = deadline - tick
    clock = started
    root = tmp_path.resolve()
    monkeypatch.setattr(shadow, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "now_utc", lambda: clock)

    evidence = {
        "status": "verified",
        "observed_at_utc": cutoff.isoformat(),
        "checkpoint_available_at_utc": cutoff.isoformat(),
        "complete_initial_grid": True,
        "frames_prefix_sha256": "1" * 64,
        "receipt_sha256": "2" * 64,
        "quote_evidence_at_cutoff": {
            "connection_state": "subscribed",
            "continuous_subscription_from_open": True,
            "symbols": {"XLF": {"status": "two_sided_quote"}},
        },
        "trading_status_at_cutoff": {"symbols": {"XLF": {"state": "resumed"}}},
        "transport_evidence_at_cutoff": {
            "status": "reply_observed",
            "last_reply": {"round_trip_ns": 1000},
        },
    }

    def read(*_):
        nonlocal clock
        if clock == started and delay != "crash":
            clock = deadline + tick if delay == "processing" else deadline
        return evidence

    monkeypatch.setattr(shadow, "read_prefix", read)
    monkeypatch.setattr(
        shadow,
        "verify_entry_after_capture",
        lambda *_: {**evidence, "archive_verification": "verified"},
    )

    def publish(path, record):
        nonlocal clock
        publication.publish_timed_report(path, record)
        if delay == "crash":
            raise RuntimeError("test process stopped before read-back")
        if delay == "read_back":
            clock = deadline + tick

    monkeypatch.setattr(shadow, "publish_timed_report", publish)
    if delay == "crash":
        with pytest.raises(RuntimeError, match="stopped before read-back"):
            shadow.run_due(root, session, shadow.H1_ENTRY)
        before_deadline = shadow.reconcile_h1(root, session, started)
        assert before_deadline["status"] == "pending"
        assert before_deadline["decision"]["deadline_status"] == "publication_unconfirmed"
        clock = deadline + tick
    else:
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "shadow",
                "run-due",
                "--checkpoint",
                "h1-entry",
                "--root",
                str(root),
                "--session",
                session.isoformat(),
            ],
        )
        assert shadow.main() == (0 if delay == "none" else 3)
        result = json.loads(capsys.readouterr().out)
        assert result["deadline_status"] == expected
        assert result["decision"]["proposed_side"] == "none"
        assert result["decision_deadline_utc"] == deadline.isoformat()
        assert result["evidence_checked_at_utc"] == started.isoformat()
        if delay == "processing":
            assert result["decision"]["no_trade_reason"] == "opening_cutoff_deadline_missed"
            assert result["market_readiness"]["blockers"] == {
                "decision_deadline": "processing_finished_late"
            }
        else:
            assert result["published_at_utc"] == deadline.isoformat()

    audit = shadow.reconcile_h1(root, session, clock)
    assert audit["status"] == ("reproduced" if delay == "none" else "requires_review")
    assert audit["decision"]["status"] == "reproduced"
    assert audit["decision"]["deadline_status"] == expected
    assert audit["decision"]["published_by_deadline"] == (delay == "none")
    if delay == "read_back":
        assert (
            shadow.reconcile_h1(root, session, deadline)["decision"]["deadline_status"]
            == "publication_unconfirmed"
        )
    if delay == "crash":
        monkeypatch.setattr(shadow, "publish_timed_report", publication.publish_timed_report)
        retry = shadow.run_due(root, session, shadow.H1_ENTRY)
        assert retry["published_at_utc"] == started.isoformat()
        assert retry["deadline_status"] == "publication_confirmed_late"
        clock += timedelta(minutes=1)
        assert shadow.run_due(root, session, shadow.H1_ENTRY) == retry

    assert cutoff <= started < deadline


def test_h1_reconciliation_reports_missing_producer_and_reader_after_their_deadlines(
    shadow,
    monkeypatch,
    tmp_path,
):
    publication = importlib.import_module("opening_receipt_publication")
    session = date(2026, 12, 11)
    _, cutoff = shadow.opening_bounds(session, minutes=shadow.RESEARCH_MINUTES)
    result = shadow.reconcile_h1(tmp_path.resolve(), session, cutoff)
    assert result["status"] == "requires_review"
    assert result["capture"] == {"status": "missing_capture"}
    assert result["decision"] == {"status": "missing_publication"}
    monkeypatch.setattr(shadow, "now_utc", lambda: cutoff)
    monkeypatch.setattr(publication, "now_utc", lambda: cutoff)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "observe_opening_shadow_decision.py",
            "reconcile-h1",
            "--session",
            session.isoformat(),
            "--root",
            str(tmp_path),
            "--retain",
        ],
    )
    assert shadow.main() == 3
    directory = tmp_path / shadow.H1_ENTRY.archive / session.isoformat() / "reconciliation"
    (receipt,) = [path for path in directory.glob("*.json") if ".publication" not in path.name]
    raw, _ = publication.read_timed_report(receipt, cutoff)
    assert json.loads(raw) == result

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "shadow",
            "run-due",
            "--checkpoint",
            "h1-entry",
            "--root",
            str(tmp_path),
            "--session",
            session.isoformat(),
        ],
    )
    assert shadow.main() == 3
    assert not (directory.parent / "decision.json").exists()
