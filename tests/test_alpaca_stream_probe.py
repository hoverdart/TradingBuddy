import asyncio
import base64
import hashlib
import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Credentials, Page
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.alpaca_status_projection import StatusReceipt

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_c3_mark_receipts as mark_receipts  # noqa: E402
import audit_employment_cutoffs as employment_cutoffs  # noqa: E402
import audit_iex_opening_arrival_delays as arrival_delays  # noqa: E402
import audit_iex_opening_bar_versions as versions  # noqa: E402
import audit_iex_quote_agreement as quote_agreement  # noqa: E402
import audit_iex_quote_market_conditions as market_conditions  # noqa: E402
import check_iex_opening_availability as opening_batch  # noqa: E402
import check_opening_research_receipts as research_receipts  # noqa: E402
import compare_iex_opening_quotes as quote_reconciliation  # noqa: E402
import employment_entry_stream  # noqa: E402
import observe_employment_entry_quotes as entry_quotes  # noqa: E402
import observe_opening_quote_reader as quote_reader  # noqa: E402
import opening_quote_clock  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402
import probe_alpaca_stream as probe  # noqa: E402
import record_observer_status as status  # noqa: E402
import verify_alpaca_stream as verify  # noqa: E402
import verify_iex_opening_decision_trace as decision_audit  # noqa: E402

BAR_VALUES = {"o": 50, "h": 51, "l": 49, "c": 50, "v": 100}


def test_arrival_respects_bar_end_and_opening_minute_grid():
    opening = datetime(2026, 12, 1, 14, 30, tzinfo=UTC)
    session = opening.date()
    messages = [
        {"T": "b", "S": "XLF", "t": "2026-12-01T14:29:00Z", **BAR_VALUES},
        {"T": "b", "S": "XLF", "t": "2026-12-01T14:30:00Z", **BAR_VALUES},
    ]
    (observation,) = probe.opening_observations(
        json.dumps(messages), messages, opening + timedelta(seconds=59), opening, session
    )
    arrival = probe.arrival_record(observation)
    assert arrival["available_at"] == "2026-12-01T14:31:00+00:00"
    assert arrival["receive_delay_ms"] == -1000
    assert (
        observation.session_date == session and observation.availability_basis == "observed_receipt"
    )

    messages[-1]["t"] = "2026-12-01T14:30:00.000000001Z"
    with pytest.raises(probe.StreamError, match="off the opening minute grid"):
        probe.opening_observations(json.dumps(messages), messages, opening, opening, session)
    messages[-1].update(t="2026-12-01T14:30:00Z", h=48)
    with pytest.raises(probe.StreamError, match="invalid OHLCV"):
        probe.opening_observations(json.dumps(messages), messages, opening, opening, session)


def test_paper_quote_comparison_includes_exact_age_and_spread_bounds():
    exact = {
        "status": "two_sided_quote",
        "bid": "9995",
        "ask": "10005",
        "event_age_ns": 2_000_000_000,
    }
    assert market_conditions.paper_quote_outcome(exact) == "within_quote_limits"
    assert market_conditions.paper_quote_outcome({**exact, "ask": "10005.01"}) == "spread_only"
    assert (
        market_conditions.paper_quote_outcome({**exact, "event_age_ns": 2_000_000_001})
        == "age_only"
    )
    assert (
        market_conditions.paper_quote_outcome({"status": "conflicting_quotes"}) == "no_usable_book"
    )


@pytest.mark.parametrize(
    ("failure", "connection_count", "interruptions"),
    [
        (None, 1, []),
        ("disconnect", 2, ["OSError"]),
        ("transport_timeout", 2, ["TimeoutError", "TimeoutError"]),
        ("late_subscription", 1, []),
    ],
)
def test_capture_archives_frames_and_requires_coverage_through_deadline(
    tmp_path, monkeypatch, failure, connection_count, interruptions
):
    opening = datetime(2026, 12, 1, 14, 30, tzinfo=UTC)
    deadline = opening + timedelta(minutes=2, seconds=45)
    subscription = opening + probe.MINUTE if failure == "late_subscription" else opening
    received = deadline - timedelta(milliseconds=5)
    bars = [
        {"T": "b", "S": symbol, "t": (opening + index * probe.MINUTE).isoformat(), **BAR_VALUES}
        for symbol in probe.SYMBOLS
        for index in range(2)
    ]
    frames = iter(
        [
            (opening - probe.MINUTE, [{"T": "success", "msg": "connected"}]),
            (opening - probe.MINUTE, [{"T": "success", "msg": "authenticated"}]),
            (subscription, [{"T": "subscription", **probe.requested_channels(False, True)}]),
            (received, bars),
        ]
    )
    connections, actions = [], []

    class Clock(datetime):
        current = opening - probe.MINUTE

        @classmethod
        def now(cls, _):
            return cls.current

    class Stream:
        async def __aenter__(self):
            connections.append(self)
            if failure == "disconnect" and len(connections) == 1:
                raise OSError("injected disconnection")
            return self

        async def __aexit__(self, exc_type, *_):
            if exc_type is None:
                Clock.current = deadline

        async def recv(self):
            frame = next(frames, None)
            if frame is not None:
                Clock.current, payload = frame
                return json.dumps(payload)
            if failure == "transport_timeout":
                raise TimeoutError
            return await asyncio.Future()

        async def send(self, frame):
            actions.append(json.loads(frame)["action"])

    monkeypatch.setattr(probe, "websocket", Stream)
    monkeypatch.setattr(probe, "datetime", Clock)
    result = asyncio.run(
        probe.capture(
            tmp_path,
            opening.date(),
            opening,
            deadline,
            Credentials("key", "secret"),
            include_status=True,
        )
    )
    assert actions == ["auth", "subscribe"]
    assert len(connections) == connection_count
    receipt = json.loads((tmp_path / "manifest.json").read_bytes())
    transcript = tmp_path / "frames.jsonl"
    assert receipt["status"] == ("incomplete" if failure else "complete")
    assert result == int(bool(failure))
    assert receipt["feed"] == "iex"
    assert receipt["missing"] == [] and receipt["duplicates"] == []
    assert receipt["interruptions"] == interruptions
    expected_times = {
        "disconnect": [(opening - probe.MINUTE).isoformat()],
        "transport_timeout": [received.isoformat(), received.isoformat()],
    }
    assert receipt.get("status_interruptions_at", []) == expected_times.get(failure, [])
    assert receipt["record_count"] == 4 and receipt["frames_sha256"] == sha256(transcript)
    assert json.loads(json.loads(transcript.read_bytes())["raw"]) == bars


def test_capture_and_verify_updates_on_same_connection_after_the_decision(tmp_path, monkeypatch):
    session = date(2026, 12, 1)
    opening, deadline = probe.opening_bounds(session)
    decision = opening + 2 * probe.MINUTE
    first = [
        {"T": "b", "S": symbol, "t": opening.isoformat(), **BAR_VALUES} for symbol in probe.SYMBOLS
    ]
    second = [{**message, "t": (opening + probe.MINUTE).isoformat()} for message in first]
    update = {**first[0], "T": "u", "c": 51, "v": 105}
    tied_update = {**first[1], "T": "u", "c": 49, "v": 106}
    ack = {"T": "subscription", **probe.requested_channels(True)}
    messages = iter(
        [
            (opening - probe.MINUTE, [{"T": "success", "msg": "connected"}]),
            (opening - probe.MINUTE, [{"T": "success", "msg": "authenticated"}]),
            (opening, [ack]),
            (opening + probe.MINUTE, [*first, tied_update]),
            (decision, second),
            (decision + timedelta(milliseconds=20), [update]),
            (deadline + timedelta(milliseconds=1), second),
        ]
    )
    requests = []

    class Clock(datetime):
        current = opening - probe.MINUTE

        @classmethod
        def now(cls, _):
            return cls.current

    class Stream:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            Clock.current = deadline

        async def recv(self):
            frame = next(messages, None)
            if frame is None:
                return await asyncio.Future()
            Clock.current, payload = frame
            return json.dumps(payload)

        async def send(self, frame):
            payload = json.loads(frame)
            if payload["action"] == "subscribe":
                requests.append(payload)

    monkeypatch.setattr(probe, "datetime", Clock)
    monkeypatch.setattr(probe, "websocket", Stream)
    assert (
        asyncio.run(
            probe.capture(
                tmp_path,
                session,
                opening,
                deadline,
                Credentials("key", "secret"),
                include_updates=True,
            )
        )
        == 0
    )
    assert requests == [{"action": "subscribe", **probe.requested_channels(True)}]
    report, original_bars = verify.read_attempt(tmp_path, session, opening, deadline)
    assert report["status"] == "verified" and report["record_count"] == 4
    assert len(original_bars) == 4 and original_bars[0].bar.close == 50
    details = report["bar_revisions"]
    assert details["receipt_status"] == "verified"
    assert details["received_count"] == 2 and details[
        "confirmed_channels"
    ] == probe.requested_channels(True)
    before, after = details["cutoffs"]
    assert before["initial_bars_visible"] == after["initial_bars_visible"] == 4
    assert before["applied_revisions"] == []
    assert (
        before["unresolved_minutes"]
        == after["unresolved_minutes"]
        == [["SPY", opening.isoformat()]]
    )
    (accepted,) = after["applied_revisions"]
    assert accepted["symbol"] == "XLF" and accepted["changed_ohlcv_fields"] == ["close", "volume"]
    assert accepted["available_at"] == (decision + timedelta(milliseconds=20)).isoformat()

    frame_path = tmp_path / "frames.jsonl"
    availability = {(item.symbol, item.event_time): item.available_at for item in original_bars}
    frames = frame_path.read_bytes()
    initial = versions.captured_rows(frames, availability)
    assert initial[("XLF", opening)]["close"] == 50
    historical = {("XLF", opening): versions.bar_fields(opening, update)}
    comparison = versions.compare_revisions(details, frames, initial, historical)
    early, late = comparison["checkpoints"]
    assert early["revisions"] == []
    assert (
        early["unresolved_minutes"] == late["unresolved_minutes"] == [["SPY", opening.isoformat()]]
    )
    (match,) = late["revisions"]
    assert match["initial_to_history"]["different_fields"] == ["close", "volume"]
    assert match["revision_to_history"]["different_fields"] == []
    assert match["revision_to_history"]["unavailable_fields"] == ["trade_count", "vwap"]
    absent = versions.compare_revisions(details, frames, initial, {})
    assert absent["checkpoints"][1]["revisions"][0]["status"] == "historical_minute_missing"
    with pytest.raises(ValueError, match="disagree with the verified projections"):
        versions.compare_revisions(details, b"", initial, historical)

    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["subscription_frames"][0]["raw"] = json.dumps([{**ack, "updatedBars": ["SPY"]}])
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="both requested symbols on updatedBars"):
        verify.read_attempt(tmp_path, session, opening, deadline)


