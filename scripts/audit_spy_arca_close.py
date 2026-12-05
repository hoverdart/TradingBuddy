"""Check SPY's Arca close conditions against a dated issuer receipt."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from pathlib import Path

import observe_sector_closes as issuer
from audit_expiration_close_auctions import ClosingHistory, read_pages
from audit_sector_close_auctions import ARCA, CLOSING_TRADE
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import positive, timestamp
from observe_cta_symbol_file import audit as audit_cta
from observe_opening_auction_receipt import auction_request
from observe_sector_distributions import parse_time
from probe_sector_quote_clock import checked_path

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.alpaca_trade_window import DELAYED_SIP_LAG
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-arca-close-v1")
SYMBOL = "SPY"
OFFICIAL_CLOSE = "M"
CONDITIONS = {
    CLOSING_TRADE: "closing_trade",
    OFFICIAL_CLOSE: "official_close",
    "9": "consolidated_close_correction",
}


def arca_records(pages, session, close, end):
    records = {code: [] for code in CONDITIONS}
    seen = False
    for page in pages:
        batch = page["auctions"] or {}
        if not isinstance(batch, dict) or set(batch) - {SYMBOL}:
            raise ValueError("Unexpected SPY auction batch")
        for day in batch.get(SYMBOL, []):
            if seen or day["d"] != session.isoformat():
                raise ValueError("Unexpected or duplicated SPY auction session")
            seen = True
            for row in day["c"] or []:
                code = row["c"]
                if row["x"] != ARCA or code not in records:
                    continue
                event = timestamp(row)
                if not close <= event < end or not positive(row.get("p")):
                    raise ValueError("Invalid Arca close record")
                if code == CLOSING_TRADE and (type(row.get("s")) is not int or row["s"] <= 0):
                    raise ValueError("Invalid share count for the Arca closing trade")
                records[code].append(row)
    return records


def audit(root, session, at, client=None, *, compare_cta=False):
    day = session.isoformat()
    at = utc(at)
    calendar = schedule(day, day)
    if calendar.empty:
        raise ValueError("Expected a scheduled SPY session")
    close = calendar.close.iloc[0]
    end = close + timedelta(minutes=1)
    earliest_fetch = end + DELAYED_SIP_LAG
    report = {
        "scope": "spy_arca_close_receipt_comparison",
        "session_date_et": day,
        "evidence_as_of_utc": at.isoformat(),
        "scheduled_close_utc": close.isoformat(),
        "window_end_utc": end.isoformat(),
        "feed": "sip",
        "original_market_receipt_times": "unobserved",
        "status": "pending",
    }
    if at < earliest_fetch:
        if client is not None:
            raise ValueError("Allow the one-minute SIP window and 15-minute delay to finish")
        return report

    path = checked_path(root / ARCHIVE / day / "auctions.json")
    request = auction_request(close, symbols=(SYMBOL,))
    pages, archive = read_pages(path, "auctions", request, earliest_fetch, client)
    if client is not None:
        at = datetime.now(UTC)
        report["evidence_as_of_utc"] = at.isoformat()
    received = parse_time(archive["page_receipts_utc"][-1])
    if received > at:
        return report

    records = arca_records(pages, session, close, end)
    versions = (
        issuer.audit(checked_path(root / issuer.SPY_ARCHIVE), at, symbols=(SYMBOL,))["versions"]
        .get(day, {})
        .get(SYMBOL, [])
    )
    issuer_close = versions[-1] if versions else None
    report.update(
        status="complete",
        archive=archive,
        auction_evidence_available_at_utc=received.isoformat(),
        issuer_close_available_at_utc=issuer_close["available_at_utc"] if issuer_close else None,
        issuer_body_sha256=issuer_close["source_sha256"] if issuer_close else None,
        arca={
            label: [timestamp(row).isoformat() for row in records[code]]
            for code, label in CONDITIONS.items()
        },
    )
    official = records[OFFICIAL_CLOSE]
    closing_trade = records[CLOSING_TRADE]
    if len(official) == len(closing_trade) == 1:
        report["official_close_matches_closing_trade"] = official[0]["p"] == closing_trade[0]["p"]
    if issuer_close and len(official) == 1:
        report["official_close_matches_issuer"] = official[0]["p"] == Decimal(issuer_close["price"])
    if compare_cta:
        reference = audit_cta(root, session, at, include_close=True)
        cta = {"status": reference["status"]}
        if reference.get("intended_next_session_date_et") is not None:
            prices = reference["symbols"][SYMBOL]
            cta.update(
                available_at_utc=reference["available_at_utc"],
                intended_next_session_date_et=reference["intended_next_session_date_et"],
                filename=reference["selected_filename"],
                body_sha256=reference["file_body_sha256"],
                receipt_sha256=reference["file_receipt_sha256"],
            )
            if len(official) == 1:
                for name in ("primary_previous_close", "consolidated_close"):
                    if prices[name] is not None:
                        cta[f"{name}_matches_arca_official_close"] = official[0]["p"] == Decimal(
                            prices[name]
                        )
        elif reference["status"] == "verified":
            cta["status"] = "unconfirmed_session_mapping"
        report["cta_symbol_reference"] = cta
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--as-of", type=parse_time)
    mode.add_argument("--fetch", action="store_true")
    parser.add_argument("--compare-cta", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing forward archive")
        now = datetime.now(UTC)
        if args.as_of is not None and args.as_of > now:
            raise ValueError("The archive check requires a current or earlier clock")
        client = (
            ClosingHistory(Credentials.from_environment(), symbols=(SYMBOL,))
            if args.fetch
            else None
        )
        report = audit(root, args.session, args.as_of or now, client, compare_cta=args.compare_cta)
        if args.retain:
            at = parse_time(report["evidence_as_of_utc"])
            archive = root / ARCHIVE / str(args.session)
            if args.compare_cta:
                archive /= "cta-comparisons"
            save = archive / f"{at:%Y%m%dT%H%M%S.%fZ}.json"
            publish(checked_path(save), report)
    except (InvalidOperation, OSError, KeyError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
