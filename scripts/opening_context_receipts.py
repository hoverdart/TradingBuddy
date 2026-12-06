"""Summarize the archived candidate inputs on the shared 10 a.m. Eastern cutoff."""

import json
from datetime import UTC, date, datetime
from functools import partial
from hashlib import sha256

import check_opening_h8_bank_credit as h8
import observe_cboe_term_closes as cboe
import observe_opening_cftc_positioning as cftc
import observe_opening_dealer_fails as dealer_fails
import observe_opening_funding_rates as funding
import observe_opening_h41_liquidity as h41
import observe_opening_nfci_risk as nfci
import observe_opening_standing_repo as standing_repo
import observe_opening_treasury_auction as treasury_auction
import observe_opening_treasury_curve as treasury
from probe_sector_quote_clock import checked_path
from public_http_receipt import stamp

UNREADABLE = (OSError, KeyError, TypeError, ValueError, RuntimeError, OverflowError)
# Earlier retained reports replay the candidate scope active at their check time.
JOINT_SCHEDULE_START = datetime(2026, 12, 5, 11, 35, tzinfo=UTC)
H41_SCHEDULE_START = datetime(2026, 12, 5, 12, tzinfo=UTC)
H8_SCHEDULE_START = datetime(2026, 12, 5, 12, 37, tzinfo=UTC)
TREASURY_AUCTION_SCHEDULE_START = datetime(2026, 12, 5, 13, 5, tzinfo=UTC)
DEALER_FAILS_SCHEDULE_START = datetime(2026, 12, 5, 13, 19, tzinfo=UTC)
STANDING_REPO_SCHEDULE_START = datetime(2026, 12, 5, 13, 36, tzinfo=UTC)
CFTC_SCHEDULE_START = datetime(2026, 12, 5, 13, 54, tzinfo=UTC)


def availability_status(ready, clock, cutoff, checked_at):
    available = stamp(clock) if clock is not None else None
    if (ready and available is None) or (
        available is not None and (available > checked_at or (available <= cutoff) != ready)
    ):
        raise ValueError("Archived candidate result disagrees with its local availability clock")
    if ready:
        return "verified_by_cutoff"
    if available is not None:
        return "observed_late"
    return "pending" if checked_at < cutoff else "missing_at_cutoff"


def verify_cutoff(evidence, day, cutoff):
    if (
        evidence["opening_session_et"] != day.isoformat()
        or stamp(evidence["opening_cutoff_utc"]) != cutoff
    ):
        raise ValueError("Archived candidate reports a different opening or cutoff")


def source_status(check, day, cutoff, checked_at, *, ready_field, timely_clock, late_clock):
    try:
        evidence = check()
        verify_cutoff(evidence, day, cutoff)
        ready = evidence[ready_field]
        clock = evidence[timely_clock if ready else late_clock]
        status = availability_status(ready, clock, cutoff, checked_at)
    except UNREADABLE as error:
        return {"status": "unverified", "reason": str(error)}
    return {"status": status, "pair_available_at_utc": clock, "evidence": evidence}


def weekly_risk_status(root, session, cutoff, checked_at):
    try:
        evidence = nfci.audit(checked_path(root / nfci.ARCHIVE), checked_at)
        verify_cutoff(evidence, session, cutoff)
        statuses = {
            source: availability_status(
                row["expected_week_visible_by_cutoff"],
                row["first_expected_week_at_utc"],
                cutoff,
                checked_at,
            )
            for source, row in evidence["sources"].items()
        }
        publisher = statuses["chicago_fed"]
    except UNREADABLE as error:
        return {"status": "unverified", "reason": str(error)}
    return {"status": publisher, "source_statuses": statuses, "evidence": evidence}


def reported_source_status(check, session, cutoff):
    try:
        evidence = check()
        verify_cutoff(evidence, session, cutoff)
    except UNREADABLE as error:
        return {"status": "unverified", "reason": str(error)}
    return {"status": evidence["status"], "evidence": evidence}


def joint_cutoff_coverage(context, cutoff, checked_at):
    pairs = ("cboe_vix9d_vix", "treasury_curve", "nyfed_sofr_effr")
    required = (*pairs, "nfci_risk")
    missing = [source for source in required if context[source]["status"] != "verified_by_cutoff"]
    available = None
    if any(context[source]["status"] == "unverified" for source in missing):
        status = "unverified"
    elif missing:
        status = "pending" if checked_at < cutoff else "incomplete_at_cutoff"
    else:
        publisher = context["nfci_risk"]["evidence"]["sources"]["chicago_fed"]
        available = max(
            *(stamp(context[source]["pair_available_at_utc"]) for source in pairs),
            stamp(publisher["first_expected_week_at_utc"]),
        ).isoformat()
        status = "verified_by_cutoff"
    return {
        "status": status,
        "available_at_utc": available,
        "sources_without_verified_cutoff_receipts": missing,
    }


