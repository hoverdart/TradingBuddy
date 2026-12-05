"""Compare historical SIP quote events immediately around the fixed SPY opening marks."""

import argparse
import json
from decimal import Decimal, InvalidOperation
from pathlib import Path

import pandas as pd
from audit_sector_monthly_coverage import monthly_clocks
from audit_spy_historical_cutoffs import ARCHIVE as CUTOFF_ARCHIVE
from audit_spy_historical_cutoffs import bound_json
from audit_spy_volatility_inputs import ARCHIVE as SIP_ARCHIVE
from audit_spy_volatility_inputs import SYMBOL, execution_requests
from audit_xlf_basket_quotes import LOOKBACK, quote_history
from check_sector_data_pilot import decode_archived_pages, market_rows, quote_status
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-historical-opening-quote-boundaries-v1")
CUTOFF_HASH = "1c4044d35450ec3b8b71a97eab563a56d45a41064fea9e2c5e3fb11ecaba18ad"


def compare_books(before, before_status, after, after_status, mark):
    last = before_status.get("latest_event_at_utc")
    first = after_status.get("first_event_at_utc")
    last_event = pd.Timestamp(last) if last is not None else None
    first_event = pd.Timestamp(first) if first is not None else None
    result = {
        "latest_at_or_before_cutoff": before_status,
        "first_in_window_from_cutoff": after_status,
        "latest_event_age_at_cutoff_ns": (mark - last_event).value
        if last_event is not None
        else None,
        "first_event_delay_after_cutoff_ns": (first_event - mark).value
        if first_event is not None
        else None,
        "same_event_archive_conflict": None,
        "bid_price_changed": None,
        "ask_price_changed": None,
        "displayed_size_changed": None,
    }
    if before_status["status"] != "two_sided" or after_status["status"] != "present":
        return result

    left = before[-1][1]
    right = next(row for at, row in after if at == first_event)
    if last_event == first_event:
        conflict = left != right
        result["same_event_archive_conflict"] = conflict
        if conflict:
            return result
    result.update(
        bid_price_changed=left["bp"] != right["bp"],
        ask_price_changed=left["ap"] != right["ap"],
        displayed_size_changed=(left["bs"], left["as"]) != (right["bs"], right["as"]),
    )
    return result


def audit(root, client=None):
    root = _check(root, collection=True)
    archive = checked_path(root / ARCHIVE)
    source = bound_json(root, CUTOFF_ARCHIVE / "coverage.json", CUTOFF_HASH)["opening_cutoffs"]
    clocks = monthly_clocks()
    if source.keys() != clocks.keys():
        raise ValueError("Changed SPY opening cutoff grid")
    sessions = {}
    for day, (mark, _) in clocks.items():
        if source[day]["opening_cutoff_utc"] != mark.isoformat():
            raise ValueError(f"Changed SPY opening cutoff for {day}")
        previous, receipt = quote_history(
            checked_path(archive / f"{day}-before.json"),
            (SYMBOL,),
            mark,
            "sip",
            client,
            lookback=LOOKBACK,
        )
        path = SIP_ARCHIVE / f"{day}-quotes.json"
        opening_archive = source[day]["sip_opening_archive"]
        after_hash = opening_archive["archive_sha256"]["quotes"]
        capture = bound_json(root, path, after_hash)
        request = dict(execution_requests(mark))["quotes"]
        pages = decode_archived_pages(capture, path.name, "quotes", request, parse_float=Decimal)
        following = market_rows(pages, "quotes", symbols=(SYMBOL,))[SYMBOL]
        after_status = quote_status(following, mark)
        if after_status != opening_archive["five_second_quote_window"]:
            raise ValueError(f"Changed opening quote evidence for {day}")
        sessions[day] = {
            "cutoff_utc": mark.isoformat(),
            **compare_books(
                previous[SYMBOL], receipt["statuses"][SYMBOL], following, after_status, mark
            ),
            "at_or_before_archive_sha256": receipt["receipt_sha256"],
            "at_or_before_retrieved_at_utc": [at.isoformat() for at in receipt["retrieved_at_utc"]],
            "after_archive_sha256": after_hash,
        }
    return {
        "scope": "historical_spy_quote_event_boundary_coverage",
        "feed": "sip",
        "symbol": SYMBOL,
        "window_seconds_each_side": LOOKBACK.total_seconds(),
        "original_local_receipt_times": "unknown",
        "cutoff_audit_sha256": CUTOFF_HASH,
        "sessions": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--fetch", action="store_true", help="Retrieve missing pre-cutoff SIP quotes"
    )
    args = parser.parse_args()
    try:
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(args.root, client)
        publish(
            checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage.json"), report
        )
        print(json.dumps(report, indent=2))
    except (InvalidOperation, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