@pytest.mark.parametrize(
    ("include_status", "include_quotes"), [(False, False), (True, False), (True, True)]
)
def test_full_capture_records_committed_prefix_before_resuming_the_stream(
    tmp_path, monkeypatch, include_status, include_quotes
):
    session = date(2026, 12, 1)
    minutes = probe.MODEL_MINUTES
    opening, deadline = probe.opening_bounds(session, minutes=minutes)
    cutoff = opening + minutes * probe.MINUTE
    bars = [
        {"T": "b", "S": symbol, "t": (opening + offset * probe.MINUTE).isoformat(), **BAR_VALUES}
        for offset in range(minutes)
        for symbol in probe.SYMBOLS
    ]
    halt = {"T": "s", "S": "XLF", "z": "B", "sc": "2", "t": opening.isoformat()}
    resume = {**halt, "sc": "3", "t": (cutoff - timedelta(milliseconds=1)).isoformat()}
    first_boundary = opening + probe.MINUTE

    def quote(symbol, stamp):
        return {
            "T": "q",
            "S": symbol,
            "t": stamp.isoformat(),
            "bx": "V",
            "bp": 101,
            "bs": 1,
            "ax": "V",
            "ap": 102,
            "as": 2,
        }

    first_quotes = [
        quote("XLF", pd.Timestamp(first_boundary) - pd.Timedelta(nanoseconds=1)),
        quote("SPY", first_boundary),
    ]
    on_time = [quote(symbol, cutoff - timedelta(seconds=1)) for symbol in probe.SYMBOLS]
    too_late = quote("SPY", cutoff - timedelta(milliseconds=1))

    class Clock(datetime):
        current = opening - probe.MINUTE

        @classmethod
        def now(cls, _):
            return cls.current

    class Stream:
        frames = iter(
            [
                (opening - probe.MINUTE, [{"T": "success", "msg": "connected"}]),
                (opening - probe.MINUTE, [{"T": "success", "msg": "authenticated"}]),
                (
                    opening,
                    [
                        {
                            "T": "subscription",
                            **probe.requested_channels(
                                True, include_status, include_quotes=include_quotes
                            ),
                        }
                    ],
                ),
                *([(first_boundary, first_quotes)] if include_quotes else []),
                *([(cutoff - timedelta(milliseconds=20), [halt])] if include_status else []),
                (
                    cutoff - timedelta(milliseconds=10),
                    bars[:-2] + (on_time if include_quotes else []),
                ),
            ]
        )
        paused_at_cutoff = False
        delivered_final = False

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            Clock.current = deadline

        async def send(self, _):
            pass

        async def recv(self):
            frame = next(self.frames, None)
            if frame is not None:
                Clock.current, payload = frame
                return json.dumps(payload)
            if not self.paused_at_cutoff:
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    self.paused_at_cutoff = True
                    Clock.current = cutoff
                    raise
            if not self.delivered_final:
                self.delivered_final = True
                Clock.current = cutoff + timedelta(milliseconds=97)
                return json.dumps(
                    bars[-2:]
                    + ([resume] if include_status else [])
                    + ([too_late] if include_quotes else [])
                )
            Clock.current = deadline + timedelta(milliseconds=1)
            return json.dumps(bars[-2:])

    monkeypatch.setattr(probe, "datetime", Clock)
    monkeypatch.setattr(probe, "websocket", Stream)
    code = asyncio.run(
        probe.capture(
            tmp_path,
            session,
            opening,
            deadline,
            Credentials("key", "secret"),
            minutes=minutes,
            include_updates=True,
            include_status=include_status,
            include_quotes=include_quotes,
            record_frame_commits=True,
        )
    )
    assert code == 0
    start_receipt = json.loads((tmp_path / probe.CAPTURE_START_FILE).read_bytes())
    assert start_receipt["session_date_et"] == session.isoformat()
    assert start_receipt["feed"] == "iex"
    result = verify.verify_attempt(tmp_path, session, opening, deadline, minutes=minutes)
    assert result["status"] == "verified" and result["record_count"] == 60
    live = result["live_cutoff_observation"]
    assert live["status"] == "verified"
    assert live["observed_at_utc"] == cutoff.isoformat()
    assert live["initial_bars_by_symbol"] == {"XLF": 29, "SPY": 29}
    assert live["frames_prefix_bytes"] < (tmp_path / "frames.jsonl").stat().st_size
    assert verify.cutoff_outcome(result) == ("opening_bars_unavailable_at_cutoff", 3)
    first_complete = result["first_complete_grid_commit"]
    expected_receipt = (cutoff + timedelta(milliseconds=97)).isoformat()
    assert first_complete == {
        "status": "verified",
        "received_at_utc": expected_receipt,
        "committed_at_utc": expected_receipt,
        "frames_prefix_bytes": (tmp_path / "frames.jsonl").stat().st_size,
        "committed_by_model_cutoff": False,
        "committed_by_capture_deadline": True,
    }
    assert "frame_commit_receipts" not in result
    with_commits, _, _ = verify.read_opening_versions(
        tmp_path, session, opening, deadline, minutes=minutes, include_commit_receipts=True
    )
    entries = with_commits["frame_commit_receipts"]
    raw_lines = (tmp_path / "frames.jsonl").read_bytes().splitlines(keepends=True)
    assert len(entries) == len(raw_lines)
    assert entries[-1]["frames_prefix_bytes"] == sum(map(len, raw_lines))
    assert entries[-1]["committed_at_utc"] == expected_receipt
    path = tmp_path / "manifest.json"
    original_manifest = path.read_bytes()
    manifest = json.loads(original_manifest)
    manifest["frame_commits"][-1]["frames_prefix_bytes"] -= 1
    path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="Frame commit receipt disagrees"):
        verify.read_opening_versions(
            tmp_path, session, opening, deadline, minutes=minutes, include_commit_receipts=True
        )
    path.write_bytes(original_manifest)
    if include_status:
        status_report = result["trading_status_observations"]
        assert status_report["received_messages"] == 2
        assert status_report["continuous_subscription"]
        durable = live["trading_status_at_cutoff"]
        assert status_report["cutoffs"][0] == durable
        assert durable["symbols"]["XLF"]["state"] == "exchange_halt"
        assert durable["symbols"]["SPY"]["state"] == "exchange_status_unverified"
        assert status_report["cutoffs"][1]["symbols"]["XLF"]["state"] == "resumed"
    else:
        assert "trading_status_observations" not in result
    if not include_quotes:
        assert "quote_observations" not in result
        return

    report = result["quote_observations"]
    assert report["status"] == "verified"
    assert report["quote_frames"] == 3
    assert report["observed_quote_messages"] == {"XLF": 2, "SPY": 3}
    first, second, *_, final = report["cutoffs"]
    assert first["symbols"]["XLF"]["event_age_ns"] == 1
    assert first["symbols"]["SPY"] == {"status": "no_visible_quote"}
    assert second["symbols"]["SPY"]["event_age_ns"] == 60_000_000_000
    assert final["symbols"]["SPY"]["event_age_ns"] == 1_000_000_000
    assert first_quotes[0]["t"] not in (tmp_path / "frames.jsonl").read_text()

    archive = probe.opening_archive(tmp_path, session, minutes) / "iex-test"
    archive.mkdir(parents=True)
    for item in tmp_path.iterdir():
        if item.is_file():
            (archive / item.name).write_bytes(item.read_bytes())
    monkeypatch.setattr(publication, "now_utc", lambda: deadline)
    publication.publish_timed_report(archive / "verification.json", result)
    status = research_receipts.session_status(tmp_path, session, opening + 34 * probe.MINUTE)
    quotes = status["c2_iex_opening_quotes"]
    assert quotes["status"] == "verified"
    assert quotes["bar_cutoff_outcome"] == "opening_bars_unavailable_at_cutoff"
    assert quotes["both_symbols_two_sided"] == 29
    assert quotes["both_symbols_two_sided_from_completed_minute"] == 1
    assert status["c2_iex_historical_quotes"]["status"] == "pending"

    # Even a self-consistent frame count and checksum cannot erase a mixed frame.
    sidecar = tmp_path / probe.QUOTE_FRAMES_FILE
    full = sidecar.read_bytes()
    sidecar.write_bytes(b"".join(full.splitlines(keepends=True)[:-1]))
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["quote_frame_count"] = 2
    manifest["quote_frames_sha256"] = hashlib.sha256(sidecar.read_bytes()).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    damaged = verify.verify_attempt(tmp_path, session, opening, deadline, minutes=minutes)
    assert damaged["status"] == "verified" and damaged["record_count"] == 60
    assert damaged["quote_observations"]["status"] == "invalid"
    assert "disagree with the capture record" in damaged["quote_observations"]["reason"]


