"""Audit receipt availability for the opening-to-late-day SPY research marks."""

import argparse
import json
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import c3_opening_trade_counts as trade_counts
import check_c3_action_receipts as actions
import check_opening_research_receipts as opening_research
import observe_employment_entry_quotes as entry_quote
import observe_sector_closes as issuer_close
import pandas as pd
import verify_alpaca_stream as stream
from check_forward_coverage import DEFAULT_ROOT
from probe_alpaca_stream import FEED, MINUTE, MODEL_MINUTES, RESEARCH_MINUTES, opening_bounds

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = actions.ARCHIVE
SYMBOL = "SPY"
HALF_HOUR = 30 * MINUTE
NEW_YORK = ZoneInfo("America/New_York")


def market_sessions(session):
    sessions = list(schedule(str(session - timedelta(days=14)), str(session)).itertuples())
    if len(sessions) < 2 or sessions[-1].Index.date() != session:
        raise ValueError("Expected two successive XNYS sessions")
    return sessions[-2:]


def current_close(versions, market, as_of):
    label = market.Index.date().isoformat()
    timing = {"session_date_et": label, "scheduled_close_utc": market.close.isoformat()}
    if as_of < market.close:
        return {**timing, "status": "pending"}
    visible = [
        row
        for row in versions.get(label, {}).get(SYMBOL, ())
        if market.close <= stream.parse_utc(row["available_at_utc"]) <= as_of
    ]
    if not visible:
        return {**timing, "status": "not_observed"}
    latest = visible[-1]
    return {
        **timing,
        "status": "observed",
        "available_at_utc": latest["available_at_utc"],
        "source_sha256": latest["source_sha256"],
    }


def opening_bar_mark(root, session, cutoff, as_of):
    result = {"feed": FEED, "bar_end_utc": cutoff.isoformat()}
    if as_of < cutoff:
        return {**result, "status": "pending"}
    minutes = RESEARCH_MINUTES if session == opening_research.EXTENDED_SESSION else MODEL_MINUTES
    attempt, manifest, blocker = opening_research.opening_capture(root, session, as_of, minutes)
    if blocker:
        return {**result, "status": "not_observed", "reason": blocker}
    try:
        receipt = stream.safe_read(attempt / "verification.json")
    except FileNotFoundError:
        return {**result, "status": "not_observed", "reason": "verification_not_observed"}
    opened, deadline = opening_bounds(session, minutes=minutes)
    report, observations = stream.read_attempt(attempt, session, opened, deadline, minutes=minutes)
    if report != json.loads(receipt) or report["manifest_sha256"] != sha256(manifest).hexdigest():
        raise ValueError("IEX opening mark source disagrees with its retained verification")
    bars = [row for row in observations if row.symbol == SYMBOL and row.bar.end == cutoff]
    result["verification_sha256"] = sha256(receipt).hexdigest()
    if report["status"] != "verified" or len(bars) != 1:
        return {**result, "status": "unverified", "capture_status": report["status"]}
    (bar,) = bars
    return {
        **result,
        "status": "observed" if bar.available_at <= cutoff else "late",
        "source_frame_sha256": bar.vendor_response_hash,
        "available_at_utc": bar.available_at.isoformat(),
        "trade_count_evidence": trade_counts.audit(
            attempt, session, opened, cutoff, deadline, SYMBOL, report
        ),
    }


def quote_mark(path, session, cutoff, as_of, role):
    timing = {"feed": entry_quote.FEED, "cutoff_utc": cutoff.isoformat()}
    if as_of < cutoff:
        return {**timing, "status": "pending"}
    try:
        result = entry_quote.replay(
            path, session, available_by=as_of, cutoff=cutoff, session_role=role
        )
    except FileNotFoundError:
        result = None
    if result is None:
        return {**timing, "status": "not_observed"}
    quote = result["symbols"][SYMBOL]
    received = pd.Timestamp(result["response_received_at_utc"])
    event_at = quote.get("event_at_utc")
    event = pd.Timestamp(event_at) if event_at is not None else None
    cutoff_ns = pd.Timestamp(cutoff).value
    return {
        **timing,
        "status": quote["status"],
        "response_received_at_utc": result["response_received_at_utc"],
        "response_margin_to_cutoff_ns": cutoff_ns - received.value,
        "quote_event_at_utc": event_at,
        "quote_age_at_receipt_ns": received.value - event.value if event is not None else None,
        "quote_age_at_cutoff_ns": cutoff_ns - event.value if event is not None else None,
        "receipt_sha256": result["receipt_sha256"],
    }


