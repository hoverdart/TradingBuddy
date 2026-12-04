from dataclasses import replace
from decimal import Decimal

import pandas as pd
import pytest

from tradingbuddy.research.alpaca_trade_window import TradeReceipt, TradeVwap, project_trade_window
from tradingbuddy.research.opening_vwap_references import (
    OpeningAuctionReceipt,
    opening_vwap_references,
)

START = pd.Timestamp("2026-12-04T14:30:00Z")
END = START + pd.Timedelta(minutes=2)
NS = pd.Timedelta(nanoseconds=1)


def receipt(kind, stamp, available, **fields):
    return TradeReceipt(
        "sip",
        available,
        {"T": kind, "S": "SPY", "x": "P", "t": stamp.isoformat(), "z": "B", **fields},
    )


def project(events, cutoff):
    return project_trade_window(
        events, feed="sip", symbol="SPY", start=START, end=END, as_of=cutoff
    )


def auction(price=100, shares=100, available=END):
    return OpeningAuctionReceipt("sip", "SPY", "P", START, available, Decimal(price), shares)


def test_excluding_the_auction_follows_its_original_identity_after_correction_and_cancel():
    opening = receipt("t", START, START, i=1, p=100, s=100, c=[" ", "O"])
    regular = receipt("t", START + NS, START + NS, i=2, p=102, s=100, c=[" "])
    corrected = receipt(
        "c",
        END + NS,
        END + 2 * NS,
        oi=1,
        op=100,
        os=100,
        oc=[" ", "O"],
        ci=3,
        cp=98,
        cs=100,
        cc=[" ", "O"],
    )
    canceled = receipt("x", END + 4 * NS, END + 5 * NS, i=3, p=98, s=100, a="C")
    evidence = auction(available=END + 3 * NS)
    events = [opening, regular, corrected, canceled]

    unseen = opening_vwap_references(project(events, END), evidence)
    assert unseen.status == "auction_receipt_unavailable"
    assert unseen.including_auction == TradeVwap(Decimal(101), 200)
    assert unseen.excluding_auction is None

    at_receipt = project(events, evidence.available_at)
    paired = opening_vwap_references(at_receipt, evidence)
    assert paired.status == "paired"
    assert paired.opening_trade_id == 1
    assert paired.including_auction == TradeVwap(Decimal(100), 200)
    assert paired.excluding_auction == TradeVwap(Decimal(102), 100)
    assert opening_vwap_references(at_receipt, replace(evidence, price=Decimal(98))) == paired

    after_cancel = opening_vwap_references(project(events, canceled.available_at), evidence)
    assert after_cancel.status == "paired"
    assert (
        after_cancel.including_auction
        == after_cancel.excluding_auction
        == TradeVwap(Decimal(102), 100)
    )


def test_auction_removal_requires_one_lineage_and_remaining_eligible_volume():
    opening = receipt("t", START, START, i=1, p=100, s=100, c=[" ", "O"])
    official = receipt("t", START, START, i=2, p=100, s=100, c=[" ", "Q"])
    all_auction = project([opening, official], END)
    pair = opening_vwap_references(all_auction, auction())
    assert pair.status == "paired_vwap_unavailable"
    assert pair.excluding_auction == TradeVwap(None, 0)
    assert (
        opening_vwap_references(project([official], END), auction()).status
        == "auction_trade_unmatched"
    )
    conflicting = receipt("t", START, START, i=3, p=100, s=100, c=[" ", "O"])
    assert (
        opening_vwap_references(project([opening, conflicting], END), auction()).status
        == "auction_trade_ambiguous"
    )
    with pytest.raises(ValueError, match="disagrees with the window"):
        opening_vwap_references(all_auction, replace(auction(), feed="iex"))
