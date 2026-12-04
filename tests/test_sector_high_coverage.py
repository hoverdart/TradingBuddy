import json
import sys
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.snapshots import sha256, write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sector_high_coverage as high  # noqa: E402


def test_formation_uses_twelve_completed_calendar_months():
    windows = high.formation_windows()
    assert list(windows) == [
        "2019-07-01",
        "2019-08-01",
        "2019-09-03",
        "2019-10-01",
        "2019-11-01",
        "2019-12-02",
    ]
    assert [len(window) for window in windows.values()] == [250, 251, 250, 251, 251, 250]
    assert high.day_label(windows["2019-07-01"][0]).isoformat() == "2018-07-02T04:00:00+00:00"
    assert high.day_label(windows["2019-12-02"][-1]).isoformat() == "2019-11-29T05:00:00+00:00"
    for execution, window in windows.items():
        month = pd.Period(execution, freq="M")
        assert window.to_period("M").unique().equals(pd.period_range(month - 12, month - 1))


def test_daily_evidence_requires_one_usable_bar_with_exact_date_label():
    expected = {
        high.day_label(day): str(day.date()) for day in pd.bdate_range("2019-11-25", periods=4)
    }
    valid, duplicate, invalid, missing = expected
    row = {"c": 51.25, "v": 100}
    rows = [
        (valid, row),
        (duplicate, row),
        (duplicate, row),
        (invalid, {"c": 52, "v": 0}),
    ]
    statuses, closes = high.daily_evidence(rows, expected)
    assert statuses == {
        expected[valid]: "present",
        expected[duplicate]: "duplicate",
        expected[invalid]: "unusable",
        expected[missing]: "missing",
    }
    assert closes == {expected[valid]: Fraction("51.25")}
    with pytest.raises(ValueError, match="scheduled New York date label"):
        high.daily_evidence([(valid + pd.Timedelta(minutes=1), row)], expected)


def test_close_scale_requires_matching_inputs_and_checks_the_tolerance():
    raw = {"first": Fraction(100), "last": Fraction(104)}
    assert high.adjustment_type(raw, raw) == "identical"
    assert high.adjustment_type(raw, {"first": Fraction(50)}) == "unavailable"
    split = {"first": Fraction(50), "last": Fraction("52.04")}
    assert high.adjustment_type(raw, split) == "uniform_nonunit_within_tolerance"
    split["last"] = Fraction("52.06")
    assert high.adjustment_type(raw, split) == "nonuniform"


def test_audit_replays_sources_and_propagates_incomplete_inputs(tmp_path, monkeypatch):
    class Client:
        def pages(self, kind, request):
            if kind == "corporate_actions":
                batches = {"forward_splits": [{"symbol": "XLB", "ex_date": "2019-02-01"}]}
            else:
                batches = {"XLB": [{"t": "2018-07-02T04:00:00Z", "c": 50, "v": 100}]}
            payload = {kind: batches, "next_page_token": None}
            yield Page(json.dumps(payload).encode(), payload, request, "2026-12-04T05:00:00Z")

    quarantine = tmp_path / "quarantine"
    monthly = quarantine / "monthly"
    monthly.mkdir(parents=True)
    marker = monthly / "coverage.json"
    decisions = {
        day: {"minute": {"XLC": "missing"}, "quote_cutoffs": {"1": {"all_present": True}}}
        for day in high.formation_windows()
    }
    write_json(marker, {"decisions": decisions})
    monkeypatch.setattr(high, "COVERAGE_HASH", sha256(marker))

    report = high.audit(quarantine / "daily", monthly, Client())
    assert report["daily_status_counts"]["raw"] == {"present": 1, "missing": 3926}
    assert report["close_scaling"]["XLB"] == "unavailable"
    assert report["vendor_actions"]["unit_actions"] == [
        {"kind": "forward_splits", "symbol": "XLB", "ex_date": "2019-02-01"}
    ]
    first = report["decisions"]["2019-07-01"]
    assert len(first["coverage_failures"]["raw"]["XLB"]) == 249
    assert first["execution_quote_complete"] == {"1": True}
    assert first["execution_minute_complete"] is False
    assert high.audit(quarantine / "daily", monthly) == report

    marker.write_bytes(marker.read_bytes() + b" ")
    with pytest.raises(ValueError, match="Changed 2019 monthly execution coverage"):
        high.audit(quarantine / "daily", monthly)
