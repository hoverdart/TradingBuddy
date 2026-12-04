import sys
from datetime import date
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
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
