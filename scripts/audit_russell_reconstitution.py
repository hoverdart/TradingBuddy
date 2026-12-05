"""Reconcile the fixed IWM/SPY closing and holdings receipts at one audit clock."""

import argparse
import json
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import observe_iwm_reconstitution_holdings as holdings
import observe_russell_reconstitution_close as market
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report
from public_http_receipt import now_utc, stamp, verify_response

from tradingbuddy.data.access import _check

ARCHIVE = market.ARCHIVE.parent
PUBLISHER = ARCHIVE / "publisher"
NOTICE_SOURCES = ("calendar", "catalog", "additions", "deletions")


def publisher_evidence(root, as_of):
    folder = checked(root / PUBLISHER)
    try:
        raw = checked(folder / "summary.json").read_bytes()
    except FileNotFoundError:
        return {"status": "missing_publisher_summary"}
    if sha256(raw).hexdigest() != market.PUBLISHER_SHA256:
        raise ValueError("Russell publisher summary disagrees with the market observation plan")
    sources = json.loads(raw)["sources"]
    if sources.keys() != set(NOTICE_SOURCES):
        raise ValueError("Unexpected sources in the Russell publisher summary")
    last_received = max(stamp(source["received_at_utc"]) for source in sources.values())
    if last_received > as_of:
        return {"status": "pending"}
    for name, source in sources.items():
        receipt = checked(folder / f"{name}.json").read_bytes()
        if sha256(receipt).hexdigest() != source["receipt_sha256"]:
            raise ValueError(f"Russell publisher {name} receipt checksum disagrees")
        record = json.loads(receipt)
        body, received = verify_response(record, source["url"], as_of)
        if (
            body is None
            or received != stamp(source["received_at_utc"])
            or record["http_status"] != 200
            or record["error"] is not None
            or record["body_sha256"] != source["body_sha256"]
        ):
            raise ValueError(f"Russell publisher {name} body or receipt clock disagrees")
    return {
        "status": "verified_russell_3000_notices_and_calendar",
        "last_http_received_at_utc": last_received.isoformat(),
        "summary_sha256": market.PUBLISHER_SHA256,
        "sources": sources,
    }


def quote_comparison(slots):
    comparisons = {}
    spread_changes = {}
    for symbol in market.SYMBOLS:
        pair = [slot.get("symbols", {}).get(symbol, {}) for slot in slots.values()]
        statuses = {
            role: mark.get("status", "missing")
            if slot["status"] == "verified_response"
            else slot["status"]
            for (role, slot), mark in zip(slots.items(), pair, strict=True)
        }
        if "pending" in statuses.values():
            comparisons[symbol] = {"status": "pending", "status_by_session": statuses}
        elif any(status != "two_sided" for status in statuses.values()):
            comparisons[symbol] = {
                "status": "quote_pair_unavailable",
                "status_by_session": statuses,
            }
        else:
            before, after = pair
            spread = Decimal(str(after["spread_bps"])) - Decimal(str(before["spread_bps"]))
            spread_changes[symbol] = spread
            comparisons[symbol] = {
                "status": "compared",
                "spread_change_bps": str(spread),
                "quote_age_change_ns": after["age_at_cutoff_ns"] - before["age_at_cutoff_ns"],
            }
    return {
        "feed": "iex",
        "sessions": slots,
        "symbol_comparisons": comparisons,
        "iwm_minus_spy_spread_change_bps": (
            str(spread_changes["IWM"] - spread_changes["SPY"])
            if len(spread_changes) == len(market.SYMBOLS)
            else None
        ),
    }


def auction_evidence(slots):
    sessions = {}
    for role, slot in slots.items():
        available = slot.get("available_at_utc")
        sessions[role] = {
            **slot,
            "published_by_receipt_due": (
                stamp(available) <= stamp(slot["receipt_due_utc"]) if available else None
            ),
        }
    return {"feed": "sip", "sessions": sessions}


def audit(root, as_of):
    slots = market.audit(root, as_of)["slots"]
    checkpoints = {
        checkpoint: {role: slots[f"{day}:{checkpoint}"] for day, role in market.DATES.items()}
        for checkpoint in market.CHECKPOINTS
    }
    try:
        publisher = publisher_evidence(root, as_of)
    except market.READ_ERRORS as error:
        publisher = {"status": "unverifiable", "reason": str(error)}
    return {
        "scope": "russell_december_2026_publisher_market_and_holdings_receipts",
        "as_of_utc": as_of.isoformat(),
        "publisher": publisher,
        "iex_quote_comparisons": {
            name: quote_comparison(checkpoints[name]) for name in market.CHECKPOINTS[:2]
        },
        "delayed_sip_auction": auction_evidence(checkpoints["delayed_sip_auction"]),
        "iwm_dated_holdings": holdings.audit(root, as_of),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--retain", action="store_true", help="Publish the local audit receipt")
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and args.as_of > now:
        parser.error("--as-of requires a current or earlier clock")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing Russell observation archive")
        report = audit(root, args.as_of or now)
        if args.retain:
            destination = checked(root / ARCHIVE / "readout" / f"{now:%Y%m%dT%H%M%S%fZ}.json")
            publish_timed_report(destination, report)
    except market.READ_ERRORS as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