def late_path(root, session):
    return opening_research.checked_path(root / ARCHIVE / session.isoformat() / "late-quote.json")


def closing_auction_clock(market, as_of):
    """Report reference clock boundaries from the December 4, 2026 documentation review."""
    close = market.close.tz_convert(NEW_YORK)
    report = {
        "scheduled_arca_close_utc": market.close.isoformat(),
        "scheduled_arca_freeze_utc": (market.close - MINUTE).isoformat(),
        "alpaca_documented_cls_boundary_utc": None,
        "alpaca_boundary_at_audit_as_of": "nonstandard_session_unresolved",
    }
    if close.time() != time(16) or market.open.tz_convert(NEW_YORK).time() != time(9, 30):
        return report

    boundary = datetime.combine(close.date(), time(15, 50), tzinfo=NEW_YORK).astimezone(UTC)
    if as_of < boundary:
        state = "before_boundary"
    elif as_of == boundary:
        state = "boundary_inclusivity_unresolved"
    else:
        state = "after_boundary"
    return {
        **report,
        "alpaca_documented_cls_boundary_utc": boundary.isoformat(),
        "alpaca_boundary_at_audit_as_of": state,
    }


def audit(root, session, as_of):
    previous, current = market_sessions(session)
    morning = current.open + HALF_HOUR
    late = current.close - HALF_HOUR
    versions = issuer_close.audit(
        opening_research.checked_path(root / issuer_close.SPY_ARCHIVE), as_of, symbols=(SYMBOL,)
    )["versions"]
    existing = root / entry_quote.ARCHIVE / session.isoformat() / "capture.json"
    return {
        "scope": "c3_spy_price_mark_receipts_only",
        "session_date_et": session.isoformat(),
        "evidence_as_of_utc": as_of.isoformat(),
        "prior_official_close_by_opening_mark": current_close(
            versions, previous, min(morning, as_of)
        ),
        "opening_end_iex_bar": opening_bar_mark(root, session, morning, as_of),
        "opening_end_iex_quote": quote_mark(existing, session, morning, as_of, "c3_opening_mark"),
        "late_window_iex_quote": quote_mark(
            late_path(root, session), session, late, as_of, "c3_late_mark"
        ),
        "closing_auction_reference_clock": closing_auction_clock(current, as_of),
        "current_official_close": current_close(versions, current, as_of),
        "corporate_action_check": actions.audit(
            root, previous.Index.date(), session, morning, as_of
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("audit", "capture-late", "capture-actions"))
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    if args.retain and args.mode != "audit":
        parser.error("--retain applies to audit mode")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing receipt archive")
        if args.mode == "capture-actions":
            market_sessions(args.session)
            result = actions.capture(root, args.session)
        elif args.mode == "capture-late":
            _, current = market_sessions(args.session)
            if current.close - current.open != timedelta(hours=6, minutes=30):
                raise ValueError(
                    "The late receipt observation requires a regular-length XNYS session"
                )
            path = late_path(root, args.session)
            cutoff = current.close - HALF_HOUR
            if not path.exists():
                entry_quote.capture(path, args.session, cutoff=cutoff)
            result = entry_quote.replay(
                path,
                args.session,
                cutoff=cutoff,
                available_by=datetime.now(UTC),
                session_role="c3_late_mark",
            )
            if result is None:
                raise ValueError("Late quote receipt is dated after the capture clock")
        else:
            now = datetime.now(UTC)
            result = audit(root, args.session, now)
            if args.retain:
                destination = (
                    root / ARCHIVE / args.session.isoformat() / f"{now:%Y%m%dT%H%M%S%fZ}.json"
                )
                publish(opening_research.checked_path(destination), result)
    except (*entry_quote.UNREADABLE, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