def opening_context_status(root, session, checked_at):
    cutoff = treasury.opening_cutoff(session)
    joint_scheduled = session == funding.JOINT.session and checked_at >= JOINT_SCHEDULE_START
    funding_pilot = funding.PILOTS.get(session)

    def session_folder(archive):
        return checked_path(root / archive / session.isoformat())

    summarize = partial(source_status, day=session, cutoff=cutoff, checked_at=checked_at)
    report = {
        "cutoff_at_utc": cutoff.isoformat(),
        "cboe_vix9d_vix": summarize(
            lambda: cboe.audit(session_folder(cboe.ARCHIVE), session, checked_at),
            ready_field="pair_available_by_cutoff",
            timely_clock="pair_available_at_utc",
            late_clock="first_late_pair_at_utc",
        ),
        "treasury_curve": summarize(
            lambda: treasury.audit(
                session_folder(treasury.ARCHIVE),
                session,
                treasury.previous_sessions()[session],
                checked_at,
            ),
            ready_field="expected_pair_visible_by_cutoff",
            timely_clock="first_verified_pair_at_utc",
            late_clock="first_verified_pair_at_utc",
        ),
        "nyfed_sofr_effr": summarize(
            lambda: funding.audit(
                checked_path(root / funding_pilot.archive), checked_at, funding_pilot
            ),
            ready_field="expected_pair_visible_by_cutoff",
            timely_clock="expected_pair_available_at_utc",
            late_clock="first_late_pair_at_utc",
        )
        if session == funding.DEFAULT.session or joint_scheduled
        else {"status": "not_scheduled"},
    }
    if session == nfci.OPENING:
        report["nfci_risk"] = weekly_risk_status(root, session, cutoff, checked_at)
    if joint_scheduled:
        report["joint_cutoff_coverage"] = joint_cutoff_coverage(report, cutoff, checked_at)
    if session == h41.OPENING and checked_at >= H41_SCHEDULE_START:
        report["h41_liquidity"] = summarize(
            lambda: h41.audit(checked_path(root / h41.ARCHIVE), checked_at),
            ready_field="expected_pair_visible_by_cutoff",
            timely_clock="first_verified_pair_at_utc",
            late_clock="first_verified_pair_at_utc",
        )
    if session in h8.SESSIONS and checked_at >= H8_SCHEDULE_START:
        report["h8_bank_credit"] = summarize(
            lambda: h8.audit(root, session, checked_at),
            ready_field="both_weeks_verified_by_cutoff",
            timely_clock="first_verified_pair_at_utc",
            late_clock="first_verified_pair_at_utc",
        )
    if session == treasury_auction.OPENING and checked_at >= TREASURY_AUCTION_SCHEDULE_START:
        report["nominal_treasury_auction"] = summarize(
            lambda: treasury_auction.audit(
                checked_path(root / treasury_auction.PROSPECTIVE), checked_at
            ),
            ready_field="pair_available_by_cutoff",
            timely_clock="first_verified_pair_at_utc",
            late_clock="first_verified_pair_at_utc",
        )
    if session in dealer_fails.REFERENCES and checked_at >= DEALER_FAILS_SCHEDULE_START:
        report["treasury_settlement_fails"] = summarize(
            lambda: dealer_fails.audit(root, session, checked_at),
            ready_field="pair_available_by_cutoff",
            timely_clock="first_verified_pair_at_utc",
            late_clock="first_verified_pair_at_utc",
        )
    if session == standing_repo.OPENING and checked_at >= STANDING_REPO_SCHEDULE_START:
        report["nyfed_morning_standing_repo"] = reported_source_status(
            lambda: standing_repo.audit(root, session, checked_at), session, cutoff
        )
    if session == cftc.OPENING and checked_at >= CFTC_SCHEDULE_START:
        report["cftc_equity_futures_positioning"] = reported_source_status(
            lambda: cftc.audit(cftc.baseline_path(root), checked_at), session, cutoff
        )
    return report


