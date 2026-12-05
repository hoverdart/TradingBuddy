import json
import sys
from datetime import UTC, date, datetime, timedelta
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_arca_after_close_trades as late_close  # noqa: E402
import audit_spy_official_close_coverage as official  # noqa: E402


def test_audit_keeps_late_arca_corrections_within_the_terminal_receipt_clock(tmp_path):
    session = date(2026, 12, 4)
    start, end = late_close.window(session)
    complete = end + late_close.DELAYED_SIP_LAG
    terminal = datetime(2026, 12, 5, 2, tzinfo=UTC)

    def trade(stamp, identity, condition, venue="P"):
        return {"t": stamp, "i": identity, "c": [condition], "x": venue, "z": "B", "p": 100.12}

    class History:
        def pages(self, kind, request):
            assert kind == "trades"
            assert request["symbols"] == "SPY"
            assert request["feed"] == "sip"
            assert request["start"] == "2026-12-04T21:00:00+00:00"
            assert request["end"] == "2026-12-05T00:59:59.999999999+00:00"
            first = {
                "trades": {"SPY": [trade(start.isoformat(), 1, "6")]},
                "next_page_token": "next",
            }
            second = {
                "trades": {
                    "SPY": [
                        trade("2026-12-04T21:00:00.100Z", 2, "M"),
                        trade("2026-12-04T22:30:00Z", 3, "9", venue="N"),
                        trade("2026-12-04T23:30:00.000000001Z", 4, "9"),
                    ]
                },
                "next_page_token": None,
            }
            yield Page(
                json.dumps(first).encode(),
                first,
                request,
                (terminal - timedelta(seconds=1)).isoformat(),
            )
            yield Page(
                json.dumps(second).encode(),
                second,
                {**request, "page_token": "next"},
                terminal.isoformat(),
            )

    assert late_close.audit(tmp_path, session, complete, History())["status"] == (
        "awaiting_late_session_history"
    )
    assert late_close.audit(tmp_path, session, terminal)["status"] == "archive_unavailable"
    assert late_close.audit(tmp_path, session, terminal, History())["status"] == "verified"
    before_receipt = late_close.audit(tmp_path, session, terminal - timedelta(microseconds=1))
    assert before_receipt["status"] == "archive_not_yet_received"
    assert "arca_close_records" not in before_receipt
    visible = late_close.audit(tmp_path, session, terminal)
    assert visible["terminal_page_received_at_utc"] == terminal.isoformat()
    assert visible["original_market_receipt_times"] == "unobserved"
    assert visible["sip_trade_records"] == 4
    records = visible["arca_close_records"]
    assert [record["trade_id"] for record in records["closing_trade"]] == [1]
    assert [record["trade_id"] for record in records["official_close"]] == [2]
    assert records["consolidated_close_correction"] == [
        {
            "event_at_utc": "2026-12-04T23:30:00.000000001+00:00",
            "trade_id": 4,
            "price_usd": "100.12",
            "conditions": ["9"],
        }
    ]


def test_audit_excludes_the_8_pm_boundary():
    start, end = late_close.window(date(2026, 12, 4))
    trade = {"i": 1, "c": ["9"], "x": "P", "z": "B", "p": 100}
    rows = [(end - pd.Timedelta(nanoseconds=1), trade)]
    assert (
        len(late_close.sale_condition_records(rows, start, end)["consolidated_close_correction"])
        == 1
    )
    with pytest.raises(ValueError, match="trade time or listing tape"):
        late_close.sale_condition_records([(end, trade)], start, end)


def test_official_close_coverage_keeps_late_and_conflicting_messages_separate():
    close = pd.Timestamp("2019-11-29T18:00:00Z")
    closing_trade = {"x": "P", "c": "6", "t": close.isoformat(), "p": 100.12}
    late = {**closing_trade, "c": "M", "t": (close + official.MINUTE).isoformat()}
    daily_bar = Fraction("100.12")

    report = official.official_close_evidence([closing_trade, late], close, daily_bar)
    assert report["official_close_first_minute_events_utc"] == []
    assert report["raw_bar_matches_first_minute_official_close"] is None
    assert report["raw_bar_matches_later_official_close"] is True

    first = {**closing_trade, "c": "M"}
    assert official.official_close_evidence([first], close, daily_bar)[
        "raw_bar_matches_first_minute_official_close"
    ]
    conflicting = {**first, "t": (close + pd.Timedelta(seconds=1)).isoformat(), "p": 100.13}
    report = official.official_close_evidence([first, conflicting], close, daily_bar)
    assert len(report["official_close_first_minute_events_utc"]) == 2
    assert report["raw_bar_matches_first_minute_official_close"] is None
