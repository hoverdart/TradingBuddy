import importlib
import json
from datetime import date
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


def test_combined_frames_keep_late_originals_and_revisions_out_of_earlier_cutoffs(observer):
    start = pd.Timestamp("2026-12-09T15:29:00Z")
    close = start + pd.Timedelta(minutes=1)
    end = close + pd.Timedelta(minutes=1)
    bar = {"T": "b", "S": "XLE", "o": 50, "h": 51, "l": 49, "c": 50, "v": 50}
    original = {**bar, "t": start.isoformat()}
    quote = {
        "T": "q",
        "S": "XLE",
        "bx": "V",
        "ax": "V",
        "bp": 50,
        "ap": 50.01,
        "bs": 100,
        "as": 100,
        "t": (close - pd.Timedelta(milliseconds=5)).isoformat(),
    }
    initial_receipt = close + pd.Timedelta(microseconds=1)
    revision_receipt = close + pd.Timedelta(seconds=30)
    frames = [
        (close - pd.Timedelta(seconds=1), json.dumps([{**original, "S": "SPY"}])),
        (initial_receipt, json.dumps([original, quote])),
        (revision_receipt, json.dumps([{**original, "T": "u", "c": 51}])),
    ]
    evidence = observer.market_from_frames(frames, date(2026, 12, 9), start, end, include_bars=True)
    at_close = observer.market_checkpoint(evidence, start, end, close)
    assert at_close["completed_bars"]["XLE"]["minutes"][0]["status"] == "missing_initial"
    assert at_close["completed_bars"]["SPY"]["minutes"][0]["status"] == "received_before_minute_end"
    assert at_close["quotes"]["XLE"]["status"] == "no_visible_quote"
    at_initial = observer.market_checkpoint(evidence, start, end, initial_receipt)
    initial = at_initial["completed_bars"]["XLE"]["minutes"][0]
    assert initial["version"] == "initial"
    assert initial["bar"]["close"] == "50"
    assert at_initial["quotes"]["XLE"]["status"] == "two_sided_quote"
    assert (
        observer.bar_grid(evidence[1], start, end, revision_receipt - pd.Timedelta(microseconds=1))[
            "XLE"
        ]["minutes"][0]
        == initial
    )
    revised = observer.bar_grid(evidence[1], start, end, revision_receipt)["XLE"]["minutes"][0]
    assert revised["version"] == "revision"
    assert revised["bar"]["close"] == "51"


def test_missing_revision_ancestors_and_duplicate_initials_remain_unresolved(observer):
    start = pd.Timestamp("2026-12-09T15:29:00Z")
    close = start + pd.Timedelta(minutes=1)
    bar = {
        "T": "b",
        "S": "XLE",
        "t": start.isoformat(),
        "o": 50,
        "h": 51,
        "l": 49,
        "c": 50,
        "v": 50,
    }
    update = {**bar, "T": "u", "S": "SPY"}
    frames = [(close, json.dumps([bar, bar, update]))]
    _, versions = observer.market_from_frames(
        frames, date(2026, 12, 9), start, close, include_bars=True
    )
    report = observer.bar_grid(versions, start, close, close)
    assert report["XLE"]["minutes"][0]["status"] == "duplicate_initial"
    assert report["SPY"]["minutes"][0]["status"] == "unresolved_revision"