def test_research_capture_verifies_opening_and_post_range_quotes_independently_of_bars(
    tmp_path, monkeypatch
):
    session = date(2026, 12, 1)
    minutes = probe.RESEARCH_MINUTES
    opening, deadline = probe.opening_bounds(session, minutes=minutes)
    archive = probe.opening_archive(tmp_path, session, minutes) / "iex-test"
    assert archive.parent != probe.opening_archive(tmp_path, session, probe.MODEL_MINUTES)
    archive.mkdir(parents=True)
    late_boundary = opening + (probe.MODEL_MINUTES + 1) * probe.MINUTE
    before_open = opening - probe.MINUTE

    def book(symbol, stamp):
        return {
            "T": "q",
            "S": symbol,
            "t": stamp.isoformat(),
            "c": ["R"],
            "z": "B",
            "bx": "V",
            "bp": 101,
            "bs": 1,
            "ax": "V",
            "ap": 102,
            "as": 2,
        }

    quotes = []
    for offset in range(1, minutes + 1):
        boundary = opening + offset * probe.MINUTE
        stamp = boundary - timedelta(seconds=1)
        for symbol in probe.SYMBOLS:
            received = boundary
            if symbol == "SPY" and boundary == late_boundary:
                received += timedelta(microseconds=1)
            quotes.append((received, [book(symbol, stamp)]))

    bars = []
    for offset in (29, 30, 31):
        start = opening + (offset - 1) * probe.MINUTE
        bars.append(
            (
                start + probe.MINUTE,
                [
                    {
                        "T": "b",
                        "S": symbol,
                        "t": start.isoformat(),
                        "o": 1,
                        "h": 1,
                        "l": 1,
                        "c": 1,
                        "v": 1,
                    }
                    for symbol in probe.SYMBOLS
                ],
            )
        )

    class Clock(datetime):
        current = before_open

        @classmethod
        def now(cls, _):
            return cls.current

    class Stream:
        frames = iter(
            [
                (before_open, [{"T": "success", "msg": "connected"}]),
                (before_open, [{"T": "success", "msg": "authenticated"}]),
                (
                    opening,
                    [{"T": "subscription", **probe.requested_channels(False, include_quotes=True)}],
                ),
                *sorted([*quotes, *bars], key=lambda frame: frame[0]),
                (deadline + timedelta(microseconds=1), [book("XLF", deadline)]),
            ]
        )

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def send(self, _):
            pass

        async def recv(self):
            Clock.current, payload = next(self.frames)
            return json.dumps(payload)

    monkeypatch.setattr(probe, "datetime", Clock)
    monkeypatch.setattr(probe, "websocket", Stream)
    assert (
        asyncio.run(
            probe.capture(
                archive,
                session,
                opening,
                deadline,
                Credentials("key", "secret"),
                minutes=minutes,
                include_quotes=True,
                record_frame_commits=True,
            )
        )
        == 0
    )
    assert (archive / probe.CAPTURE_START_FILE).is_file()
    monkeypatch.setattr(verify, "datetime", Clock)
    monkeypatch.setattr(publication, "now_utc", lambda: Clock.now(UTC))
    monkeypatch.setattr(
        sys,
        "argv",
        ["verify", "--root", str(tmp_path), "--session", str(session), "--minutes", str(minutes)],
    )
    assert verify.main() == 0
    report = json.loads((archive / "verification.json").read_bytes())
    assert report["status"] == "incomplete"
    assert report["quote_observations"]["status"] == "verified"
    assert "model_input_cutoff" not in report
    assert report["quote_boundary_coverage"] == {
        "opening_range": {
            "expected_boundaries": 30,
            "both_symbols_two_sided": 30,
            "both_symbols_two_sided_from_completed_minute": 30,
        },
        "after_opening_range": {
            "expected_boundaries": 15,
            "both_symbols_two_sided": 15,
            "both_symbols_two_sided_from_completed_minute": 14,
        },
    }

    measured, source = market_conditions.opening_conditions(
        tmp_path.resolve(), session, minutes, Clock.current, compare_paper=True
    )
    assert source == archive
    assert measured["symbols"]["XLF"]["second_boundaries"] == 2700
    assert measured["after_opening_range"]["XLF"]["second_boundaries"] == 900
    assert measured["h1_entry_boundary"]["symbols"]["XLF"]["event_age_ns"] == 1_000_000_000
    assert measured["h1_entry_boundary"]["symbols"]["SPY"]["event_age_ns"] == 61_000_000_000
    assert measured["verification_sha256"] == sha256(archive / "verification.json")
    paper = measured["paper_quote_comparison"]
    assert paper["h1_entry_boundary"]["symbols"] == {
        "XLF": "spread_only",
        "SPY": "age_and_spread",
    }
    assert all(sum(counts.values()) == 900 for counts in paper["after_opening_range"].values())
    not_retained = market_conditions.paper_quote_view(tmp_path, session, Clock.current)
    assert not_retained["status"] == "not_observed"
    baseline = archive / "quote-market-conditions.json"
    base_measurement = {
        key: value for key, value in measured.items() if key != "paper_quote_comparison"
    }
    publication.publish_timed_report(baseline, {"windows": {"opening_session": base_measurement}})
    comparison = archive / "quote-market-conditions-paper-quote.json"
    expected_paper = market_conditions.paper_report({"opening_session": measured}, sha256(baseline))
    publication.publish_timed_report(comparison, expected_paper)
    read_back = market_conditions.paper_quote_view(tmp_path, session, Clock.current)
    assert read_back["status"] == "verified"
    assert read_back["basis"] == "post_capture_local_frame_receipts"
    assert read_back["h1_entry_boundary"] == paper["h1_entry_boundary"]
    comparison.write_text(json.dumps({**expected_paper, "live_limit_status": "approved"}))
    with pytest.raises(ValueError, match="report checksum mismatch"):
        market_conditions.paper_quote_view(tmp_path, session, Clock.current)

    def history(source, symbol, start, end, finished, client):
        assert (start, end, client) == (opening, opening + minutes * probe.MINUTE, None)
        assert source.parent == archive / "same-feed-history"
        rows = [(pd.Timestamp(row["t"]), row) for _, (row,) in quotes if row["S"] == symbol]
        return rows, {"page_receipts_utc": [(finished + probe.MINUTE).isoformat()]}

    monkeypatch.setattr(quote_reconciliation, "history_rows", history)
    comparison = quote_reconciliation.compare(
        archive,
        session,
        opening,
        deadline,
        minutes,
        None,
        preflight=False,
        verification_as_of=Clock.now(UTC),
    )
    assert comparison["opening_range_minutes"] == 30
    assert len(comparison["cutoffs"]) == 45
    assert (
        comparison["cutoffs"][30]["symbols"]["SPY"]["status"]
        == "historical_newer_received_after_boundary"
    )
    assert comparison["cutoffs"][31]["symbols"]["SPY"]["status"] == "same_event_and_book"

    reviewed_at = opening + timedelta(minutes=76)
    monkeypatch.setattr(publication, "now_utc", lambda: reviewed_at)
    publication.publish_timed_report(archive / "quote-history-reconciliation.json", comparison)
    stream = research_receipts.iex_opening(
        tmp_path, session, reviewed_at, opening, deadline, minutes
    )
    assert stream["status"] == "verified"
    assert stream["bar_capture_status"] == "incomplete"
    assert stream["quote_boundary_coverage"] == report["quote_boundary_coverage"]
    reference = stream["opening_reference_coverage"]
    assert reference["status"] == "verified"
    assert reference["frame_commit_evidence"] == "verified"
    assert len(reference["at_local_receipt"]["paired"]) == 15
    assert reference["at_local_receipt"]["paired"]["31"] == {
        "cutoff_utc": (opening + 31 * probe.MINUTE).isoformat(),
        "opening_range_and_test_pair_complete": False,
        "max_complete_trailing_lookback_minutes": 1,
    }
    assert reference["at_disk_commit"] == reference["at_local_receipt"]
    h2 = research_receipts.iex_opening(
        tmp_path,
        session,
        reviewed_at,
        opening,
        deadline,
        minutes,
        include_wick_inputs=True,
    )["opening_reference_coverage"]["h2_xlf_inputs"]
    assert h2["at_disk_commit"]["35"]["status"] == "history_incomplete_at_cutoff"
    assert len(h2["at_disk_commit"]["35"]["unrecorded_minutes"]) == 32

    monkeypatch.setattr(verify, "datetime", datetime)
    agreement = quote_agreement.receipt_audit(archive)
    assert agreement["coverage"]["boundaries"] == 45
    assert agreement["after_opening_range"]["boundaries"] == 15
    assert agreement["verification_sha256"] == stream["verification_sha256"]

    with monkeypatch.context() as fixture:
        fixture.setattr(mark_receipts.opening_research, "EXTENDED_SESSION", session)
        mark = mark_receipts.opening_bar_mark(
            tmp_path, session, opening + probe.MODEL_MINUTES * probe.MINUTE, reviewed_at
        )
    assert mark["status"] == "unverified"
    assert mark["capture_status"] == "incomplete"
    assert mark["verification_sha256"] == stream["verification_sha256"]

    reconciled = research_receipts.iex_history(
        tmp_path, session, reviewed_at, opening, deadline, stream, minutes
    )
    assert reconciled["status"] == "verified"
    assert reconciled["boundary_status_counts_by_window"] == {
        "opening_range": {"same_event_and_book": 60},
        "after_opening_range": {
            "same_event_and_book": 29,
            "historical_newer_received_after_boundary": 1,
        },
    }

    mark = opening + probe.MODEL_MINUTES * probe.MINUTE
    second = timedelta(seconds=1)
    rest_response = mark - timedelta(microseconds=1)
    rest_source = tmp_path / entry_quotes.ARCHIVE / str(session) / "capture.json"
    rest_source.parent.mkdir(parents=True)
    body = json.dumps(
        {
            "quotes": {
                "SPY": book("SPY", mark - second),
                "XLF": {**book("XLF", mark - second), "bs": 3},
            }
        }
    ).encode()
    rest_source.write_text(
        json.dumps(
            {
                "endpoint": entry_quotes.URL,
                "parameters": entry_quotes.PARAMETERS,
                "session_date_et": str(session),
                "request_started_at_utc": (mark - 2 * second).isoformat(),
                "response_received_at_utc": rest_response.isoformat(),
                "http_status": 200,
                "transport_error": None,
                "body_sha256": hashlib.sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode(),
            }
        )
    )
    rest = {
        "status": "verified",
        "report": entry_quotes.replay(rest_source, session, session_role="synthetic_fixture"),
    }
    assert employment_entry_stream.read_window(tmp_path, session, mark, mark, rest)["status"] == (
        "pending"
    )
    finished = pd.Timestamp(json.loads((archive / "manifest.json").read_text())["finished_at"])
    assert finished > deadline
    unfinished = employment_entry_stream.read_window(tmp_path, session, mark, deadline, rest)
    assert unfinished == {"status": "incomplete", "reason": "capture_unfinished"}
    context = employment_entry_stream.read_window(tmp_path, session, mark, finished, rest)
    assert context["status"] == "verified"
    assert context["quote_frames_sha256"] == report["quote_observations"]["frames_sha256"]
    assert context["rest_receipt_sha256"] == rest["report"]["receipt_sha256"]
    spy, xlf = (context["symbols"][symbol] for symbol in ("SPY", "XLF"))
    assert spy["before"]["sampled_seconds"] == xlf["before"]["sampled_seconds"] == 1
    assert spy["after"]["sampled_seconds"] == 0
    assert spy["after"]["records_received_after_second_end"] == 1
    assert xlf["after"]["sampled_seconds"] == 1
    assert spy["rest_record_match"] == {
        "status": "compared",
        "first_exact_stream_receipt_utc": mark.isoformat(),
        "exact_stream_record_visible_at_rest_receipt": False,
        "exact_stream_record_visible_at_cutoff": True,
    }
    assert xlf["rest_record_match"]["first_exact_stream_receipt_utc"] is None


def test_two_minute_capture_excludes_a_quote_fsynced_after_the_cutoff(tmp_path, monkeypatch):
    session = date(2027, 1, 4)
    opening, deadline = probe.opening_bounds(session)
    cutoff = opening + probe.PROBE_MINUTES * probe.MINUTE
    tick = timedelta(microseconds=1)
    quote = {
        "T": "q",
        "S": "SPY",
        "t": (cutoff - timedelta(seconds=2)).isoformat(),
        "c": ["R"],
        "z": "B",
        "bx": "V",
        "bp": 101,
        "bs": 1,
        "ax": "V",
        "ap": 102,
        "as": 2,
    }

    class Clock(datetime):
        current = opening - probe.MINUTE

        @classmethod
        def now(cls, _):
            return cls.current

    class Stream:
        frames = iter(
            [
                (Clock.current, [{"T": "success", "msg": "connected"}]),
                (Clock.current, [{"T": "success", "msg": "authenticated"}]),
                (
                    opening,
                    [{"T": "subscription", **probe.requested_channels(False, include_quotes=True)}],
                ),
                (cutoff - tick, [quote]),
                (cutoff, [{**quote, "bs": 2}]),
                (deadline + tick, [quote]),
            ]
        )

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_):
            pass

        async def send(self, _):
            pass

        async def recv(self):
            Clock.current, payload = next(self.frames)
            if Clock.current > deadline:
                tape = (tmp_path / probe.QUOTE_FRAMES_FILE).read_bytes()
                receipt = {
                    "scope": probe.QUOTE_READER_SCOPE,
                    "session_date_et": session.isoformat(),
                    "boundary_utc": cutoff.isoformat(),
                    "started_at_utc": opening.isoformat(),
                    "finished_at_utc": (cutoff + tick).isoformat(),
                    "last_prefix_read_at_utc": cutoff.isoformat(),
                    "frames_prefix_bytes": len(tape),
                    "frames_prefix_sha256": hashlib.sha256(tape).hexdigest(),
                }
                (tmp_path / probe.QUOTE_READER_FILE).write_text(json.dumps(receipt))
            return json.dumps(payload)

    sync = probe.os.fsync

    def delayed_fsync(descriptor):
        sync(descriptor)
        Clock.current += tick

    monkeypatch.setattr(probe, "datetime", Clock)
    monkeypatch.setattr(probe, "websocket", Stream)
    monkeypatch.setattr(probe.os, "fsync", delayed_fsync)
    asyncio.run(
        probe.capture(
            tmp_path,
            session,
            opening,
            deadline,
            Credentials("key", "secret"),
            include_quotes=True,
            record_quote_frame_commits=True,
        )
    )

    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    first, second = manifest["quote_frame_commits"]
    assert first["committed_at_utc"] == cutoff.isoformat()
    assert second["committed_at_utc"] == (cutoff + tick).isoformat()

    def verified_quotes():
        return verify.verify_attempt(tmp_path, session, opening, deadline)["quote_observations"]

    observed = verified_quotes()
    assert observed["status"] == "verified"
    assert observed["cutoffs"][-1]["symbols"]["SPY"]["status"] == "conflicting_quotes"
    proof = observed["durable_cutoff"]
    assert proof["status"] == "verified"
    assert proof["symbols"]["SPY"]["status"] == "two_sided_quote"
    assert proof["quote_frame_count"] == 1
    assert proof["last_fsync_at_utc"] == cutoff.isoformat()
    tape = (tmp_path / probe.QUOTE_FRAMES_FILE).read_bytes()
    (first_line, _) = tape.splitlines(keepends=True)
    assert proof["frames_prefix_sha256"] == hashlib.sha256(first_line).hexdigest()
    reader_path = tmp_path / probe.QUOTE_READER_FILE
    receipt_bytes = reader_path.read_bytes()
    reader = observed["reader_cutoff"]
    assert manifest["quote_reader_sha256"] == hashlib.sha256(receipt_bytes).hexdigest()
    assert reader["reader_prefix_bytes"] == len(tape)
    assert reader["frames_prefix_bytes"] == len(first_line)
    assert reader["symbols"] == proof["symbols"]

    receipt = json.loads(receipt_bytes)
    receipt.update(
        frames_prefix_bytes=0,
        frames_prefix_sha256=hashlib.sha256(b"").hexdigest(),
        last_prefix_read_at_utc=None,
    )
    reader_path.write_text(json.dumps(receipt))
    assert "checksum" in verified_quotes()["reader_cutoff"]["reason"]
    manifest["quote_reader_sha256"] = sha256(reader_path)
    manifest_path.write_text(json.dumps(manifest))
    assert verified_quotes()["reader_cutoff"]["symbols"]["SPY"]["status"] == "no_visible_quote"

    manifest["quote_reader_sha256"] = None
    manifest_path.write_text(json.dumps(manifest))
    assert verified_quotes()["reader_cutoff"] == {"status": "not_recorded"}

    first["frames_prefix_bytes"] -= 1
    manifest_path.write_text(json.dumps(manifest))
    assert verified_quotes()["durable_cutoff"]["status"] == "invalid"

    manifest.pop("quote_frame_commits")
    manifest.pop("quote_reader_sha256")
    manifest_path.write_text(json.dumps(manifest))
    assert "durable_cutoff" not in verified_quotes()


