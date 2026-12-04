"""Audit when auction confirmations could be matched to the delayed SIP stream."""

import argparse
import json
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import observe_opening_auction_receipt as auction
import probe_delayed_sip_trades as stream
from check_forward_coverage import DEFAULT_ROOT
from compare_delayed_sip_trades import verified_trade_receipts
from verify_alpaca_stream import parse_utc, safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.research.alpaca_trade_window import project_trade_window, utc_timestamp
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/alpaca-opening-auction-timeline")
UNREADABLE = (OSError, KeyError, TypeError, ValueError, RuntimeError, OverflowError)


def inspect_auction(root, session, poll, cutoff, as_of):
    path = root / auction.ARCHIVE / session.isoformat() / f"{poll}.json"
    try:
        raw = safe_read(path)
        receipt = json.loads(raw)
        if not receipt["pages"]:
            if parse_utc(receipt["started_at_utc"]) > as_of:
                return {"status": "not_observed"}, {}
            return {"status": "receipt_clock_unverified"}, {}
        received = max(parse_utc(page["received_at_utc"]) for page in receipt["pages"])
        if received > as_of:
            return {"status": "not_observed"}, {}
        if (receipt["poll"], receipt["session_date_et"]) != (poll, session.isoformat()):
            raise ValueError("Auction receipt session or poll disagrees with its archive path")
        verified = auction.verify(receipt, include_trade_terms=True)
        evidence = {
            "received_at_utc": received.isoformat(),
            "receipt_sha256": sha256(raw).hexdigest(),
            "http_statuses": verified["http_statuses"],
        }
        if received > cutoff:
            return {**evidence, "status": "received_after_checkpoint"}, {}
        if not verified["complete_response_by_cutoff"]:
            return {**evidence, "status": "auction_unavailable", "error": verified["error"]}, {}
        return {**evidence, "status": "verified"}, verified["symbols"]
    except FileNotFoundError:
        return {"status": "not_observed"}, {}
    except UNREADABLE as error:
        return {"status": "unverified", "error": str(error)}, {}


def visible_stream_attempt(root, session, as_of, opening_minutes):
    parent = stream.opening_archive_parent(root, session, opening_minutes)
    if _check(parent, collection=True) != parent:
        raise ValueError("Symlink in delayed SIP session archive")
    candidates = []
    for attempt in sorted(parent.glob("attempt-*")):
        try:
            manifest = safe_read(attempt / "manifest.json")
        except FileNotFoundError:
            continue
        if parse_utc(json.loads(manifest)["finished_at"]) <= as_of:
            candidates.append((attempt, sha256(manifest).hexdigest()))
    if len(candidates) > 1:
        raise ValueError("Expected exactly one visible delayed SIP capture")
    return candidates[0] if candidates else None


def inspect_stream(root, session, as_of, deadline, *, opening_minutes=stream.OPENING_MINUTES):
    if as_of < deadline:
        return {"status": "pending"}, {}
    try:
        visible = visible_stream_attempt(root, session, as_of, opening_minutes)
        if visible is None:
            return {"status": "not_observed"}, {}
        attempt, expected_digest = visible
        report = stream.verify(attempt)
        if (
            report["manifest_sha256"] != expected_digest
            or report["session_date_et"] != session.isoformat()
            or report.get("opening_minutes", stream.OPENING_MINUTES) != opening_minutes
        ):
            raise ValueError("Delayed SIP manifest disagrees with the observed capture")
        evidence = {
            "status": report["status"],
            "manifest_sha256": report["manifest_sha256"],
            "frames_sha256": report["frames_sha256"],
            "blockers": report["blockers"],
        }
        if opening_minutes != stream.OPENING_MINUTES:
            evidence["reference_receipt_checkpoints"] = report["reference_receipt_checkpoints"]
        if opening_minutes == stream.COMPARISON_MINUTES:
            evidence["candidate_close_receipt_checkpoints"] = report[
                "candidate_close_receipt_checkpoints"
            ]
        return evidence, (
            verified_trade_receipts(attempt, report)
            if report["status"] == "verified_capture"
            else {}
        )
    except UNREADABLE as error:
        return {"status": "unverified", "error": str(error)}, {}


def match_identity(receipts, symbol, opened, ended, cutoff, terms):
    if len(terms) != 1:
        return {"status": "auction_identity_missing" if not terms else "auction_identity_ambiguous"}
    term = terms[0]
    identity = (
        term["venue"],
        utc_timestamp(term["event_at_utc"]),
        Decimal(term["price"]),
        term["shares"],
    )
    try:
        view = project_trade_window(
            receipts, feed=stream.FEED, symbol=symbol, start=opened, end=ended, as_of=cutoff
        )
    except UNREADABLE as error:
        return {"status": "trade_projection_unverified", "error": str(error)}
    matches = {
        row.original_trade_id
        for row in view.opening_trade_versions
        if (row.venue, row.event_at, row.terms.price, row.terms.shares) == identity
    }
    if len(matches) == 1:
        return {"status": "matched", "original_trade_id": next(iter(matches))}
    return {"status": "unmatched" if not matches else "ambiguous_stream_identity"}


