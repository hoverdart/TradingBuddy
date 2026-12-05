"""Check matched C16 opening inputs without evaluating a strategy."""

import argparse
import json
from datetime import timedelta
from decimal import Decimal
from fractions import Fraction
from hashlib import sha256
from pathlib import Path

import observe_finra_short_sale_volume as finra
import verify_alpaca_stream as opening_stream
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import read_timed_report
from probe_alpaca_stream import MODEL_MINUTES, opening_bounds
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/finra-next-session-inputs-v1")
OPENING_GRID_AVAILABLE = "opening_minute_grid_available"


def iex_opening(root, session, checked_at, opening, deadline):
    attempt, manifest, blocker = opening_stream.opening_capture(root, session, checked_at)
    if blocker:
        return {"status": "not_verified", "reason": blocker}
    receipt = read_timed_report(attempt / "verification.json", checked_at)
    if receipt is None:
        return {"status": "not_verified", "reason": "verification_not_observed"}
    raw, available = receipt
    if available < stamp(json.loads(manifest)["finished_at"]):
        raise ValueError("IEX verification publication precedes capture completion")
    replay, _ = opening_stream.read_attempt(
        attempt, session, opening, deadline, minutes=MODEL_MINUTES
    )
    if replay != json.loads(raw) or replay["manifest_sha256"] != sha256(manifest).hexdigest():
        raise ValueError("Retained IEX verification disagrees with its capture")
    reason, _ = opening_stream.cutoff_outcome(replay)
    return {
        "status": "reproduced",
        "bar_cutoff_outcome": reason,
        "manifest_sha256": replay["manifest_sha256"],
        "verification_sha256": sha256(raw).hexdigest(),
        "verification_available_at_utc": available.isoformat(),
    }


def finra_versions(report):
    versions = {}
    missing_links = set()
    catalog_seen = False
    for slot, row in report["attempts"].items():
        if row.get("catalog", {}).get("status") == "catalog_observed":
            catalog_seen = True
            missing_links.update(row["catalog"]["additional_file_links"])
        if row["status"] == "verified_file":
            file = row["file"]
            source = {
                "url": finra.CANONICAL,
                "available_at_utc": row["available_at_utc"],
                "http_received_at_utc": file["http_received_at_utc"],
                "capture_sha256": row["capture_sha256"],
                "slot": slot,
            }
            version = versions.setdefault(
                file["body_sha256"], {"rows": file["reported_rows"], "sources": []}
            )
            version["sources"].append(source)
    for row in report["verified_linked_versions_before_open"]:
        missing_links.discard(row["url"])
        source = {
            name: row[name]
            for name in (
                "url",
                "available_at_utc",
                "http_received_at_utc",
                "capture_sha256",
                "slot",
            )
        }
        version = versions.setdefault(
            row["body_sha256"], {"rows": row["reported_rows"], "sources": []}
        )
        version["sources"].append(source)
    return versions, catalog_seen, sorted(missing_links)


def observed_share(versions, symbol):
    by_version = {}
    fractions = set()
    for digest, version in versions.items():
        row = version["rows"].get(symbol)
        if row is None:
            by_version[digest] = {"status": "missing_symbol"}
            continue
        total = Decimal(row["total_volume"])
        if not total:
            by_version[digest] = {"status": "zero_total_volume"}
            continue
        fraction = Fraction(Decimal(row["short_volume"])) / Fraction(total)
        fractions.add(fraction)
        by_version[digest] = {
            "status": "available",
            "short_share_numerator": fraction.numerator,
            "short_share_denominator": fraction.denominator,
        }
    if not by_version:
        status = "no_verified_version"
    elif len(fractions) > 1:
        status = "conflicting_observed_shares"
    elif any(row["status"] != "available" for row in by_version.values()):
        status = "incomplete_observed_versions"
    else:
        status = "consistent_observed_share"
    return {"status": status, "by_version": by_version}


def audit(root, checked_at):
    _, opened = finra.schedule_observation()
    # FINRA receipt visibility is frozen strictly before the regular open.
    finra_cutoff = min(checked_at, opened - timedelta(microseconds=1))
    versions, catalog_seen, missing_links = finra_versions(finra.audit(root, finra_cutoff))
    opening, deadline = opening_bounds(finra.NEXT_SESSION, minutes=MODEL_MINUTES)
    if opening != opened:
        raise ValueError("FINRA and IEX reference sessions disagree")
    opening_cutoff = opening + MODEL_MINUTES * finra.MINUTE
    try:
        market = (
            iex_opening(root, finra.NEXT_SESSION, checked_at, opening, deadline)
            if checked_at >= deadline
            else {"status": "pending"}
        )
    except finra.UNREADABLE as error:
        market = {"status": "unverifiable", "reason": str(error)}
    grid_ready = market.get("bar_cutoff_outcome") == OPENING_GRID_AVAILABLE
    symbols = {}
    for symbol in finra.SYMBOLS:
        share = observed_share(versions, symbol)
        symbols[symbol] = {
            **share,
            "both_arms_have_common_inputs": (
                grid_ready and share["status"] == "consistent_observed_share" and not missing_links
            ),
        }
    return {
        "scope": "finra_next_session_matched_input_observation",
        "trade_date_et": finra.TRADE_DATE.isoformat(),
        "comparison_session_et": finra.NEXT_SESSION.isoformat(),
        "checked_at_utc": checked_at.isoformat(),
        "finra_as_of_utc": finra_cutoff.isoformat(),
        "opening_reference_cutoff_utc": opening_cutoff.isoformat(),
        "opening_reference_grid_available": grid_ready,
        "iex_opening_verification": market,
        "finra_catalog_observed": catalog_seen,
        "catalog_links_without_verified_file": missing_links,
        "finra_versions": versions,
        "symbols": symbols,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("status", "run-due"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("--as-of requires status and a current or earlier clock")
    try:
        root = _check(args.root, collection=True)
        if args.mode == "run-due" and now.astimezone(finra.EASTERN).date() != finra.NEXT_SESSION:
            result = {"status": "outside_observation_date"}
        else:
            result = audit(root, args.as_of or now)
            if args.mode == "run-due":
                name = f"{finra.NEXT_SESSION}-{now:%Y%m%dT%H%M%S%fZ}.json"
                publication = root / ARCHIVE / name
                if _check(publication, collection=True) != publication:
                    raise ValueError("FINRA matched input report path contains a symlink")
                publish(publication, result)
    except finra.UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