def test_independent_reader_excludes_partial_and_late_reads(tmp_path, monkeypatch):
    session = date(2027, 1, 4)
    opening, _ = probe.opening_bounds(session)
    boundary = opening + 2 * probe.MINUTE
    archive = probe.opening_archive(tmp_path, session, probe.PROBE_MINUTES) / "iex-fixture"
    archive.mkdir(parents=True)
    tape = archive / probe.QUOTE_FRAMES_FILE
    current = boundary - timedelta(seconds=1)
    tape.write_bytes(b"first frame\npartial")

    def clock():
        return current

    def pause(_):
        nonlocal current
        with tape.open("ab") as stream:
            stream.write(b" frame\nreader missed this line\n")
        current = boundary

    monkeypatch.setattr(quote_reader, "READ_BYTES", len(b"first frame\npartial"))
    found, receipt = quote_reader.observe(tmp_path, session, clock=clock, pause=pause)
    assert found == archive
    assert receipt["frames_prefix_bytes"] == len(b"first frame\n")
    assert receipt["frames_prefix_sha256"] == hashlib.sha256(b"first frame\n").hexdigest()
    assert receipt["last_prefix_read_at_utc"] == (boundary - timedelta(seconds=1)).isoformat()
    assert receipt["finished_at_utc"] == boundary.isoformat()


def test_quote_clock_preserves_a_past_boundary_when_a_competing_book_arrives_later():
    opening = datetime(2026, 12, 1, 14, 30, tzinfo=UTC)
    first = opening + probe.MINUTE
    final = first + probe.MINUTE
    quote = {
        "T": "q",
        "S": "XLF",
        "t": (first - timedelta(seconds=1)).isoformat(),
        "bx": "V",
        "bp": 101,
        "bs": 1,
        "ax": "V",
        "ap": 102,
        "as": 2,
    }
    frames = b"".join(
        (
            json.dumps({"received_at": received.isoformat(), "raw": json.dumps([book])}) + "\n"
        ).encode()
        for received, book in (
            (first, quote),
            (first + timedelta(microseconds=1), {**quote, "bs": 0}),
            (
                final - timedelta(seconds=1),
                {**quote, "S": "SPY", "t": (final - timedelta(microseconds=1)).isoformat()},
            ),
        )
    )
    report = opening_quote_clock.quote_clock(
        frames,
        opening=opening,
        minutes=2,
        started=opening,
        finished=final,
        subscriptions=[opening],
        continuous=True,
        allowed_channels={"q"},
        mixed_frames=(),
        expected_frame_count=3,
    )
    assert report["status"] == "unverified"
    assert report["event_after_receipt_count"] == {"XLF": 0, "SPY": 1}
    before, after = report["cutoffs"]
    assert before["symbols"]["XLF"]["status"] == "two_sided_quote"
    assert after["symbols"]["XLF"]["status"] == "conflicting_quotes"
    assert after["symbols"]["SPY"]["status"] == "no_visible_quote"


def test_price_agreement_keeps_only_two_sided_prices_at_each_original_boundary():
    opening = pd.Timestamp("2026-12-04T14:30:00Z")
    first = opening + probe.MINUTE
    second = first + probe.MINUTE
    third = second + probe.MINUTE
    xlf = {
        "T": "q",
        "S": "XLF",
        "t": (first - timedelta(seconds=1)).isoformat(),
        "bx": "V",
        "bp": 100,
        "bs": 1,
        "ax": "V",
        "ap": 102,
        "as": 1,
    }
    spy = {**xlf, "S": "SPY"}
    newest = {**xlf, "t": (third - timedelta(seconds=1)).isoformat()}
    sequence = (
        (first, [xlf, {**xlf, "bs": 3}, spy]),
        (first + timedelta(microseconds=1), [{**xlf, "bs": 0}]),
        (third, [newest, {**newest, "bp": 99, "ap": 103}]),
    )
    raw = b"".join(
        (json.dumps({"received_at": at.isoformat(), "raw": json.dumps(rows)}) + "\n").encode()
        for at, rows in sequence
    )
    result = opening_quote_clock.quote_clock(
        raw,
        opening=opening,
        minutes=3,
        started=opening,
        finished=third,
        subscriptions=[opening],
        continuous=True,
        allowed_channels={"q"},
        mixed_frames=(),
        expected_frame_count=3,
        compare_price_agreement=True,
    )
    prices = result["price_only_cutoffs"]
    assert result["status"] == "verified"
    assert [row["symbols"]["XLF"]["status"] for row in result["cutoffs"]] == [
        "conflicting_quotes"
    ] * 3
    assert [row["symbols"]["XLF"]["status"] for row in prices] == [
        "two_sided_quote",
        "unusable_quote",
        "conflicting_quotes",
    ]
    coverage = quote_agreement.compare_cutoffs(result["cutoffs"], prices)
    assert coverage["full_book"]["both_symbols_two_sided"] == 0
    assert coverage["price_only"]["both_symbols_two_sided_from_completed_minute"] == 1
    assert coverage["changed_symbol_boundaries"]["XLF"] == {
        "conflicting_quotes_to_two_sided_quote": 1,
        "conflicting_quotes_to_unusable_quote": 1,
    }


def test_quote_history_distinguishes_a_late_receipt_a_missing_record_and_a_duplicate():
    opening = pd.Timestamp("2026-12-04T14:30:00Z")
    cutoff = opening + probe.MINUTE
    before = cutoff - pd.Timedelta(seconds=1)
    newest = cutoff - pd.Timedelta(nanoseconds=1)
    late_receipt = cutoff + pd.Timedelta(microseconds=1)
    old_book = {
        "T": "q",
        "S": "XLF",
        "t": before.isoformat(),
        "c": ["R"],
        "z": "B",
        "bx": "V",
        "bp": 101,
        "bs": 1,
        "ax": "V",
        "ap": 102,
        "as": 2,
    }
    late_book = {**old_book, "t": newest.isoformat(), "bs": 2}
    absent_book = {**late_book, "S": "SPY"}
    raw = b"".join(
        (
            json.dumps({"received_at": received.isoformat(), "raw": json.dumps(books)}) + "\n"
        ).encode()
        for received, books in ((before, [old_book, old_book]), (late_receipt, [late_book]))
    )
    proof = opening_quote_clock.quote_clock(
        raw,
        opening=opening,
        minutes=1,
        started=opening,
        finished=late_receipt,
        subscriptions=[opening],
        continuous=True,
        allowed_channels={"q"},
        mixed_frames=(),
        expected_frame_count=2,
    )
    result = quote_reconciliation.compare_window(
        raw,
        [
            ("XLF", before, old_book, None),
            ("XLF", newest, late_book, None),
            ("SPY", newest, absent_book, None),
        ],
        opening,
        1,
        proof,
    )
    assert result["quote_record_comparison"]["XLF"] == {
        "exact_matches": 2,
        "stream_only": 1,
        "historical_only": 0,
        "timestamps_with_unmatched_quotes_in_both_sources": 0,
        "extra_stream_copies_of_historical_identities": 1,
        "extra_historical_copies_of_stream_identities": 0,
    }
    assert (
        result["cutoffs"][0]["symbols"]["SPY"]["status"] == "historical_newer_unmatched_in_capture"
    )
    xlf = result["cutoffs"][0]["symbols"]["XLF"]
    assert xlf["status"] == "historical_newer_received_after_boundary"
    assert xlf["matched_late_receipt_at_utc"] == late_receipt.isoformat()
    assert xlf["receipt_visible"]["event_age_ns"] == 1_000_000_000
    assert xlf["historical_event_only"]["event_age_ns"] == 1
    assert "first_receipt_at_utc" not in xlf["historical_event_only"]


def test_first_complete_grid_commit_keeps_the_separate_fsync_boundary():
    cutoff = datetime(2026, 12, 1, 15, tzinfo=UTC)
    deadline = cutoff + timedelta(seconds=45)
    commit_at = cutoff + timedelta(microseconds=1)
    record = {"frames_prefix_bytes": 512, "committed_at_utc": commit_at.isoformat()}
    result = verify.verify_complete_grid_commit(record, (512, cutoff), cutoff, deadline, deadline)
    assert result["received_at_utc"] == cutoff.isoformat()
    assert result["status"] == "verified"
    assert result["committed_by_model_cutoff"] is False
    assert result["committed_by_capture_deadline"] is True
    wrong_prefix = verify.verify_complete_grid_commit(
        record, (511, cutoff), cutoff, deadline, deadline
    )
    assert wrong_prefix["status"] == "invalid"
    wrong_clock = verify.verify_complete_grid_commit(
        record, (512, commit_at + timedelta(microseconds=1)), cutoff, deadline, deadline
    )
    assert wrong_clock["status"] == "invalid"
    assert verify.verify_complete_grid_commit(None, None, cutoff, deadline, deadline) == {
        "status": "not_observed"
    }


def test_opening_status_disconnect_blocks_until_a_new_subscription_and_message():
    session = date(2026, 12, 1)
    opening, _ = probe.opening_bounds(session)
    restarted = opening + probe.MINUTE
    interrupted = restarted - timedelta(seconds=1)
    before = interrupted - timedelta(microseconds=1)
    fresh = restarted + timedelta(microseconds=1)
    receipts = [
        StatusReceipt(
            "iex", before, {"T": "s", "S": "XLF", "z": "B", "sc": "3", "t": opening.isoformat()}
        ),
        StatusReceipt(
            "iex", fresh, {"T": "s", "S": "XLF", "z": "B", "sc": "3", "t": fresh.isoformat()}
        ),
    ]

    def snapshot(cutoff):
        return verify.opening_status_snapshot(
            receipts, (opening, restarted), session, cutoff, status_interruptions=(interrupted,)
        )

    earlier = snapshot(before)
    assert earlier["symbols"]["XLF"]["state"] == "resumed"
    assert "last_interruption_at_utc" not in earlier
    down = snapshot(interrupted)
    assert down["last_interruption_at_utc"] == interrupted.isoformat()
    assert down["symbols"] == {
        symbol: {"state": "subscription_interrupted"} for symbol in probe.SYMBOLS
    }
    after = snapshot(restarted)
    assert after["symbols"]["XLF"]["state"] == "exchange_status_unverified"
    assert snapshot(fresh)["symbols"]["XLF"]["received_at_utc"] == fresh.isoformat()


