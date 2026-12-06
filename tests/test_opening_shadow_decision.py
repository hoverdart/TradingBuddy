import importlib
from datetime import date, timedelta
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
