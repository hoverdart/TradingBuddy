from dataclasses import replace
from decimal import Decimal

import pandas as pd
import pytest

from tradingbuddy.research.alpaca_trade_window import TradeReceipt, project_trade_window

START = pd.Timestamp("2026-12-04T14:30:00Z")
END = START + pd.Timedelta(minutes=2)
NS = pd.Timedelta(nanoseconds=1)


def receipt(kind, stamp, available, **fields):
    return TradeReceipt(
        "sip",
        available,
        {"T": kind, "S": "SPY", "x": "P", "t": stamp.isoformat(), "z": "B", **fields},
    )


def project(events, *, as_of):
    return project_trade_window(events, feed="sip", symbol="SPY", start=START, end=END, as_of=as_of)


def test_correction_revises_the_original_minute_only_when_its_receipt_is_visible():
    opening_time = START + NS
    opening = receipt("t", opening_time, START + 10 * NS, i=11, p=100, s=100, c=[" ", "O"])
    later = receipt("t", END - 3 * NS, END - NS, i=12, p=102, s=100, c=[" "])
    next_minute = receipt("t", END, END, i=13, p=104, s=1000, c=[" "])
    correction = receipt(
        "c",
        END + 2 * NS,
        END + 7 * NS,
        oi=11,
        op=100,
        os=100,
        oc=[" ", "O"],
        ci=14,
        cp=98,
        cs=100,
        cc=[" ", "O"],
    )
    cancellation = receipt("x", END + 9 * NS, END + 19 * NS, i=12, p=102, s=100, a="C")
    events = (opening, later, next_minute, correction, correction, cancellation)

    before = project(events, as_of=correction.available_at - NS)
    assert before == project(events[:3], as_of=before.as_of)
    assert before.vwap == Decimal(101)
    assert [trade.trade_id for trade in before.trades] == [11, 12]
    assert before.trades[0].available_at == opening.available_at

    corrected = project(events, as_of=correction.available_at)
    assert corrected.vwap == Decimal(100)
    assert corrected.trades[0].trade_id == 14
    assert corrected.trades[0].event_at == opening_time
    assert corrected.trades[0].version_at == END + 2 * NS
    assert corrected.trades[0].available_at == correction.available_at
    assert [version.available_at for version in corrected.opening_trade_versions] == [
        opening.available_at,
        correction.available_at,
    ]
    assert project(events, as_of=cancellation.available_at - NS).vwap == Decimal(100)

    final = project(
        (*events, cancellation, replace(opening, available_at=END + 21 * NS)), as_of=END + 21 * NS
    )
    assert final.vwap == Decimal(98)
    assert [trade.trade_id for trade in final.trades] == [14]
    assert final.feed == "sip" and final.session_date.isoformat() == "2026-12-04"


def test_unmatched_revisions_and_mixed_feeds_fail_only_when_visible():
    opening = receipt("t", START, START, i=11, p=100, s=100, c=[" "])
    cancel = receipt("x", END + NS, END + 3 * NS, i=12, p=102, s=100, a="C")
    assert project([opening, cancel], as_of=END).vwap == Decimal(100)
    with pytest.raises(ValueError, match="no matching original receipt"):
        project([opening, cancel], as_of=cancel.available_at)
    with pytest.raises(ValueError, match="disagrees with feed"):
        project([replace(opening, feed="iex")], as_of=END)
    with pytest.raises(ValueError, match="completed window"):
        project([opening], as_of=END - NS)


def test_same_trade_id_correction_confirms_original_terms_before_changing_eligibility():
    opening = receipt("t", START, START, i=11, p=100, s=100, c=[" ", "O"])
    correction = receipt(
        "c", END, END, oi=11, op=100, os=100, oc=[" ", "O"], ci=11, cp=99, cs=2, cc=[" ", "I"]
    )
    window = project([opening, correction], as_of=END)
    assert window.vwap is None
    assert window.trades[0].event_at == START
    wrong_terms = replace(correction, message={**correction.message, "op": 101})
    with pytest.raises(ValueError, match="disagrees with original terms"):
        project([opening, wrong_terms], as_of=END)


def test_late_print_enters_a_completed_window_at_its_receipt_and_not_its_trade_time():
    late = receipt("t", END - NS, END + 8 * NS, i=21, p=100, s=100, c=[" "])
    prior = project([late], as_of=late.available_at - NS)
    assert prior.trades == ()
    assert prior.vwap is None
    newly_visible = project([late], as_of=late.available_at)
    assert newly_visible.trades[0].event_at == END - NS
    assert newly_visible.trades[0].available_at == late.available_at
    assert newly_visible.vwap == Decimal(100)