def test_quote_connection_audit_drops_books_across_disconnect_and_keeps_old_report(
    tmp_path, monkeypatch, capsys
):
    minutes = probe.MODEL_MINUTES
    session = date(2026, 12, 1)
    archive = probe.opening_archive(tmp_path, session, minutes) / "iex-fixture"
    archive.mkdir(parents=True)
    _, opening, deadline = save_opening(archive, minutes)
    interrupted = opening + 2 * probe.MINUTE
    restarted = opening + 3 * probe.MINUTE
    received = restarted + timedelta(microseconds=1)

    def frame(at, *symbols):
        rows = [
            {
                "T": "q",
                "S": symbol,
                "t": at.isoformat(),
                "bx": "V",
                "bp": 100,
                "bs": 1,
                "ax": "V",
                "ap": 102,
                "as": 1,
            }
            for symbol in symbols
        ]
        return json.dumps({"received_at": at.isoformat(), "raw": json.dumps(rows)}) + "\n"

    quote_path = archive / probe.QUOTE_FRAMES_FILE
    first = frame(opening + timedelta(seconds=30), "XLF", "SPY")
    last = frame(received, "XLF")
    quote_path.write_text(first + last)
    bars = archive / "frames.jsonl"
    bars.write_bytes(b"")
    manifest_path = archive / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    channels = probe.requested_channels(False, True, include_quotes=True)
    subscriptions = [manifest["subscriptions_at"][0], restarted.isoformat()]
    manifest.update(
        status="incomplete",
        interruptions=["ConnectionClosedError"],
        status_interruptions_at=[interrupted.isoformat()],
        subscriptions_at=subscriptions,
        subscription=channels,
        subscription_frames=[
            {"received_at": at, "raw": json.dumps([{"T": "subscription", **channels}])}
            for at in subscriptions
        ],
        arrivals=[],
        record_count=0,
        missing=[
            [symbol, (opening + offset * probe.MINUTE).isoformat()]
            for symbol in probe.SYMBOLS
            for offset in range(minutes)
        ],
        frames_sha256=sha256(bars),
        quote_frames_sha256=sha256(quote_path),
        quote_frame_count=2,
    )
    manifest_path.write_text(json.dumps(manifest))
    original = verify.verify_attempt(archive, session, opening, deadline, minutes=minutes)
    old_path = archive / "verification.json"
    old_path.write_text(json.dumps(original))
    old_proof = old_path.read_bytes()
    assert (
        original["quote_observations"]["cutoffs"][1]["symbols"]["SPY"]["status"]
        == "two_sided_quote"
    )

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "verify",
            "--root",
            str(tmp_path),
            "--session",
            session.isoformat(),
            "--minutes",
            str(minutes),
            "--audit-quote-connections",
        ],
    )
    assert verify.main() == 1
    recorded = json.loads(capsys.readouterr().out)
    path = archive / "quote-connection-audit.json"
    assert json.loads(path.read_bytes()) == recorded
    assert path.with_suffix(".publication.json").is_file()
    assert old_path.read_bytes() == old_proof
    connection = recorded["quote_observations"]
    assert (
        connection["status"] == "unverified" and not connection["continuous_subscription_from_open"]
    )
    early, outage, new_connection, refreshed = connection["cutoffs"][:4]
    assert early["symbols"]["SPY"]["status"] == "two_sided_quote"
    assert outage["connection_state"] == "no_active_subscription"
    assert outage["symbols"]["SPY"]["status"] == "no_visible_quote"
    assert new_connection["subscription_at_utc"] == restarted.isoformat()
    assert new_connection["symbols"]["XLF"]["status"] == "no_visible_quote"
    assert refreshed["symbols"]["XLF"]["first_receipt_at_utc"] == received.isoformat()
    assert refreshed["symbols"]["SPY"]["status"] == "no_visible_quote"

    manifest.pop("status_interruptions_at")
    manifest_path.write_text(json.dumps(manifest))
    audit, _, _ = verify.read_opening_versions(
        archive, session, opening, deadline, minutes=minutes, connection_scoped_quotes=True
    )
    assert audit["quote_observations"]["reason"] == "subscription_interruption_clocks_unrecorded"

    quote_path.write_text(first + frame(interrupted + timedelta(microseconds=1), "SPY") + last)
    manifest.update(
        status_interruptions_at=[interrupted.isoformat()],
        quote_frame_count=3,
        quote_frames_sha256=sha256(quote_path),
    )
    manifest_path.write_text(json.dumps(manifest))
    audit, _, _ = verify.read_opening_versions(
        archive, session, opening, deadline, minutes=minutes, connection_scoped_quotes=True
    )
    assert audit["quote_observations"] == {
        "status": "invalid",
        "reason": "Opening quote receipt falls inside an observed subscription interruption",
    }


def test_opening_status_received_by_the_cutoff_can_miss_the_committed_prefix(tmp_path):
    minutes = probe.MODEL_MINUTES
    session, opening, deadline = save_opening(tmp_path, minutes, final_delay_ms=0)
    cutoff = opening + minutes * probe.MINUTE
    frames_path = tmp_path / "frames.jsonl"
    frames = [json.loads(line) for line in frames_path.read_text().splitlines()]
    final = frames[-1]
    messages = json.loads(final["raw"])
    messages.append({"T": "s", "S": "XLF", "z": "B", "sc": "3", "t": cutoff.isoformat()})
    final["raw"] = json.dumps(messages)
    prefix = probe.CutoffPrefix(cutoff)
    lines = []
    for row in frames:
        line = json.dumps(row) + "\n"
        lines.append(line)
        received = verify.parse_utc(row["received_at"])
        bar_rows, statuses = probe.partition_opening_frame(json.loads(row["raw"]), True)
        selected = probe.opening_bar_events(
            row["raw"], bar_rows, received, opening, session, minutes=minutes
        )
        delay = timedelta(microseconds=1) if statuses else timedelta(0)
        prefix.track(line, selected, received + delay)
    frames_path.write_text("".join(lines))

    checkpoint = tmp_path / probe.LIVE_CUTOFF_FILE
    checkpoint.write_text(json.dumps(prefix.snapshot(session, opening, cutoff, minutes)))
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    channels = probe.requested_channels(False, True)
    manifest.update(
        subscription=channels,
        subscription_frames=[
            {
                "received_at": manifest["subscriptions_at"][0],
                "raw": json.dumps([{"T": "subscription", **channels}]),
            }
        ],
        frames_sha256=sha256(frames_path),
        live_cutoff_sha256=sha256(checkpoint),
    )
    manifest_path.write_text(json.dumps(manifest))

    result = verify.verify_attempt(tmp_path, session, opening, deadline, minutes=minutes)
    received = result["trading_status_observations"]["cutoffs"][0]
    committed = result["live_cutoff_observation"]["trading_status_at_cutoff"]
    assert received["symbols"]["XLF"]["state"] == "resumed"
    assert committed["symbols"]["XLF"]["state"] == "exchange_status_unverified"

    manifest.update(status="incomplete", interruptions=["OSError"])
    manifest_path.write_text(json.dumps(manifest))
    legacy = verify.verify_attempt(tmp_path, session, opening, deadline, minutes=minutes)
    assert legacy["trading_status_observations"]["cutoffs"][0]["symbols"]["XLF"] == {
        "state": "subscription_continuity_unverified"
    }

    manifest["status_interruptions_at"] = [cutoff.isoformat()]
    manifest_path.write_text(json.dumps(manifest))
    result = verify.verify_attempt(tmp_path, session, opening, deadline, minutes=minutes)
    assert result["status"] == "incomplete"
    assert not result["trading_status_observations"]["continuous_subscription"]
    received = result["trading_status_observations"]["cutoffs"][0]
    committed = result["live_cutoff_observation"]["trading_status_at_cutoff"]
    assert received == committed
    assert received["last_interruption_at_utc"] == cutoff.isoformat()
    assert received["symbols"]["XLF"] == {"state": "subscription_interrupted"}

    for invalid in ([], [(deadline + timedelta(seconds=2)).isoformat()]):
        manifest["status_interruptions_at"] = invalid
        manifest_path.write_text(json.dumps(manifest))
        with pytest.raises(ValueError, match="Invalid status interruption timestamps"):
            verify.verify_attempt(tmp_path, session, opening, deadline, minutes=minutes)


def save_opening(tmp_path, minutes, *, omit_final_spy=False, final_delay_ms=1240):
    session = date(2026, 12, 1)
    opening, deadline = probe.opening_bounds(session, minutes=minutes)
    started = opening - probe.MINUTE
    finished = deadline + timedelta(seconds=1)
    arrivals, frames = [], []
    for minute in range(minutes):
        start = opening + minute * probe.MINUTE
        delay = final_delay_ms if minute == minutes - 1 else 1240
        received = start + probe.MINUTE + timedelta(milliseconds=delay)
        messages = [
            {"T": "b", "S": symbol, "t": start.isoformat(), **BAR_VALUES}
            for symbol in probe.SYMBOLS
            if not (omit_final_spy and minute == minutes - 1 and symbol == "SPY")
        ]
        raw = json.dumps(messages)
        frames.append({"raw": raw, "received_at": received.isoformat()})
        observations = probe.opening_observations(
            raw, messages, received, opening, session, minutes=minutes
        )
        arrivals.extend(map(probe.arrival_record, observations))
    transcript = tmp_path / "frames.jsonl"
    transcript.write_text("".join(json.dumps(frame) + "\n" for frame in frames))
    early = any(row["receive_delay_ms"] < 0 for row in arrivals)
    manifest = {
        "provider": probe.URL,
        "feed": probe.FEED,
        "session_date_et": session.isoformat(),
        "adjustment": "raw_stream",
        "subscription": {"bars": list(probe.SYMBOLS)},
        "first_minute_utc": opening.isoformat(),
        "last_minute_utc": (opening + (minutes - 1) * probe.MINUTE).isoformat(),
        "deadline_utc": deadline.isoformat(),
        "started_at": started.isoformat(),
        "finished_at": finished.isoformat(),
        "subscriptions_at": [(opening - timedelta(seconds=30)).isoformat()],
        "status": "incomplete" if omit_final_spy or early else "complete",
        "interruptions": [],
        "arrivals": arrivals,
        "record_count": len(arrivals),
        "missing": (
            [["SPY", (opening + (minutes - 1) * probe.MINUTE).isoformat()]]
            if omit_final_spy
            else []
        ),
        "duplicates": [],
        "bar_before_end": early,
        "frames_sha256": sha256(transcript),
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return session, opening, deadline


@pytest.fixture
def saved_opening(tmp_path):
    return save_opening(tmp_path, probe.PROBE_MINUTES)


@pytest.mark.parametrize("omit_final_spy", [False, True])
def test_model_window_separates_delivery_from_decision_cutoff(tmp_path, omit_final_spy):
    model_minutes = probe.MODEL_MINUTES
    bounds = save_opening(tmp_path, model_minutes, omit_final_spy=omit_final_spy)
    result = verify.verify_attempt(tmp_path, *bounds, minutes=model_minutes)
    assert result["status"] == ("incomplete" if omit_final_spy else "verified")
    assert result["record_count"] == 60 - int(omit_final_spy)
    assert result["replay_visibility_checks"] == (0 if omit_final_spy else 120)
    at_cutoff = result["model_input_cutoff"]
    assert at_cutoff["cutoff_at_utc"] == "2026-12-01T15:00:00+00:00"
    assert at_cutoff["recorded_bars_by_symbol"] == {"XLF": 29, "SPY": 29}
    assert at_cutoff["missing_at_cutoff"] == [
        [symbol, "2026-12-01T14:59:00+00:00"] for symbol in probe.SYMBOLS
    ]
    assert not at_cutoff["complete_minute_grid_at_cutoff"]
    assert probe.opening_archive(tmp_path, bounds[0], model_minutes) != probe.opening_archive(
        tmp_path, bounds[0], probe.PROBE_MINUTES
    )


def test_opening_cutoff_excludes_bars_received_before_their_end(tmp_path):
    minutes = probe.MODEL_MINUTES
    session, opening, deadline = save_opening(tmp_path, minutes, final_delay_ms=-0.001)
    cutoff = opening + minutes * probe.MINUTE
    prefix = probe.CutoffPrefix(cutoff)
    for line in (tmp_path / "frames.jsonl").read_text().splitlines(keepends=True):
        envelope = json.loads(line)
        received = verify.parse_utc(envelope["received_at"])
        raw = envelope["raw"]
        observations = probe.opening_bar_events(
            raw, probe.decode_message(raw), received, opening, session, minutes=minutes
        )
        prefix.track(line, observations, received)
    receipt = prefix.snapshot(session, opening, cutoff, minutes)
    live_path = tmp_path / probe.LIVE_CUTOFF_FILE
    live_path.write_text(json.dumps(receipt))
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps({**json.loads(manifest.read_bytes()), "live_cutoff_sha256": sha256(live_path)})
    )

    result = verify.verify_attempt(tmp_path, session, opening, deadline, minutes=minutes)
    assert result["status"] == "incomplete"
    assert result["record_count"] == 60
    assert result["replay_visibility_checks"] == 0
    assert result["blockers"] == [
        "missing_duplicate_or_early_bar",
        "capture_incomplete_or_interrupted",
    ]
    assert result["model_input_cutoff"]["recorded_bars_by_symbol"] == {"XLF": 29, "SPY": 29}
    live = result["live_cutoff_observation"]
    assert live["status"] == "verified"
    assert live["initial_bars_by_symbol"] == {"XLF": 29, "SPY": 29}
    assert not live["complete_initial_grid"]


