import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest

from tradingbuddy.data.alpaca import Page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_volatility_inputs as spy  # noqa: E402


def test_formation_uses_previous_calendar_month_and_its_baseline():
    calendar = spy.schedule(spy.START, spy.LAST_FORMATION)
    clocks = spy.monthly_clocks()
    windows = spy.formation_windows(calendar, clocks)
    assert len(windows) == 12
    january = windows["2019-01-02"]
    assert january[:2] == ("2018-11-30", "2018-12-03")
    assert january[-1] == "2018-12-31"
    assert "2018-12-05" not in january
    assert len(january) == 20
    assert windows["2019-12-02"][-1] == "2019-11-29"
    assert all(dates[-1] < session for session, dates in windows.items())

    with pytest.raises(ValueError, match="Incomplete calendar around 2019-01-02"):
        spy.formation_windows(calendar.iloc[1:], clocks)


def test_distribution_reconciliation_flags_dates_amounts_and_payable_status():
    issuer = {
        "2018-12-21": ("2019-01-31", Decimal("1.1000000000000000001")),
        "2019-03-15": ("2019-04-30", Decimal("2")),
        "2019-06-21": ("2019-07-31", Decimal("3")),
    }
    vendor = [
        {"symbol": "SPY", "ex_date": "2018-12-21", "rate": Decimal("1.1")},
        {"symbol": "SPY", "ex_date": "2019-03-15", "rate": 2, "pay_date": "2019-05-01"},
        {"symbol": "SPY", "ex_date": "2019-09-20", "rate": 4},
    ]
    payload = {"corporate_actions": {"cash_dividends": vendor}}
    result = spy.distributions([payload], issuer)
    assert result["issuer_only"] == ["2019-06-21"]
    assert result["vendor_only"] == ["2019-09-20"]
    assert result["matched_ex_dates"] == {
        "2018-12-21": {
            "exact_amount_match": False,
            "issuer_payable_date": "2019-01-31",
            "vendor_payable_date_status": "missing",
        },
        "2019-03-15": {
            "exact_amount_match": True,
            "issuer_payable_date": "2019-04-30",
            "vendor_payable_date_status": "differs",
        },
    }
    with pytest.raises(ValueError, match="Invalid or ambiguous SPY cash distribution"):
        spy.distributions([payload, payload], issuer)


def test_audit_replays_quarantined_inputs_and_keeps_gaps(tmp_path, monkeypatch):
    sessions = spy.schedule(spy.START, spy.LAST_FORMATION).index
    issuer_calls = []

    def issuer(symbol, path, fetch, *, start, end):
        issuer_calls.append((symbol, fetch, start, end))
        if fetch:
            path.write_text("archived issuer response", encoding="utf-8")
        return {"2018-12-21": ("2019-01-31", Decimal("1.1000000000000000001"))}

    class Client:
        def pages(self, kind, request):
            assert request["symbols"] == "SPY"
            stamp = request["start"]
            if kind == "corporate_actions":
                body = (
                    b'{"corporate_actions":{"cash_dividends":[{"symbol":"SPY",'
                    b'"ex_date":"2018-12-21","rate":1.1000000000000000001}]}}'
                )
            elif request.get("timeframe") == "1Day":
                rows = [
                    {"t": spy.day_label(day).isoformat(), "c": 10, "v": 1}
                    for day in sessions
                    if request["adjustment"] != "raw" or day != sessions[0]
                ]
                body = json.dumps({"bars": {"SPY": rows}}).encode()
            elif kind == "bars":
                body = json.dumps({"bars": {"SPY": [{"t": stamp, "o": 10, "v": 1}]}}).encode()
            else:
                event = request["end"] if stamp.startswith("2019-07-01") else stamp
                quote = {"t": event, "bp": 10, "ap": 11, "bs": 1, "as": 1}
                body = json.dumps({"quotes": {"SPY": [quote]}}).encode()
            yield Page(body, json.loads(body), request, "2026-12-04T05:00:00Z")

    monkeypatch.setattr(spy, "issuer_payments", issuer)
    root = tmp_path / "quarantine" / "spy"
    report = spy.audit(root, Client())
    assert spy.audit(root) == report
    assert issuer_calls == [
        ("SPY", True, "2018-11-30", "2019-12-31"),
        ("SPY", False, "2018-11-30", "2019-12-31"),
    ]
    assert report["close_scaling"] == "unavailable"
    assert report["daily_close_counts"]["raw"] == {"missing": 1, "present": 250}
    assert report["actions"]["matched_ex_dates"]["2018-12-21"]["exact_amount_match"]
    assert len(report["source_hashes"]) == 28
    january = report["decisions"]["2019-01-02"]
    assert january["required_close_failures"] == {"raw": {"2018-11-30": "missing"}, "split": {}}
    assert january["opening_mark_utc"] == "2019-01-02T14:32:00+00:00"
    assert january["exact_minute"] == "present"
    july = report["decisions"]["2019-07-01"]
    assert july["opening_mark_utc"] == "2019-07-01T13:32:00+00:00"
    assert july["first_quote_in_five_seconds"] == {"status": "missing", "events": 0}
