"""Compare opening VWAP definitions after historical SIP records were retrieved."""

import argparse
import json
from decimal import Decimal

from audit_opening_vwap_definition import ARCHIVE, END, MINUTE, START, SYMBOLS, source_requests
from check_sector_data_pilot import archived_pages
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.alpaca_trade_window import (
    TradeReceipt,
    project_trade_window,
    utc_timestamp,
)
from tradingbuddy.research.opening_vwap_references import (
    OpeningAuctionReceipt,
    opening_vwap_references,
)
from tradingbuddy.research.registration import publish


def receipt_pages(path, kind, parameters):
    received = [page["retrieved_at_utc"] for page in json.loads(safe_read(path))["pages"]]
    payloads = archived_pages(path, kind, parameters, None, parse_float=Decimal)
    return [
        (utc_timestamp(stamp), payload[kind] or {})
        for stamp, payload in zip(received, payloads, strict=True)
    ]


def audit(root):
    checks, digests = {}, {}
    for day, timing in schedule(START, END).iterrows():
        session = str(day.date())
        sources = {}
        for kind, params in source_requests(day, timing.open):
            if kind in ("trades", "auctions"):
                path = root / f"{session}-{kind}.json"
                sources[kind] = receipt_pages(path, kind, params)
                digests[path.name] = sha256(path)
        cutoff = max(stamp for pages in sources.values() for stamp, _ in pages)
        checks[session] = {"as_of_utc": cutoff.isoformat(), "symbols": {}}
        for symbol in SYMBOLS:
            trades = [
                TradeReceipt("sip", stamp, {**row, "T": "t", "S": symbol})
                for stamp, page in sources["trades"]
                for row in page.get(symbol, ())
            ]
            auctions = [
                OpeningAuctionReceipt(
                    "sip",
                    symbol,
                    row["x"],
                    utc_timestamp(row["t"]),
                    stamp,
                    Decimal(str(row["p"])),
                    row["s"],
                )
                for stamp, page in sources["auctions"]
                for daily in page.get(symbol, ())
                if daily["d"] == session
                for row in daily["o"]
                if (row["x"], row["c"]) == ("P", "O")
            ]
            if len(auctions) != 1:
                raise ValueError(
                    "Expected a single opening-auction record per sampled symbol and date"
                )
            window = project_trade_window(
                trades,
                feed="sip",
                symbol=symbol,
                start=timing.open,
                end=timing.open + 2 * MINUTE,
                as_of=cutoff,
            )
            pair = opening_vwap_references(window, auctions[0])
            if pair.status != "paired":
                raise ValueError(f"Opening-auction comparison unresolved for {symbol} on {session}")
            checks[session]["symbols"][symbol] = {
                "including_auction_shares": pair.including_auction.eligible_shares,
                "excluding_auction_shares": pair.excluding_auction.eligible_shares,
                "excluding_minus_including_price_dollars": pair.excluding_auction.price
                - pair.including_auction.price,
            }
    return {
        "scope": "historical_price_definition_at_retrieval",
        "source_hashes": digests,
        "checks": checks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        root = _check(ARCHIVE, collection=True)
        receipt = root / "auction-references.json"
        if _check(receipt, collection=True) != receipt:
            raise ValueError("Symlink in opening-auction reference receipt")
        report = audit(root)
        publish(receipt, report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, default=str, indent=2))


if __name__ == "__main__":
    main()