@pytest.mark.parametrize("fsync_delay", [timedelta(0), timedelta(microseconds=1)])
@pytest.mark.parametrize("with_commit_table", [False, True])
def test_live_prefix_excludes_locally_received_bars_committed_after_cutoff(
    tmp_path, fsync_delay, with_commit_table
):
    session = date(2026, 12, 1)
    minutes = probe.MODEL_MINUTES
    archive = probe.opening_archive(tmp_path, session, minutes) / "iex-fixture"
    archive.mkdir(parents=True)
    _, opening, deadline = save_opening(archive, minutes, final_delay_ms=0)
    cutoff = opening + minutes * probe.MINUTE
    state = probe.CutoffPrefix(cutoff)
    commits = []
    prefix_bytes = 0
    for line in (archive / "frames.jsonl").read_text().splitlines(keepends=True):
        envelope = json.loads(line)
        received = verify.parse_utc(envelope["received_at"])
        raw = envelope["raw"]
        events = probe.opening_bar_events(
            raw, probe.decode_message(raw), received, opening, session, minutes=minutes
        )
        committed = received + fsync_delay
        state.track(line, events, committed)
        prefix_bytes += len(line.encode())
        commits.append(
            {"frames_prefix_bytes": prefix_bytes, "committed_at_utc": committed.isoformat()}
        )
    stamp = cutoff + timedelta(milliseconds=2)
    receipt = state.snapshot(session, opening, stamp, minutes)
    live_path = archive / probe.LIVE_CUTOFF_FILE
    live_path.write_text(json.dumps(receipt))
    manifest_path = archive / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["live_cutoff_sha256"] = sha256(live_path)
    if with_commit_table:
        manifest["frame_commits"] = commits
    manifest_path.write_text(json.dumps(manifest))

    result = verify.verify_attempt(archive, session, opening, deadline, minutes=minutes)
    assert result["model_input_cutoff"]["complete_minute_grid_at_cutoff"]
    count = 29 if fsync_delay else 30
    assert result["live_cutoff_observation"]["initial_bars_by_symbol"] == {
        "XLF": count,
        "SPY": count,
    }
    expected = (
        ("opening_bars_not_committed_at_cutoff", 3)
        if fsync_delay
        else ("opening_minute_grid_available", 0)
    )
    assert verify.cutoff_outcome(result) == expected
    assert arrival_delays.audit_session(tmp_path, session, deadline)["status"] == (
        "capture_not_observed"
    )
    arrival = arrival_delays.audit_session(
        tmp_path, session, verify.parse_utc(manifest["finished_at"])
    )
    assert arrival["status"] == "verified"
    assert arrival["receipt_clock_cutoff"]["complete_minute_grid_at_cutoff"]
    assert arrival["local_frame_receipt"]["final_pair_delay_us"] == 0
    assert arrival["local_frame_receipt"]["first_complete_grid_utc"] == cutoff.isoformat()
    assert arrival["live_commit_prefix"]["initial_bars_by_symbol"] == {"XLF": count, "SPY": count}
    disk = arrival["local_frame_commit"]
    if with_commit_table:
        assert disk["final_pair_delay_us"] == fsync_delay // timedelta(microseconds=1)
        assert disk["first_complete_grid_utc"] == (cutoff + fsync_delay).isoformat()
    else:
        assert disk == {"status": "not_recorded"}
    report, code = opening_batch.audit(
        tmp_path, session, session, deadline + 4 * probe.MINUTE, recover=True
    )
    assert code == expected[1]
    recorded = report["sessions"][str(session)]
    assert recorded["capture_status"] == ("late" if fsync_delay else "ready")
    assert recorded["bars_available_by_symbol"] == {"XLF": count, "SPY": count}
    assert recorded["receive_clock_cutoff"]["recorded_bars_by_symbol"] == {"XLF": 30, "SPY": 30}
    assert recorded["manifest_sha256"] == sha256(manifest_path)
    trace = recorded["offline_no_trade_trace"]
    assert trace[0]["visible_bar_count"] == count * 2
    assert trace[0]["commit_prefix_sha256"] == receipt["frames_prefix_sha256"]
    assert trace[0]["availability_clock"] == (
        "local_frame_commit" if with_commit_table else "verified_commit_prefix"
    )
    assert trace[0]["decision"]["no_trade_reason"] == (
        "opening_bars_unavailable" if fsync_delay else "execution_disabled"
    )
    assert trace[-1]["visible_bar_count"] == 60
    assert trace[-1]["availability_clock"] == (
        "local_frame_commit" if with_commit_table else "local_frame_receipt"
    )
    expected_full_grid = cutoff + fsync_delay if with_commit_table else cutoff
    assert recorded["complete_grid_available_at_utc"] == expected_full_grid.isoformat()
    assert json.loads((archive / "verification.json").read_bytes()) == result

    live_path.write_text(
        json.dumps({**receipt, "frames_prefix_bytes": receipt["frames_prefix_bytes"] + 1})
    )
    manifest["live_cutoff_sha256"] = sha256(live_path)
    manifest_path.write_text(json.dumps(manifest))
    changed = verify.verify_attempt(archive, session, opening, deadline, minutes=minutes)
    assert changed["status"] == "verified"
    assert "prefix" in changed["live_cutoff_observation"]["reason"]
    assert verify.cutoff_outcome(changed) == ("live_cutoff_observation_unverified", 1)
    invalid = arrival_delays.audit_session(
        tmp_path, session, verify.parse_utc(manifest["finished_at"])
    )
    assert (
        invalid["status"] == "unverified" and invalid["live_commit_prefix"]["status"] == "invalid"
    )
    assert invalid["local_frame_receipt"] == arrival["local_frame_receipt"]

    live_path.unlink()
    manifest["live_cutoff_sha256"] = None
    manifest_path.write_text(json.dumps(manifest))
    absent = verify.verify_attempt(archive, session, opening, deadline, minutes=minutes)
    assert absent["live_cutoff_observation"] == {"status": "not_recorded"}
    assert verify.cutoff_outcome(absent) == ("live_cutoff_observation_unverified", 1)
    missing = arrival_delays.audit_session(
        tmp_path, session, verify.parse_utc(manifest["finished_at"])
    )
    assert missing["status"] == "unverified"


@pytest.mark.parametrize(
    ("omit_final", "delay", "code", "reason"),
    [
        (False, 0, 0, "opening_minute_grid_available"),
        (False, 1240, 3, "opening_bars_unavailable_at_cutoff"),
        (True, 1240, 1, "capture_incomplete"),
    ],
)
def test_full_opening_cutoff_cli_archives_readiness_separately(
    tmp_path, monkeypatch, capsys, omit_final, delay, code, reason
):
    date_et = date(2026, 12, 1)
    minutes = probe.MODEL_MINUTES
    archive = probe.opening_archive(tmp_path, date_et, minutes) / "iex-fixture"
    archive.mkdir(parents=True)
    _, _, deadline = save_opening(archive, minutes, omit_final_spy=omit_final, final_delay_ms=delay)
    (archive.parent / "iex-orphan").mkdir()

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return deadline + timedelta(minutes=1)

    argv = ["verify", "--root", str(tmp_path), "--session", date_et.isoformat(), "--minutes", "30"]
    monkeypatch.setattr(verify, "datetime", Clock)
    monkeypatch.setattr(sys, "argv", argv)
    assert verify.main() == int(omit_final)
    verification = archive / "verification.json"
    original = verification.read_bytes()
    assert not (archive / "cutoff-readiness.json").exists()
    assert json.loads(capsys.readouterr().out)["status"] == (
        "incomplete" if omit_final else "verified"
    )
    monkeypatch.setattr(sys, "argv", [*argv, "--require-cutoff"])
    assert verify.main() == code
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["reason"] == reason
    assert receipt["status"] == ("ready" if code == 0 else "blocked")
    assert receipt["verification_sha256"] == sha256(verification)
    assert receipt == json.loads((archive / "cutoff-readiness.json").read_bytes())
    assert verification.read_bytes() == original


def test_batch_waits_until_verifier_schedule_then_distinguishes_absence_and_ambiguity(tmp_path):
    day = date(2026, 12, 1)
    open_at, _ = probe.opening_bounds(day, minutes=probe.MODEL_MINUTES)
    due = open_at + timedelta(minutes=33)
    date_key = day.isoformat()

    report, code = opening_batch.audit(tmp_path, day, day, due - timedelta(microseconds=1))
    assert report["counts"] == {"pending": 1} and code == 0
    assert "offline_no_trade_trace" not in report["sessions"][date_key]
    recorded_at = due + timedelta(milliseconds=1)
    report, code = opening_batch.audit(tmp_path, day, day, due, audit_clock=lambda: recorded_at)
    assert report["counts"] == {"missing": 1} and code == 1
    assert report["abstentions_by_reason"] == {"opening_capture_missing": 2}
    missing = report["sessions"][date_key]["offline_no_trade_trace"]
    assert [row["checkpoint"] for row in missing] == ["model_input_cutoff", "capture_deadline"]
    assert {row["decision"]["available_at"] for row in missing} == {
        recorded_at.isoformat().replace("+00:00", "Z")
    }
    assert all(row["decision"]["as_of"] < row["decision"]["available_at"] for row in missing)
    assert [row["visible_bar_count"] for row in missing] == [0, 0]

    parent = probe.opening_archive(tmp_path, day, probe.MODEL_MINUTES)
    first = parent / "iex-first"
    first.mkdir(parents=True)
    report, code = opening_batch.audit(tmp_path, day, day, due)
    assert report["counts"] == {"missing": 1} and code == 1
    assert report["abstentions_by_reason"] == {"opening_capture_missing": 2}

    marker = {"session_date_et": date_key, "feed": "iex", "started_at": open_at.isoformat()}
    (first / probe.CAPTURE_START_FILE).write_text(json.dumps(marker))
    report, code = opening_batch.audit(tmp_path, day, day, due)
    assert report["counts"] == {"unfinished": 1} and code == 1
    assert report["abstentions_by_reason"] == {"opening_capture_unfinished": 2}
    second = parent / "iex-second"
    second.mkdir()
    (second / probe.CAPTURE_START_FILE).write_text(json.dumps(marker))
    report, code = opening_batch.audit(tmp_path, day, day, due)
    assert report["sessions"][date_key]["attempt_count"] == 2
    assert report["counts"] == {"ambiguous": 1} and code == 1
    assert report["abstentions_by_reason"] == {"opening_capture_ambiguous": 2}


