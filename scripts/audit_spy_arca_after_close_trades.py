"""Audit Arca SPY official-close sale conditions from the core close to 8 p.m. Eastern."""

import argparse
import json
from datetime import UTC, date, datetime, time
from decimal import Decimal
from pathlib import Path
from zoneinfo import ZoneInfo

from audit_expiration_close_auctions import read_pages
from audit_spy_arca_close import ARCA, CONDITIONS, SYMBOL
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import market_rows
from compare_delayed_sip_trades import SipTradeHistory, history_request
from observe_sector_distributions import parse_time
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.alpaca_trade_window import DELAYED_SIP_LAG, trade_id, utc_timestamp
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-arca-after-close-trades-v1")
EASTERN = ZoneInfo("America/New_York")


def window(session):
    day = session.isoformat()
    calendar = schedule(day, day)
    if calendar.empty:
        raise ValueError("Expected a scheduled SPY session")
    return calendar.close.iloc[0], utc_timestamp(datetime.combine(session, time(20), EASTERN))


def sale_condition_records(rows, start, end):
    records = {label: [] for label in CONDITIONS.values()}
    previous = start
    for event, row in rows:
        if not previous <= event < end or row.get("z") != "B":
            raise ValueError("Unexpected SIP SPY trade time or listing tape")
        previous = event
        if row["x"] != ARCA:
            continue
        conditions = row["c"]
        if not isinstance(conditions, list) or not all(
            isinstance(code, str) for code in conditions
        ):
            raise ValueError("Invalid Arca trade conditions")
        for code, label in CONDITIONS.items():
            if code not in conditions:
                continue
            price = Decimal(str(row["p"]))
            if not price.is_finite() or price <= 0:
                raise ValueError("Invalid Arca close or correction price")
            records[label].append(
                {
                    "event_at_utc": event.isoformat(),
                    "trade_id": trade_id(row, "i"),
                    "price_usd": str(price),
                    "conditions": conditions,
                }
            )
    return records


def audit(root, session, as_of, client=None):
    start, end = window(session)
    completed = end + DELAYED_SIP_LAG
    report = {
        "scope": "spy_arca_after_close_sip_trade_condition_coverage",
        "session_date_et": str(session),
        "feed": "sip",
        "event_start_utc": start.isoformat(),
        "event_end_exclusive_utc": end.isoformat(),
        "original_market_receipt_times": "unobserved",
    }
    if as_of <= completed:
        return {**report, "status": "awaiting_late_session_history"}
    path = checked_path(root / ARCHIVE / str(session) / "trades.json")
    if client is None and not path.is_file():
        return {**report, "status": "archive_unavailable"}
    request = {**history_request(start, end), "symbols": SYMBOL}
    pages, evidence = read_pages(path, "trades", request, completed, client)
    if client is not None:
        as_of = datetime.now(UTC)
    received = parse_time(evidence["page_receipts_utc"][-1])
    if received > as_of:
        return {**report, "status": "archive_not_yet_received"}
    rows = market_rows(pages, "trades", symbols=(SYMBOL,))[SYMBOL]
    return {
        **report,
        "status": "verified" if rows else "empty_history",
        "terminal_page_received_at_utc": received.isoformat(),
        "archive": evidence,
        "sip_trade_records": len(rows),
        "arca_close_records": sale_condition_records(rows, start, end),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--as-of", type=parse_time)
    mode.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        now = datetime.now(UTC)
        if args.as_of is not None and args.as_of > now:
            raise ValueError("The audit requires a current or earlier clock")
        client = SipTradeHistory(Credentials.from_environment()) if args.fetch else None
        report = audit(root, args.session, args.as_of or now, client)
        if args.retain and report["status"] in {"verified", "empty_history"}:
            path = checked_path(root / ARCHIVE / str(args.session) / "audit.json")
            publish(path, report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (ArithmeticError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