def read_saved_report(path, now, sessions):
    raw = checked_path(path.expanduser().absolute()).read_bytes()
    receipt = json.loads(raw)
    if receipt["scope"] != "scheduled_opening_research_input_receipts":
        raise ValueError("Expected a retained opening research report")
    if "available_at_utc" not in receipt:
        raise ValueError("Expected a retained report with a publication clock")
    checked = stamp(receipt["checked_at_utc"])
    available = stamp(receipt["available_at_utc"])
    if not checked <= available <= now:
        raise ValueError("Retained opening research report has inconsistent local clocks")

    by_session = {}
    for row in receipt["sessions"]:
        session = date.fromisoformat(row["session_date_et"])
        if session not in sessions or session in by_session:
            raise ValueError("Unexpected or duplicate session in retained opening research report")
        by_session[session] = row
    if not by_session:
        raise ValueError("The retained opening research report has no sessions")
    include_connections = receipt.get("include_quote_connections", False)
    if "include_quote_connections" in receipt and include_connections is not True:
        raise ValueError("Unexpected quote connection scope in retained opening research report")
    include_wick_inputs = receipt.get("include_wick_inputs", False)
    if "include_wick_inputs" in receipt and include_wick_inputs is not True:
        raise ValueError("Unexpected wick input scope in retained opening research report")
    include_h1_reconciliation = receipt.get("include_h1_reconciliation", False)
    if "include_h1_reconciliation" in receipt and include_h1_reconciliation is not True:
        raise ValueError("Unexpected H1 reconciliation scope in retained opening research report")
    include_h1_inputs = receipt.get("include_h1_inputs", False)
    if "include_h1_inputs" in receipt and include_h1_inputs is not True:
        raise ValueError("Unexpected H1 bar input scope in retained opening research report")
    include_h1_quote_handoff = receipt.get("include_h1_quote_handoff", False)
    if "include_h1_quote_handoff" in receipt and (
        include_h1_quote_handoff is not True or not include_h1_inputs
    ):
        raise ValueError("Unexpected H1 quote handoff scope in retained opening research report")
    include_h1_quote_visibility = receipt.get("include_h1_quote_visibility", False)
    if "include_h1_quote_visibility" in receipt and include_h1_quote_visibility is not True:
        raise ValueError("Unexpected H1 quote visibility scope in retained opening research report")
    include_h1_paper_account = receipt.get("include_h1_paper_account", False)
    if "include_h1_paper_account" in receipt and include_h1_paper_account is not True:
        raise ValueError("Unexpected H1 paper account scope in retained opening research report")
    include_h1_readout = receipt.get("include_h1_readout", False)
    if "include_h1_readout" in receipt and (
        include_h1_readout is not True
        or not all(
            (
                include_h1_inputs,
                include_h1_reconciliation,
                include_h1_quote_visibility,
                include_h1_paper_account,
            )
        )
    ):
        raise ValueError("Unexpected H1 readout scope in retained opening research report")
    return by_session, {
        "receipt_sha256": sha256(raw).hexdigest(),
        "checked_at_utc": checked.isoformat(),
        "available_at_utc": available.isoformat(),
        **({"include_quote_connections": True} if include_connections else {}),
        **({"include_wick_inputs": True} if include_wick_inputs else {}),
        **({"include_h1_reconciliation": True} if include_h1_reconciliation else {}),
        **({"include_h1_inputs": True} if include_h1_inputs else {}),
        **({"include_h1_quote_handoff": True} if include_h1_quote_handoff else {}),
        **({"include_h1_quote_visibility": True} if include_h1_quote_visibility else {}),
        **({"include_h1_paper_account": True} if include_h1_paper_account else {}),
        **({"include_h1_readout": True} if include_h1_readout else {}),
    }


def verify_saved_context(path, root, now, sessions):
    by_session, metadata = read_saved_report(path, now, sessions)
    checked = stamp(metadata["checked_at_utc"])
    verified = {}
    for session, row in by_session.items():
        saved_context = row.get("opening_context")
        if saved_context is None:
            raise ValueError("The retained report has no candidate context to verify")
        replayed_context = opening_context_status(root, session, checked)
        if saved_context != replayed_context:
            absent = object()
            changed = sorted(
                key
                for key in saved_context.keys() | replayed_context.keys()
                if saved_context.get(key, absent) != replayed_context.get(key, absent)
            )
            raise ValueError(
                f"Candidate context does not reproduce for {session}: {', '.join(changed)}"
            )
        verified[session.isoformat()] = {
            name: entry["status"]
            for name, entry in replayed_context.items()
            if name != "cutoff_at_utc"
        }
    return {
        "scope": "verified_opening_context_receipt",
        **metadata,
        "verified_context_status": verified,
    }
