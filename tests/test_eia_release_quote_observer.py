import importlib
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_eia_release_quotes")


def test_quote_plan_covers_both_publisher_polls_and_preceding_sessions(observer):
    slots = observer.plan()
    assert len(slots) == 12
    assert {slot["reference_release_date_et"] for slot in slots.values()} == {
        str(day) for day in observer.eia.pilot_releases()
    }
    comparison = next(slot for day, slot in slots.items() if str(day) == "2026-12-08")
    assert comparison["role"] == "comparison"
    assert comparison["reference_release_date_et"] == "2026-12-09"
    assert comparison["launch_utc"] == "2026-12-08T15:28:00+00:00"
    assert comparison["end_utc"] == "2026-12-08T15:38:00+00:00"


def test_quotes_require_strict_event_and_inclusive_receipt_cutoffs(observer):
    mark = pd.Timestamp("2026-12-09T15:31:00Z")
    past = mark - pd.Timedelta(seconds=10)
    at = mark - pd.Timedelta(nanoseconds=1)
    after = mark + pd.Timedelta(microseconds=1)
    book = ("V", Decimal("50.00"), 100, "V", Decimal("50.01"), 100)
    changed = ("V", Decimal("50.00"), 100, "V", Decimal("50.02"), 100)
    records = {
        "XLE": [(past, mark, book, True), (at, after, changed, True), (mark, mark, changed, True)],
        "SPY": [(past, mark, book, True), (past, mark, changed, True)],
    }
    report = observer.checkpoint(records, mark)
    assert report["XLE"]["status"] == "two_sided_quote"
    assert report["XLE"]["first_receipt_at_utc"] == mark.isoformat()
    assert report["XLE"]["quote_event_at_utc"] == past.isoformat()
    assert report["XLE"]["receipt_visible_updates_in_preceding_minute"] == 1
    assert report["SPY"]["status"] == "conflicting_quotes"


def test_unfinished_quote_archive_has_no_eia_alignment(observer, tmp_path):
    slot = next(slot for slot in observer.plan().values() if slot["role"] == "release")
    attempt = tmp_path.resolve() / "capture"
    attempt.mkdir()
    (attempt / "frames.jsonl").write_text("")
    report = observer.verified_report(tmp_path.resolve(), attempt, slot)
    assert report["status"] == "capture_incomplete"
    assert "checkpoints" not in report
    assert "eia_alignment" not in report
