import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_arca_halt_warmup import missing_bar_trade_coverage, warmup_coverage  # noqa: E402
from audit_halt_resumption import notices, sample_halts  # noqa: E402


def rss_item(symbol, reason, halted, resumed, quote, trade):
    return f"""<item>
        <ndaq:IssueSymbol>{symbol}</ndaq:IssueSymbol><ndaq:Mkt>Q</ndaq:Mkt>
        <ndaq:ReasonCode>{reason}</ndaq:ReasonCode><ndaq:HaltDate>12/01/2026</ndaq:HaltDate>
        <ndaq:HaltTime>{halted}</ndaq:HaltTime><ndaq:ResumptionDate>{resumed}</ndaq:ResumptionDate>
        <ndaq:ResumptionQuoteTime>{quote}</ndaq:ResumptionQuoteTime>
        <ndaq:ResumptionTradeTime>{trade}</ndaq:ResumptionTradeTime></item>"""


def rss(count, *items):
    return (
        '<rss xmlns:ndaq="http://www.nasdaqtrader.com/"><channel>'
        f"<ndaq:numItems>{count}</ndaq:numItems>{''.join(items)}</channel></rss>"
    ).encode()


def test_retains_schedule_precision_and_selects_only_news_resumption_gaps():
    raw = rss(
        3,
        rss_item("OVERNIGHT", "T3", "19:50:00 .000", "12/02/2026", "08:55:00", "09:00:00"),
        rss_item("LULD", "LUDP", "09:33:11    .033", "12/01/2026", "09:33:11", "09:44:50"),
        rss_item("UNRESOLVED", "T1", "10:00:00", "", "", ""),
    )
    rows = notices(raw, date(2026, 12, 1))
    assert [row.symbol for row in sample_halts(rows)] == ["OVERNIGHT"]
    assert rows[0].quote_at == pd.Timestamp("2026-12-02T13:55:00Z")
    assert rows[0].trade_at == pd.Timestamp("2026-12-02T14:00:00Z")
    assert rows[1].halt_at - rows[1].quote_at == pd.Timedelta(milliseconds=33)
    assert rows[2].trade_at is None


def test_rejects_truncated_rss_and_a_mismatched_halt_date():
    with pytest.raises(ValueError, match="count disagrees"):
        notices(rss(1), date(2026, 12, 1))
    with pytest.raises(ValueError, match="Unexpected Nasdaq halt symbol or date"):
        notices(
            rss(1, rss_item("OVERNIGHT", "T3", "19:50:00", "12/02/2026", "08:55:00", "09:00:00")),
            date(2026, 12, 2),
        )


def test_halt_warmup_uses_whole_minutes_and_does_not_cross_the_close():
    params = {
        "opening": pd.Timestamp("2026-12-03T14:30:00Z"),
        "closing": pd.Timestamp("2026-12-03T21:00:00Z"),
        "halt": pd.Timestamp("2026-12-03T20:27:49.716Z"),
        "scheduled_resume": pd.Timestamp("2026-12-03T20:32:49Z"),
    }
    starts = pd.date_range("2026-12-03T20:35:00Z", periods=25, freq="min")
    bar = {"o": 100, "h": 102, "l": 99, "c": 101, "v": 1}
    rows = [(params["halt"].floor("min"), bar), *((stamp, bar) for stamp in starts)]
    summary = warmup_coverage(rows, **params)
    assert summary["full_minutes_inside_scheduled_pause"] == 4
    assert summary["usable_minutes_inside_scheduled_pause"] == 0
    assert summary["seven_candle_end_utc"] == "2026-12-03T21:10:00+00:00"
    assert summary["warmup_minutes_inside_session"] == summary["usable_warmup_minutes"] == 25
    assert summary["initial_complete_candles"] == 5
    assert not summary["seven_candles_covered"]

    sparse = warmup_coverage([*rows[:6], *rows[7:]], **params)
    assert sparse["missing_or_zero_volume_warmup_minutes_utc"] == ["2026-12-03T20:40:00+00:00"]
    assert sparse["initial_complete_candles"] == 1
    with pytest.raises(ValueError, match="unique, ordered bars"):
        warmup_coverage([*rows, rows[-1]], **params)


def test_warmup_trade_evidence_distinguishes_empty_minutes_and_trade_conditions():
    starts = pd.date_range("2026-12-03T20:35:00Z", periods=4, freq="min")
    rows = [
        (starts[1], {"i": 1, "x": "P", "z": "B", "p": 100, "s": 4, "c": [" ", "I"]}),
        (starts[2], {"i": 2, "x": "P", "z": "B", "p": 100, "s": 4, "c": [" ", "F", "I"]}),
        (starts[2], {"i": 3, "x": "P", "z": "B", "p": 100, "s": 0, "c": [" ", "Q"]}),
        (starts[3], {"i": 4, "x": "P", "z": "B", "p": 100, "s": 100, "c": [" "]}),
    ]
    evidence = missing_bar_trade_coverage(
        rows,
        [stamp.isoformat() for stamp in starts],
        start=starts[0],
        end=starts[-1] + pd.Timedelta(minutes=1),
    )
    assert evidence["missing_bar_minutes_by_trade_evidence"] == {
        "no_trade_reports": 1,
        "odd_lot_only": 1,
        "other_conditions_present": 2,
    }
    assert evidence["missing_bar_minutes_with_price_and_volume_updates"] == 1
    official_open_minute = evidence["missing_bar_minutes"][starts[2].isoformat()]
    assert official_open_minute["trade_reports"] == 2
    assert official_open_minute["price_and_volume_updating_reports"] == 0
