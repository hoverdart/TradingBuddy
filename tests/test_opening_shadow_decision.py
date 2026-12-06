import asyncio
import importlib
import json
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest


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
        messages.append((deadline + tick, [{"T": "q"}]))

        class Stream:
            frames = iter(messages)

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_):
                pass

            async def send(self, _):
                pass

            async def recv(self):
                Clock.current, payload = next(self.frames)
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
            raise OSError("test checkpoint publication failure")

        monkeypatch.setattr(probe, "publish_timed_report", fail)
    else:

        def publish_checkpoint(path, receipt):
            nonlocal publication_clock
            publication_clock = shadow.stamp(receipt["observed_at_utc"]) + tick
            publication.publish_timed_report(path, receipt)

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
        manifest = json.loads((archive / "manifest.json").read_bytes())
        assert manifest["h1_entry_cutoff_sha256"] is None
        assert manifest["h1_entry_publication_error"] == "test checkpoint publication failure"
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
    monkeypatch.setattr(shadow, "now_utc", lambda: publication_clock)
    decision = shadow.run_due(root, session, shadow.H1_ENTRY)
    assert decision["decision"]["no_trade_reason"] == "opening_bars_unavailable"
    assert decision["decision"]["proposed_side"] == "none"
    assert decision["evidence"]["receipt_sha256"] == report["receipt_sha256"]
    assert not (root / shadow.ARCHIVE).exists()
    publication_clock = Clock.current
    assert shadow.run_due(root, session, shadow.H1_ENTRY) == decision
    archived = shadow.verify_entry_after_capture(root, session, Clock.current)
    assert archived["archive_verification"] == "verified"

    manifest = archive / "manifest.json"
    corrupt = {**json.loads(manifest.read_bytes()), "h1_entry_publication_sha256": "0" * 64}
    manifest.write_text(json.dumps(corrupt))
    with pytest.raises(ValueError, match="differ from the completed capture manifest"):
        shadow.verify_entry_after_capture(root, session, Clock.current)