def test_opening_audits_ignore_attempts_started_after_the_replay_clock(tmp_path):
    day = date(2026, 12, 1)
    parent = probe.opening_archive(tmp_path, day, probe.MODEL_MINUTES)
    archive = parent / "iex-fixture"
    archive.mkdir(parents=True)
    _, opening, deadline = save_opening(archive, probe.MODEL_MINUTES)
    checked_at = opening + timedelta(minutes=34)
    original_batch = opening_batch.audit(tmp_path, day, day, checked_at)
    original_context = employment_cutoffs.opening_at_entry(
        tmp_path, day, checked_at, opening, deadline
    )

    later = parent / "iex-future"
    later.mkdir()
    assert opening_batch.audit(tmp_path, day, day, checked_at) == original_batch
    assert (
        employment_cutoffs.opening_at_entry(tmp_path, day, checked_at, opening, deadline)
        == original_context
    )
    later_start = checked_at + timedelta(microseconds=1)
    (later / probe.CAPTURE_START_FILE).write_text(
        json.dumps(
            {
                "session_date_et": day.isoformat(),
                "feed": "iex",
                "started_at": later_start.isoformat(),
            }
        )
    )
    (later / "manifest.json").write_text("unreadable future manifest")
    assert opening_batch.audit(tmp_path, day, day, checked_at) == original_batch
    assert (
        employment_cutoffs.opening_at_entry(tmp_path, day, checked_at, opening, deadline)
        == original_context
    )
    assert opening_batch.audit(tmp_path, day, day, later_start)[0]["counts"] == {"invalid": 1}


def test_started_capture_with_future_manifest_finishes_only_at_its_own_clock(tmp_path):
    day = date(2026, 12, 1)
    archive = probe.opening_archive(tmp_path, day, probe.MODEL_MINUTES) / "iex-fixture"
    archive.mkdir(parents=True)
    _, opening, deadline = save_opening(archive, probe.MODEL_MINUTES)
    checked_at = opening + timedelta(minutes=34)
    finished = checked_at + timedelta(microseconds=1)
    manifest = archive / "manifest.json"
    metadata = json.loads(manifest.read_bytes())
    metadata["finished_at"] = finished.isoformat()
    manifest.write_text(json.dumps(metadata))
    (archive / probe.CAPTURE_START_FILE).write_text(
        json.dumps(
            {
                "session_date_et": day.isoformat(),
                "feed": "iex",
                "started_at": metadata["started_at"],
            }
        )
    )

    before = opening_batch.audit(tmp_path, day, day, checked_at)[0]["sessions"][day.isoformat()]
    assert before["capture_status"] == "unfinished"
    assert [item["visible_bar_count"] for item in before["offline_no_trade_trace"]] == [0, 0]
    assert employment_cutoffs.opening_at_entry(tmp_path, day, checked_at, opening, deadline) == {
        "status": "unfinished",
        "attempts_without_manifest": [archive.name],
    }
    completed = employment_cutoffs.opening_at_entry(tmp_path, day, finished, opening, deadline)
    assert completed["status"] == "verified"
    assert completed["capture_finished_at_utc"] == finished.isoformat()


@pytest.mark.parametrize(
    ("omit_final", "delay", "expected_status", "expected_code", "gap"),
    [
        (False, 0, "ready", 0, 0),
        (False, 1240, "late", 3, 1240),
        (True, 1240, "incomplete", 1, None),
    ],
)
def test_batch_replays_frames_and_recovers_only_missing_receipts(
    tmp_path, omit_final, delay, expected_status, expected_code, gap
):
    day = date(2026, 12, 1)
    archive = probe.opening_archive(tmp_path, day, probe.MODEL_MINUTES) / "iex-fixture"
    archive.mkdir(parents=True)
    _, open_at, _ = save_opening(
        archive, probe.MODEL_MINUTES, omit_final_spy=omit_final, final_delay_ms=delay
    )
    now = open_at + timedelta(minutes=34)
    report, code = opening_batch.audit(tmp_path, day, day, now)
    session = report["sessions"][day.isoformat()]
    assert session["capture_status"] == expected_status
    assert session["milliseconds_after_cutoff"] == gap
    assert session["verification"]["status"] == "missing" and code == 1
    blocked = session["offline_no_trade_trace"]
    reason = "opening_capture_incomplete" if omit_final else "opening_verification_missing"
    assert report["abstentions_by_reason"] == {reason: 2}
    assert [row["visible_bar_count"] for row in blocked] == [0, 0]
    assert all(len(row["missing_at_cutoff"]) == 60 for row in blocked)
    assert not (archive / "verification.json").exists()

    report, code = opening_batch.audit(tmp_path, day, day, now, recover=True)
    assert report["sessions"][day.isoformat()]["verification"] == {
        "status": "verified",
        "recovered_files": (
            "verification.json",
            "cutoff-readiness.json",
            "verification.publication.json",
        ),
    }
    assert code == expected_code
    report, code = opening_batch.audit(tmp_path, day, day, now)
    assert code == expected_code
    session = report["sessions"][day.isoformat()]
    assert session["verification"]["recovered_files"] == ()
    if omit_final:
        assert session["offline_no_trade_trace"] == blocked
    else:
        trace = session["offline_no_trade_trace"]
        assert trace[0]["checkpoint"] == "model_input_cutoff"
        assert trace[0]["visible_bar_count"] == (58 if delay else 60)
        assert trace[-1]["visible_bar_count"] == 60
        assert trace[0]["decision"]["no_trade_reason"] == (
            "opening_bars_unavailable" if delay else "execution_disabled"
        )
        assert trace[-1]["decision"]["no_trade_reason"] == "execution_disabled"
        assert {row["decision"]["proposed_side"] for row in trace} == {"none"}
        assert trace[0]["decision"]["decision_id"] != blocked[0]["decision"]["decision_id"]


def test_full_opening_trace_keeps_the_last_late_bar_out_until_its_receipt(tmp_path):
    minutes = probe.MODEL_MINUTES
    session, opening, deadline = save_opening(tmp_path, minutes)
    _, observations = verify.read_attempt(tmp_path, session, opening, deadline, minutes=minutes)
    cutoff = opening + minutes * probe.MINUTE
    last_spy = observations[-1]
    assert last_spy.symbol == "SPY"
    early_spy = cutoff + timedelta(microseconds=3)
    observations[-1] = type(last_spy).model_validate(
        {
            **last_spy.model_dump(),
            "received_time": early_spy,
            "retrieval_time": early_spy,
            "available_at": early_spy,
        }
    )
    completed = observations[-2].available_at
    trace = opening_batch.opening_trace(session, opening, deadline, observations, cutoff, completed)
    assert [row["visible_bar_count"] for row in trace] == [58, 59, 60, 60]
    assert trace[1]["missing_at_cutoff"] == [
        {"symbol": "XLF", "bar_start_utc": "2026-12-01T14:59:00+00:00"}
    ]
    assert trace[2]["decision"]["as_of"] == completed.isoformat().replace("+00:00", "Z")
    assert trace[2]["decision"]["features"] == {}
    last_xlf = observations[-2]
    observations[-2] = last_xlf.model_copy(
        update={"bar": last_xlf.bar.model_copy(update={"volume": last_xlf.bar.volume + 1})}
    )
    revised = opening_batch.opening_trace(
        session, opening, deadline, observations, cutoff, completed
    )
    assert revised[:2] == trace[:2]
    assert revised[2]["decision"]["visible_data_hash"] != trace[2]["decision"]["visible_data_hash"]


def test_bar_version_audit_preserves_the_original_receipt_and_flags_differences(tmp_path):
    session = date(2026, 12, 1)
    minutes = probe.MODEL_MINUTES
    archive = probe.opening_archive(tmp_path, session, minutes) / "iex-fixture"
    archive.mkdir(parents=True)
    _, opening, deadline = save_opening(archive, minutes)
    opening_batch.audit(tmp_path, session, session, opening + timedelta(minutes=34), recover=True)
    before = (archive / "frames.jsonl").read_bytes()

    bars = {
        symbol: [
            {"t": (opening + offset * probe.MINUTE).isoformat(), **BAR_VALUES, "n": 1, "vw": 50}
            for offset in range(minutes)
        ]
        for symbol in probe.SYMBOLS
    }
    bars["XLF"][0]["c"] = 50.25
    missing = bars["SPY"].pop()["t"]
    requests = []

    class Client:
        def pages(self, kind, params):
            assert kind == "bars" and params == versions.historical_request(opening)
            assert params["feed"] == "iex" and params["adjustment"] == "raw"
            requests.append(params)
            payload = {"bars": bars, "next_page_token": None}
            yield Page(
                json.dumps(payload).encode(), payload, params, (deadline + probe.MINUTE).isoformat()
            )

    receipt = versions.audit(tmp_path, session, Client())
    assert versions.audit(tmp_path, session) == receipt
    with_revisions = versions.audit(tmp_path, session, include_revisions=True)
    assert with_revisions.pop("revisions_vs_history") == {
        "status": "updated_bar_channel_unobserved",
        "checkpoints": [],
    }
    assert with_revisions == receipt
    assert len(requests) == 1
    assert (archive / "frames.jsonl").read_bytes() == before
    assert receipt["symbols"]["SPY"]["missing_historical_minutes_utc"] == [missing]
    xlf = receipt["symbols"]["XLF"]
    assert xlf["matched_minutes"] == 30
    assert xlf["exact_ohlcv_matches"] == 29
    assert xlf["field_counts"]["close"] == {"equal": 29, "different": 1, "unavailable": 0}
    assert xlf["field_counts"]["trade_count"]["unavailable"] == 30
    assert xlf["minute_differences"][0] == {
        "bar_start_utc": opening.isoformat(),
        "initial_available_at_utc": (
            opening + probe.MINUTE + timedelta(milliseconds=1240)
        ).isoformat(),
        "different_fields": ["close"],
        "unavailable_fields": ["trade_count", "vwap"],
    }


def test_batch_recovery_leaves_conflicting_receipts_and_changed_frames_intact(tmp_path):
    day = date(2026, 12, 1)
    archive = probe.opening_archive(tmp_path, day, probe.MODEL_MINUTES) / "iex-fixture"
    archive.mkdir(parents=True)
    _, open_at, _ = save_opening(archive, probe.MODEL_MINUTES)
    now = open_at + timedelta(minutes=34)
    opening_batch.audit(tmp_path, day, day, now, recover=True)

    receipt = archive / "cutoff-readiness.json"
    altered = b'{"status": "ready"}'
    receipt.write_bytes(altered)
    report, code = opening_batch.audit(tmp_path, day, day, now, recover=True)
    assert report["sessions"][str(day)]["verification"]["status"] == "invalid"
    assert report["abstentions_by_reason"] == {"opening_verification_invalid": 2}
    assert receipt.read_bytes() == altered and code == 1

    transcript = archive / "frames.jsonl"
    transcript.write_bytes(transcript.read_bytes() + b" ")
    report, code = opening_batch.audit(tmp_path, day, day, now, recover=True)
    assert report["counts"] == {"invalid": 1} and code == 1
    assert report["abstentions_by_reason"] == {"opening_capture_invalid": 2}
    assert receipt.read_bytes() == altered