def audit(root, session, as_of):
    opened = stream.opening_time(session)
    ended = opened + stream.OPENING_LENGTH
    delayed_cutoff = ended + stream.DELAY
    deadline = delayed_cutoff + stream.CAPTURE_GRACE
    checkpoints = {
        "regular_cutoff": (ended, "before_decision"),
        "delayed_cutoff": (delayed_cutoff, "after_first_minute_delay"),
        "capture_deadline": (deadline, "after_delayed_cutoff"),
    }
    stream_report, receipts = inspect_stream(root, session, as_of, deadline)
    results = {}
    for name, (cutoff, poll) in checkpoints.items():
        row = results[name] = {"cutoff_utc": cutoff.isoformat(), "poll": poll}
        if cutoff > as_of:
            row["status"] = "pending"
            continue
        evidence, symbols = inspect_auction(root, session, poll, cutoff, as_of)
        row["auction"] = evidence
        if name == "regular_cutoff":
            row["status"] = "before_delayed_trade_window"
        elif evidence["status"] != "verified" or stream_report["status"] != "verified_capture":
            row["status"] = "identity_unverified"
        else:
            row["status"] = "compared"
            row["symbols"] = {
                symbol: match_identity(
                    receipts[symbol],
                    symbol,
                    opened,
                    ended,
                    cutoff,
                    symbol_report["opening_trade_terms"],
                )
                for symbol, symbol_report in symbols.items()
            }
    return {
        "scope": "opening_auction_identity_timing_only",
        "session_date_et": session.isoformat(),
        "as_of_utc": as_of.isoformat(),
        "auction_feed": "sip",
        "trade_feed": stream.FEED,
        "stream_capture": stream_report,
        "checkpoints": results,
    }


def audit_reference_clocks(root, session, as_of, *, with_closes=False):
    opened = stream.opening_time(session)
    clocks = stream.reference_clocks(opened)
    minutes = stream.COMPARISON_MINUTES if with_closes else stream.REFERENCE_MINUTES[-1]
    deadline = opened + minutes * stream.MINUTE + stream.DELAY + stream.CAPTURE_GRACE
    capture, receipts = inspect_stream(root, session, as_of, deadline, opening_minutes=minutes)
    checkpoints = {}
    poll = "after_first_minute_delay"
    for length, (event_stop, cutoff) in clocks.items():
        row = {
            "reference_event_cutoff_utc": event_stop.isoformat(),
            "delayed_receipt_cutoff_utc": cutoff.isoformat(),
            "poll": poll,
        }
        checkpoints[str(length)] = row
        if cutoff > as_of:
            row["status"] = "pending"
            continue
        evidence, symbols = inspect_auction(root, session, poll, cutoff, as_of)
        row["auction"] = evidence
        if evidence["status"] != "verified" or capture["status"] != "verified_capture":
            row["status"] = "identity_unverified"
            continue
        row["status"] = "compared"
        coverage = capture["reference_receipt_checkpoints"][str(length)]["symbols"]
        row["symbols"] = {
            symbol: {
                "trade_receipt_coverage": coverage[symbol],
                "auction_trade_identity": match_identity(
                    receipts[symbol],
                    symbol,
                    opened,
                    event_stop,
                    cutoff,
                    result["opening_trade_terms"],
                ),
            }
            for symbol, result in symbols.items()
        }
    return {
        "scope": "opening_vwap_reference_and_close_receipts"
        if with_closes
        else "opening_vwap_reference_input_receipts_only",
        "session_date_et": session.isoformat(),
        "as_of_utc": as_of.isoformat(),
        "auction_feed": "sip",
        "trade_feed": stream.FEED,
        "stream_capture": capture,
        "checkpoints": checkpoints,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--as-of", type=parse_utc)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--reference-clocks", action="store_true")
    mode.add_argument("--comparison-clocks", action="store_true")
    args = parser.parse_args()
    now = datetime.now(UTC)
    as_of = args.as_of or now
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir() or as_of > now:
            raise ValueError("Expected an existing archive and a cutoff no later than now")
        if args.reference_clocks or args.comparison_clocks:
            report = audit_reference_clocks(
                root, args.session, as_of, with_closes=args.comparison_clocks
            )
        else:
            report = audit(root, args.session, as_of)
        if args.retain:
            available = datetime.now(UTC)
            if available < now:
                raise ValueError("Local clock regressed during the opening auction audit")
            report["audit_available_at_utc"] = available.isoformat()
            archive = root / ARCHIVE
            if args.comparison_clocks:
                archive /= f"comparison-{stream.COMPARISON_MINUTES}m"
            elif args.reference_clocks:
                archive /= f"reference-{stream.REFERENCE_MINUTES[-1]}m"
            path = archive / args.session.isoformat() / f"{available:%Y%m%dT%H%M%S%fZ}.json"
            if _check(path, collection=True) != path:
                raise ValueError("Symlink in opening auction timeline archive")
            publish(path, report)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
