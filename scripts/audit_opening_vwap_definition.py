"""Reconcile raw SIP opening-minute prices and volumes with archived Tape B trades."""

import argparse
import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import pandas as pd
from check_sector_data_pilot import NEW_YORK, archived_pages, market_rows, positive, timestamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-vwap-definition-v1")
SYMBOLS = ("SPY", "XLF")
START, END = "2026-12-01", "2026-12-03"
MINUTE = pd.Timedelta(minutes=1)
NS = pd.Timedelta(nanoseconds=1)
VWAP_PRECISION = Decimal("0.000001")
PRICE_AND_VOLUME = frozenset(" EFKLOTX56")
VOLUME_ONLY = frozenset("BCHINPRUVZ47")
NO_BAR_UPDATE = frozenset("MQ9")
TAPE_B = PRICE_AND_VOLUME | VOLUME_ONLY | NO_BAR_UPDATE


def source_requests(day, opened):
    common = {
        "symbols": ",".join(SYMBOLS),
        "feed": "sip",
        "limit": 10000,
        "sort": "asc",
        "asof": "-",
    }
    interval = {"start": opened.isoformat(), "end": (opened + 2 * MINUTE - NS).isoformat()}
    midnight = day.tz_localize(NEW_YORK)
    yield "bars", {**common, **interval, "timeframe": "1Min", "adjustment": "raw"}
    yield "trades", {**common, **interval}
    yield (
        "auctions",
        {
            **common,
            "start": midnight.tz_convert("UTC").isoformat(),
            "end": (midnight + pd.DateOffset(days=1) - NS).tz_convert("UTC").isoformat(),
        },
    )


def minute_totals(rows):
    volume, count, vwap_volume, value = 0, 0, 0, Decimal(0)
    for trade in rows:
        codes = trade["c"]
        if (
            trade["z"] != "B"
            or not isinstance(codes, list)
            or not codes
            or not set(codes) <= TAPE_B
            or not positive(trade["p"])
            or type(trade["s"]) is not int
            or trade["s"] < 0
        ):
            raise ValueError("Unsupported Tape B trade fields or conditions")
        if NO_BAR_UPDATE.intersection(codes):
            continue
        size = trade["s"]
        volume += size
        count += 1
        if not VOLUME_ONLY.intersection(codes):
            vwap_volume += size
            value += size * trade["p"]
    return volume, count, vwap_volume, value


def arca_open_trade(rows, auction_rows, code):
    trades = [row for row in rows if row["x"] == "P" and code in row["c"]]
    auctions = [row for row in auction_rows if row["x"] == "P" and row["c"] == code]
    if len(trades) != 1 or len(auctions) != 1:
        raise ValueError(f"Expected one Arca opening {code} record in each endpoint")
    trade, auction = trades[0], auctions[0]
    matches = timestamp(trade) == timestamp(auction) and all(
        trade[k] == auction[k] for k in ("p", "s")
    )
    return trade, matches


def auction_openings(pages):
    grouped = defaultdict(list)
    for page in pages:
        batch = page["auctions"]
        if batch is None:
            continue
        if not isinstance(batch, dict) or set(batch) - set(SYMBOLS):
            raise ValueError("Unexpected auction batch or symbol")
        for symbol, rows in batch.items():
            grouped[symbol].extend(rows)
    return grouped


def compare_opening(bars, trades, auctions, opened):
    if [stamp for stamp, _ in bars] != [opened, opened + MINUTE]:
        raise ValueError("Expected both original SIP minute bars in order")
    if len(auctions) != 1 or auctions[0]["d"] != str(opened.tz_convert(NEW_YORK).date()):
        raise ValueError("Expected an auction report for the New York session date")
    identities = set()
    by_minute = defaultdict(list)
    for event, trade in trades:
        identity = (trade["x"], trade["i"])
        if identity in identities or not opened <= event < opened + 2 * MINUTE:
            raise ValueError("Unexpected trade time or duplicate trade identifier")
        identities.add(identity)
        by_minute[event.floor("min")].append(trade)
    opening_rows = by_minute[opened]
    arca, auction_match = arca_open_trade(opening_rows, auctions[0]["o"], "O")
    _, official_match = arca_open_trade(opening_rows, auctions[0]["o"], "Q")
    _, _, opening_trade_volume, _ = minute_totals([arca])

    minutes = []
    aggregate_value = aggregate_volume = reported_value = reported_volume = 0
    for mark, bar in bars:
        rows = by_minute[mark]
        volume, count, vwap_volume, value = minute_totals(rows)
        if not vwap_volume or not positive(bar["vw"]) or not positive(bar["v"]):
            raise ValueError("Expected positive volume and VWAP in each sampled minute")
        minutes.append(
            {
                "timestamp_utc": mark.isoformat(),
                "raw_reports": len(rows),
                "volume_matches": volume == bar["v"],
                "count_matches": count == bar["n"],
                "vwap_matches_at_six_decimals": (value / vwap_volume).quantize(VWAP_PRECISION)
                == bar["vw"],
                "reported_shares": bar["v"],
                "vwap_eligible_shares": vwap_volume,
            }
        )
        aggregate_value += value
        aggregate_volume += vwap_volume
        reported_value += bar["vw"] * bar["v"]
        reported_volume += bar["v"]
    return {
        "minutes": minutes,
        "opening_trade_matches_auction": auction_match,
        "official_open_matches_auction": official_match,
        "minute_bar_open_matches_auction_trade_price": bars[0][1]["o"] == arca["p"],
        "opening_trade_fraction_of_first_vwap_volume": Decimal(opening_trade_volume)
        / minutes[0]["vwap_eligible_shares"],
        "reported_volume_weighted_minus_trade_eligible_vwap_dollars": (
            reported_value / reported_volume - aggregate_value / aggregate_volume
        ),
    }


def audit(root):
    root = _check(root, collection=True)
    if "quarantine" not in root.parts:
        raise ValueError("Pilot snapshots must stay in quarantine")
    checks, digests = {}, {}
    for day, timing in schedule(START, END).iterrows():
        session = str(day.date())
        rows = {}
        for kind, request in source_requests(day, timing.open):
            path = root / f"{session}-{kind}.json"
            if _check(path, collection=True) != path:
                raise ValueError(f"Symlink in opening audit: {path.name}")
            pages = list(archived_pages(path, kind, request, None, parse_float=Decimal))
            digests[path.name] = sha256(path)
            rows[kind] = (
                auction_openings(pages)
                if kind == "auctions"
                else market_rows(pages, kind, symbols=SYMBOLS)
            )
        checks[session] = {
            symbol: compare_opening(
                rows["bars"][symbol], rows["trades"][symbol], rows["auctions"][symbol], timing.open
            )
            for symbol in SYMBOLS
        }
    return {
        "feed": "sip",
        "scope": "historical_opening_vwap_definition",
        "original_live_receipt_times": "unknown",
        "input_hashes": digests,
        "session_checks": checks,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    try:
        archive = _check(ARCHIVE, collection=True)
        report = audit(archive)
        receipt = archive / "definition.json"
        if _check(receipt, collection=True) != receipt:
            raise ValueError("Symlink in opening audit receipt")
        publish(receipt, report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
