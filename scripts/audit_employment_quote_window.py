"""Check quote coverage and spreads around the scheduled December employment release."""

import argparse
import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median
from zoneinfo import ZoneInfo

from audit_xlf_basket_sources import INCOMPLETE, safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import archived_pages, market_rows, usable_quote
from quote_update_cadence import quote_update_cadence

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/employment-release-quotes-v1")
RELEASE = date(2026, 12, 4)
PRIOR_RELEASE = date(2026, 11, 6)
CALENDAR_URL = "https://www.bls.gov/schedule/news_release/empsit.htm"
NEW_YORK = ZoneInfo("America/New_York")
SYMBOLS = ("SPY", "XLF")
WINDOW = timedelta(minutes=1)
HISTORICAL_DELAY = timedelta(minutes=15)


def reference_session():
    calendar = schedule(str(PRIOR_RELEASE + timedelta(days=1)), str(RELEASE - timedelta(days=1)))
    full_fridays = calendar[
        (calendar.index.weekday == RELEASE.weekday())
        & (calendar.close - calendar.open == timedelta(hours=6, minutes=30))
    ]
    if full_fridays.empty:
        raise ValueError("No full Friday between the scheduled employment releases")
    return full_fridays.index[-1].date()


def anchor(day):
    return datetime.combine(day, time(8, 30), NEW_YORK).astimezone(UTC)


def summarize(rows, start, mark, end):
    before, after = [], []
    outside = 0
    for event, quote in rows:
        if not start <= event <= end:
            raise ValueError("Quote event is outside the requested bounds")
        if event == end:
            outside += 1
            continue
        (before if event < mark else after).append(quote)

    def metrics(updates):
        valid = [quote for quote in updates if usable_quote(quote)]
        spreads = [
            20_000 * (quote["ap"] - quote["bp"]) / (quote["ap"] + quote["bp"]) for quote in valid
        ]
        return {
            "quote_updates": len(updates),
            "two_sided_updates": len(valid),
            "median_spread_bps": round(float(median(spreads)), 6) if spreads else None,
        }

    return {"before": metrics(before), "after": metrics(after), "at_end_excluded": outside}


def quote_window(root, day, client=None, *, include_event_cadence=False):
    mark = anchor(day)
    start, end = mark - WINDOW, mark + WINDOW
    path = safe_path(root / f"{day}.json")
    parameters = {
        "symbols": ",".join(SYMBOLS),
        "feed": "sip",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "limit": 10000,
        "sort": "asc",
        "asof": "-",
    }
    payloads = list(archived_pages(path, "quotes", parameters, client, parse_float=Decimal))
    for payload in payloads:
        batch = payload["quotes"] or {}
        if "next_page_token" not in payload or sum(map(len, batch.values())) > parameters["limit"]:
            raise ValueError("Unexpected pagination metadata in the SIP quote response")
    rows = market_rows(payloads, "quotes", symbols=SYMBOLS)
    pages = json.loads(path.read_bytes())["pages"]
    receipts = [utc(datetime.fromisoformat(page["retrieved_at_utc"])) for page in pages]
    if receipts != sorted(receipts) or receipts[0] < end + HISTORICAL_DELAY:
        raise ValueError("Historical SIP window must be retained after the data delay")
    report = {
        "session_date_et": day.isoformat(),
        "anchor_utc": mark.isoformat(),
        "start_utc_inclusive": start.isoformat(),
        "end_utc_exclusive": end.isoformat(),
        "receipt_sha256": sha256(path),
        "page_count": len(payloads),
        "first_page_retrieved_at_utc": receipts[0].isoformat(),
        "last_page_retrieved_at_utc": receipts[-1].isoformat(),
        "symbols": {symbol: summarize(rows[symbol], start, mark, end) for symbol in SYMBOLS},
    }
    if include_event_cadence:
        report["event_cadence"] = {
            symbol: {
                "before": quote_update_cadence(rows[symbol], start, mark),
                "after": quote_update_cadence(rows[symbol], mark, end),
            }
            for symbol in SYMBOLS
        }
    return report


def audit(root, now, *, fetch=False, reference_only=False, include_event_cadence=False):
    if not reference_only and utc(now) < anchor(RELEASE) + WINDOW + HISTORICAL_DELAY:
        raise ValueError("The scheduled release quote window is still pending")
    client = HistoricalClient(Credentials.from_environment()) if fetch else None
    reference = reference_session()
    report = {
        "scope": "premarket_quote_coverage_and_spreads_only",
        "scheduled_release_source": CALENDAR_URL,
        "scheduled_release_utc": anchor(RELEASE).isoformat(),
        "actual_bls_publication_receipt": "unverified",
        "feed": "sip",
        "original_quote_receipt_times": "unobserved",
        "reference_rule": "most recent full Friday before the release without Employment Situation",
        "reference": quote_window(
            root, reference, client, include_event_cadence=include_event_cadence
        ),
    }
    if not reference_only:
        report["scheduled_release_date"] = quote_window(
            root, RELEASE, client, include_event_cadence=include_event_cadence
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Retrieve missing historical pages")
    parser.add_argument("--reference-only", action="store_true")
    parser.add_argument("--include-event-cadence", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        root = safe_path(root / ARCHIVE)
        result = audit(
            root,
            datetime.now(UTC),
            fetch=args.fetch,
            reference_only=args.reference_only,
            include_event_cadence=args.include_event_cadence,
        )
        stem = "reference" if args.reference_only else "report"
        suffix = "-event-cadence" if args.include_event_cadence else ""
        destination = safe_path(root / f"{stem}{suffix}.json")
        publish(destination, result)
    except (*INCOMPLETE, MissingCredentials, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