def test_batch_writes_one_trace_per_due_session_with_audit_receipt_times(
    tmp_path, monkeypatch, capsys
):
    first, second = date(2026, 12, 1), date(2026, 12, 2)
    archive = probe.opening_archive(tmp_path, first, probe.MODEL_MINUTES) / "iex-fixture"
    archive.mkdir(parents=True)
    save_opening(archive, probe.MODEL_MINUTES, final_delay_ms=0)
    start = datetime(2026, 12, 2, 15, 8, tzinfo=UTC)
    now = iter((start, start + timedelta(milliseconds=5), start + timedelta(milliseconds=6)))

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return next(now)

    monkeypatch.setattr(opening_batch, "datetime", Clock)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "audit",
            "--root",
            str(tmp_path),
            "--start",
            str(first),
            "--end",
            str(second),
            "--recover-verification",
            "--write-report",
        ],
    )
    assert opening_batch.main() == 1
    printed = json.loads(capsys.readouterr().out)
    receipt = tmp_path / printed.pop("status_receipt")
    assert json.loads(receipt.read_bytes()) == printed
    assert printed["abstentions_by_reason"] == {
        "execution_disabled": 2,
        "opening_capture_missing": 2,
    }
    for offset, day in ((5, first), (6, second)):
        trace = printed["sessions"][str(day)]["offline_no_trade_trace"]
        assert [item["checkpoint"] for item in trace] == ["model_input_cutoff", "capture_deadline"]
        assert {item["decision"]["proposed_side"] for item in trace} == {"none"}
        assert {datetime.fromisoformat(item["decision"]["available_at"]) for item in trace} == {
            start + timedelta(milliseconds=offset)
        }


def test_batch_cli_can_archive_a_missing_capture_status(tmp_path, monkeypatch, capsys):
    day = "2026-12-01"

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return datetime(2026, 12, 1, 15, 8, tzinfo=UTC)

    monkeypatch.setattr(opening_batch, "datetime", Clock)
    monkeypatch.setattr(
        sys,
        "argv",
        ["batch", "--root", str(tmp_path), "--start", day, "--end", day, "--write-report"],
    )
    assert opening_batch.main() == 1
    output = json.loads(capsys.readouterr().out)
    receipt = tmp_path / output.pop("status_receipt")
    assert receipt.is_relative_to(tmp_path / opening_batch.STATUS_ARCHIVE)
    assert json.loads(receipt.read_bytes()) == output
    assert output["counts"] == {"missing": 1}


def test_archived_opening_reconstructs_replay_and_refuses_tampered_frame(tmp_path, saved_opening):
    result = verify.verify_attempt(tmp_path, *saved_opening)
    assert result["status"] == "verified" and result["replay_visibility_checks"] == 8
    assert result["maximum_local_receipt_delay_ms"] == 1240

    transcript = tmp_path / "frames.jsonl"
    transcript.write_bytes(transcript.read_bytes() + b" ")
    with pytest.raises(ValueError, match="Raw frame checksum mismatch"):
        verify.verify_attempt(tmp_path, *saved_opening)


def test_archived_opening_does_not_pass_after_a_disconnect(tmp_path, saved_opening):
    path = tmp_path / "manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["interruptions"] = ["ConnectionClosedError"]
    manifest["status"] = "incomplete"
    path.write_text(json.dumps(manifest))

    result = verify.verify_attempt(tmp_path, *saved_opening)
    assert result["record_count"] == 4
    assert result["status"] == "incomplete" and result["replay_visibility_checks"] == 0
    assert result["blockers"] == ["capture_incomplete_or_interrupted"]


def test_archived_opening_rejects_late_frame_with_matching_checksum(tmp_path, saved_opening):
    _, _, deadline = saved_opening
    transcript = tmp_path / "frames.jsonl"
    frames = [json.loads(line) for line in transcript.read_bytes().splitlines()]
    frames[-1]["received_at"] = (deadline + timedelta(microseconds=1)).isoformat()
    transcript.write_text("".join(json.dumps(frame) + "\n" for frame in frames))
    path = tmp_path / "manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["frames_sha256"] = sha256(transcript)
    path.write_text(json.dumps(manifest))

    with pytest.raises(ValueError, match="past the capture deadline"):
        verify.verify_attempt(tmp_path, *saved_opening)


def test_status_checks_due_stream_and_forward_coverage_independently(
    tmp_path, saved_opening, monkeypatch
):
    session, opening, deadline = saved_opening
    archive = tmp_path / probe.ARCHIVE / session.isoformat() / "iex-fixture"
    archive.mkdir(parents=True)
    for name in ("manifest.json", "frames.jsonl"):
        (tmp_path / name).rename(archive / name)
    state = {"bars": True, "quotes": True, "active": True}
    monkeypatch.setattr(status.forward, "archive_status", lambda *_: state)
    before = status.collect_status(tmp_path, session, opening, archive_only=True)
    assert before["status"] == "pending"
    assert before["iex_regular_quote_drill"]["status"] == "pending"
    assert before["sip_coverage"]["target_session_due"] is False
    anchor = opening + timedelta(minutes=10)
    absent = status.collect_status(tmp_path, session, anchor, archive_only=True)
    assert absent["status"] == "unverified"
    assert absent["opening_iex"]["status"] == "unverified"
    absent_trace = absent["opening_iex"]["offline_no_trade_trace"]
    assert [row["visible_bar_count"] for row in absent_trace] == [0, 0, 0]
    assert {row["decision"]["no_trade_reason"] for row in absent_trace} == {
        "opening_bars_unavailable"
    }

    proof = verify.verify_attempt(archive, session, opening, deadline)
    (archive / "verification.json").write_text(json.dumps(proof))
    morning = status.collect_status(tmp_path, session, anchor, archive_only=True)
    assert morning["status"] == "verified"
    assert morning["iex_regular_quote_drill"]["status"] == "unverified"
    assert morning["opening_iex"]["replay_visibility_checks"] == 8
    assert morning["sip_coverage"]["target_session_due"] is False
    trace = morning["opening_iex"]["offline_no_trade_trace"]
    assert [row["visible_bar_count"] for row in trace] == [0, 2, 4]
    assert [len(row["missing_at_cutoff"]) for row in trace] == [2, 2, 0]
    assert [row["decision"]["no_trade_reason"] for row in trace] == [
        "opening_bars_unavailable",
        "opening_bars_unavailable",
        "execution_disabled",
    ]
    assert {row["decision"]["proposed_side"] for row in trace} == {"none"}

    state["bars"] = False
    later = status.collect_status(
        tmp_path, session, opening + timedelta(hours=8), archive_only=True
    )
    assert later["phase"] == "after-close" and later["status"] == "unverified"
    assert later["opening_iex"]["status"] == "verified"
    assert later["sip_coverage"]["target_session_due"] is True

    proof["record_count"] = 7
    (archive / "verification.json").write_text(json.dumps(proof))
    broken = status.opening_status(tmp_path, session, opening, deadline, anchor)
    assert broken["status"] == "unverified"
    assert "disagrees" in broken["reason"]


def test_abstention_cutoff_hash_ignores_later_bar_payload(tmp_path, saved_opening):
    session, opening, deadline = saved_opening
    _, observations = verify.read_attempt(tmp_path, *saved_opening)
    original = status.trace_abstentions(session, opening, deadline, observations)
    assert original == status.trace_abstentions(session, opening, deadline, observations)
    revised = [*observations]
    last = revised[-1]
    revised[-1] = last.model_copy(
        update={"bar": last.bar.model_copy(update={"volume": last.bar.volume + 1})}
    )
    altered = status.trace_abstentions(session, opening, deadline, revised)
    assert original[:2] == altered[:2]
    assert (
        original[-1]["decision"]["visible_data_hash"]
        != altered[-1]["decision"]["visible_data_hash"]
    )


def test_saved_decision_audit_reconstructs_recovered_and_blocked_sessions(tmp_path):
    session = date(2026, 12, 1)
    next_session = date(2026, 12, 2)
    minutes = probe.MODEL_MINUTES
    archive = probe.opening_archive(tmp_path, session, minutes) / "iex-fixture"
    archive.mkdir(parents=True)
    _, opening, _ = save_opening(archive, minutes)
    checked_at = opening + timedelta(days=1, minutes=34)
    reconstruction = checked_at + timedelta(milliseconds=3)
    report, code = opening_batch.audit(
        tmp_path,
        session,
        next_session,
        checked_at,
        recover=True,
        audit_clock=lambda: reconstruction,
    )
    assert code == 1
    assert report["sessions"][str(session)]["verification"]["recovered_files"]
    assert report["sessions"][str(next_session)]["capture_status"] == "missing"
    path = tmp_path / "saved-status.json"
    path.write_text(json.dumps(report))
    fingerprint = sha256(path)

    verified = decision_audit.verify_receipt(tmp_path, path, expected_sha256=fingerprint)
    assert verified["status"] == "reproduced"
    assert verified["reporter_source_binding"] == "verified"
    assert verified["reporter_runtime_binding"] == "verified"
    assert report["reporter_sources"]["buddycore.bars"]
    assert report["reporter_sources"]["buddycore.clock"]
    assert report["reporter_runtime"]["exchange-calendars"]
    assert verified["decision_checkpoints"] == 6
    assert verified["sessions"][str(session)]["availability_clocks"] == ["local_frame_receipt"]
    assert verified["sessions"][str(next_session)]["availability_clocks"] == ["no_verified_input"]

    legacy_path = tmp_path / "saved-status-before-runtime-binding.json"
    legacy_path.write_text(
        json.dumps({key: value for key, value in report.items() if key != "reporter_runtime"})
    )
    legacy = decision_audit.verify_receipt(tmp_path, legacy_path)
    assert legacy["decision_checkpoints"] == verified["decision_checkpoints"]
    assert "reporter_runtime_binding" not in legacy

    decision = report["sessions"][str(session)]["offline_no_trade_trace"][0]["decision"]
    decision["visible_data_hash"] = "a" * 64
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="expected SHA-256"):
        decision_audit.verify_receipt(tmp_path, path, expected_sha256=fingerprint)
    with pytest.raises(ValueError, match="does not reproduce.*offline_no_trade_trace"):
        decision_audit.verify_receipt(tmp_path, path)


@pytest.mark.parametrize("legacy", [False, True])
def test_saved_decision_source_drift_fails_before_opening_capture(tmp_path, monkeypatch, legacy):
    session = date(2026, 12, 1)
    opening, _ = probe.opening_bounds(session, minutes=probe.MODEL_MINUTES)
    report, _ = opening_batch.audit(
        tmp_path, session, session, opening + opening_batch.VERIFY_OFFSET
    )
    path = tmp_path / "saved-status.json"
    if legacy:
        report.pop("reporter_sources")
        report["sessions"][str(session)]["offline_no_trade_trace"][0]["decision"][
            "code_version"
        ] = "0" * 64
        error = "decision fingerprint differs"
    else:
        report["reporter_sources"]["buddycore.clock"] = "0" * 64
        error = r"reporter source mismatch: buddycore\.clock"
    path.write_text(json.dumps(report))

    def unexpected(*args, **kwargs):
        pytest.fail("reporter mismatch must fail before entering the capture archive")

    monkeypatch.setattr(decision_audit, "session_status", unexpected)
    with pytest.raises(ValueError, match=error):
        decision_audit.verify_receipt(tmp_path, path)


def test_saved_decision_runtime_drift_fails_before_opening_capture(tmp_path, monkeypatch):
    session = date(2026, 12, 1)
    opening, _ = probe.opening_bounds(session, minutes=probe.MODEL_MINUTES)
    report, _ = opening_batch.audit(
        tmp_path, session, session, opening + opening_batch.VERIFY_OFFSET
    )
    path = tmp_path / "saved-status.json"
    report["reporter_runtime"]["pandas"] = "0.0.0"
    del report["reporter_runtime"]["exchange-calendars"]
    path.write_text(json.dumps(report))

    def unexpected(*args, **kwargs):
        pytest.fail("runtime mismatch must fail before entering the capture archive")

    monkeypatch.setattr(decision_audit, "session_status", unexpected)
    with pytest.raises(ValueError, match="runtime mismatch: exchange-calendars, pandas"):
        decision_audit.verify_receipt(tmp_path, path)
