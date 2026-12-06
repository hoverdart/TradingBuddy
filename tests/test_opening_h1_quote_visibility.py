import importlib
import json
import os
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pytest


@pytest.fixture
def visibility(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_opening_h1_quote_visibility")


def envelope(received, row, *, subscription=None):
    source = {"subscription_at_utc": subscription.isoformat()} if subscription is not None else {}
    return (
        json.dumps({"received_at": received.isoformat(), "raw": json.dumps([row]), **source}) + "\n"
    ).encode()


@pytest.mark.parametrize(
    ("sync_late", "source", "expected"),
    [
        (False, "same", "quote_readback_on_time"),
        (True, "same", "quote_sync_late"),
        (False, "reconnected", "subscription_changed_before_quote"),
        (False, "unbound", "quote_frame_subscription_unverified"),
        (False, "legacy_checkpoint", "quote_frame_subscription_unverified"),
    ],
)
def test_independent_reader_reconciles_synced_quote_against_capture(
    tmp_path, monkeypatch, visibility, sync_late, source, expected
):
    probe = importlib.import_module("probe_alpaca_stream")
    publication = importlib.import_module("opening_receipt_publication")
    session = date(2026, 12, 11)
    opening, finished = probe.opening_bounds(session, minutes=probe.RESEARCH_MINUTES)
    _, deadline = probe.opening_bounds(session, minutes=probe.H1_ENTRY_MINUTES)
    cutoff = opening + 31 * probe.MINUTE
    tick = timedelta(microseconds=1)
    now = cutoff
    monkeypatch.setattr(publication, "now_utc", lambda: now)
    root = tmp_path.resolve()
    archive = probe.opening_archive(root, session, probe.RESEARCH_MINUTES) / "iex-test"
    archive.mkdir(parents=True)
    probe.write_json(
        archive / probe.CAPTURE_START_FILE,
        {
            "started_at": (opening - probe.MINUTE).isoformat(),
            "feed": probe.FEED,
            "session_date_et": session.isoformat(),
        },
    )
    original = archive / probe.H1_ENTRY_CUTOFF_FILE
    publication.publish_timed_report(
        original,
        {
            "session_date_et": session.isoformat(),
            "cutoff_at_utc": cutoff.isoformat(),
            "market_context": {
                "quote_prefix_bytes": 0,
                "subscription_frames": [{"received_at": opening.isoformat()}],
                "status_interruptions_at": [],
                **({"quote_subscription_in_frames": True} if source != "legacy_checkpoint" else {}),
            },
        },
    )
    bars = archive / "frames.jsonl"
    raw_frames = b""
    commits = []
    for offset in range(probe.H1_ENTRY_MINUTES):
        minute = opening + offset * probe.MINUTE
        received = minute + probe.MINUTE
        raw_frames += envelope(
            received,
            {
                "T": "b",
                "S": "XLF",
                "t": minute.isoformat(),
                "o": 100,
                "h": 101,
                "l": 99,
                "c": 100,
                "v": 100,
            },
        )
        commits.append(
            {"frames_prefix_bytes": len(raw_frames), "committed_at_utc": received.isoformat()}
        )
    bars.write_bytes(raw_frames)
    quote = {
        "T": "q",
        "S": "XLF",
        "t": (cutoff + 2 * tick).isoformat(),
        "bp": 100,
        "ap": 101,
        "bs": 1,
        "as": 1,
        "bx": "V",
        "ax": "V",
    }
    tape = archive / probe.QUOTE_FRAMES_FILE
    subscription = {"same": opening, "reconnected": cutoff + tick}.get(source)
    raw_quote = envelope(cutoff + 3 * tick, quote, subscription=subscription)
    tape.write_bytes(raw_quote[:-1])
    syncs = 0

    def sync(descriptor):
        nonlocal now, syncs
        os.fsync(descriptor)
        syncs += 1
        now = deadline + tick if sync_late and syncs == 2 else now + tick

    def pause(_):
        nonlocal now
        now = cutoff + 4 * tick if now < cutoff + 4 * tick else deadline
        tape.write_bytes(raw_quote)

    result = visibility.observe(root, session, clock=lambda: now, pause=pause, sync=sync)
    assert result["status"] == expected
    if source != "same":
        assert syncs == (0 if source == "legacy_checkpoint" else 1)
        assert "quote_sync_return_at_utc" not in result
        monkeypatch.setattr(visibility, "now_utc", lambda: now)
        monkeypatch.setattr(visibility, "observe", lambda *_: result)
        visibility.run_observer(root, session)
        assert visibility.reconcile(root, session, now) == {
            "status": "unconfirmed",
            "observer_status": expected,
        }
        return
    assert syncs == 2
    assert result["bar_readback_at_utc"] == (cutoff + tick).isoformat()
    assert result["quote_readback_at_utc"] == (cutoff + 4 * tick).isoformat()
    assert result["quote"]["quote_frame_sha256s"] == [sha256(raw_quote).hexdigest()]

    monkeypatch.setattr(visibility, "now_utc", lambda: now)
    monkeypatch.setattr(visibility, "observe", lambda *_: result)
    stored = visibility.run_observer(root, session)
    assert visibility.run_observer(root, session) == stored
    assert visibility.reconcile(root, session, now)["status"] == "capture_not_complete"
    probe.write_json(
        archive / "manifest.json",
        {
            "provider": probe.URL,
            "feed": probe.FEED,
            "session_date_et": session.isoformat(),
            "first_minute_utc": opening.isoformat(),
            "finished_at": finished.isoformat(),
            "h1_entry_cutoff_sha256": sha256(original.read_bytes()).hexdigest(),
            "h1_entry_publication_sha256": sha256(
                publication.marker_for(original).read_bytes()
            ).hexdigest(),
            "frames_sha256": sha256(raw_frames).hexdigest(),
            "quote_frames_sha256": sha256(raw_quote).hexdigest(),
            "frame_commits": commits,
            "subscriptions_at": [opening.isoformat()],
        },
    )
    now = finished + tick
    assert visibility.reconcile(root, session, now)["status"] == (
        "verified_published_late" if sync_late else "verified_on_time"
    )
    tape.write_bytes(raw_quote.replace(b"100", b"099", 1))
    with pytest.raises(ValueError, match="completed capture archive"):
        visibility.reconcile(root, session, now)
