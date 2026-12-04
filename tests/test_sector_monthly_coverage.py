import json
import sys
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.snapshots import sha256, write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sector_monthly_coverage as monthly  # noqa: E402
import check_sector_data_pilot as january  # noqa: E402


def test_fixed_calendar_has_twelve_months_and_eighteen_completed_marks():
    windows = monthly.monthly_clocks()
    assert len(windows) == 12
    assert list(windows)[0] == "2019-01-02"
    assert list(windows)[-1] == "2019-12-02"
    assert windows["2019-07-01"][0].isoformat() == "2019-07-01T13:32:00+00:00"
    assert windows["2019-12-02"][0].isoformat() == "2019-12-02T14:32:00+00:00"
    assert str(windows["2019-12-02"][1][-1].date()) == "2019-11-29"
    assert len({day for _, window in windows.values() for day in window}) == 18
    for session, (_, window) in windows.items():
        assert len(window) == 7
        assert all(day < pd.Timestamp(session) for day in window)


def test_monthly_coverage_reuses_pilot_and_propagates_mark_gaps(tmp_path, monkeypatch):
    calls = []

    class Client:
        def pages(self, kind, request):
            start = request["start"]
            calls.append((kind, start))
            if kind == "bars":
                rows = {
                    symbol: [{"t": start, "o": 10, "c": 11, "v": 100}] for symbol in monthly.SYMBOLS
                }
                if start.startswith("2019-02-28"):
                    del rows["XLB"]
            elif kind == "quotes":
                event = (pd.Timestamp(start) + pd.Timedelta(seconds=1)).isoformat()
                rows = {
                    symbol: [{"t": event, "bp": 10, "ap": 11, "bs": 1, "as": 1}]
                    for symbol in monthly.SYMBOLS
                }
                if start.startswith("2019-07-01"):
                    del rows["XLC"]
            else:
                rows = {}
            payload = {kind: rows, "next_page_token": None}
            yield Page(json.dumps(payload).encode(), payload, request, "2026-12-04T05:00:00Z")

    pilot = tmp_path / "quarantine" / "pilot"
    yearly = tmp_path / "quarantine" / "yearly"
    client = Client()
    original = january.audit(pilot, client)
    marker = pilot / "coverage.json"
    write_json(marker, original)
    monkeypatch.setattr(monthly, "PILOT_COVERAGE_HASH", sha256(marker))
    calls.clear()

    report = monthly.audit(yearly, pilot, client)
    assert len(calls) == 33
    assert len(report["source_hashes"]) == 42
    assert sum(row["original_january_pilot"] for row in report["source_hashes"].values()) == 9
    monthly_rows = report["decisions"]
    gaps = [session for session, row in monthly_rows.items() if row["missing_formation"]]
    assert gaps == [
        "2019-03-01",
        "2019-04-01",
        "2019-05-01",
        "2019-06-03",
        "2019-07-01",
        "2019-08-01",
        "2019-09-03",
    ]
    assert monthly_rows["2019-07-01"]["missing_formation"] == {"XLB": ["2019-02-28"]}
    assert monthly_rows["2019-07-01"]["quote_cutoffs"]["3"]["present"] == 10
    assert monthly_rows["2019-07-01"]["quote_cutoffs"]["4"]["present"] == 0
    assert monthly.audit(yearly, pilot) == report

    original_quote = pilot / "opening-quotes.json"
    original_quote.write_bytes(original_quote.read_bytes() + b" ")
    with pytest.raises(ValueError, match="Changed January pilot evidence"):
        monthly.audit(yearly, pilot)
