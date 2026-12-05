"""Summarize the archived candidate inputs on the shared 10 a.m. Eastern cutoff."""

from functools import partial

import observe_cboe_term_closes as cboe
import observe_opening_funding_rates as funding
import observe_opening_treasury_curve as treasury
from probe_sector_quote_clock import checked_path
from public_http_receipt import stamp

UNREADABLE = (OSError, KeyError, TypeError, ValueError, RuntimeError, OverflowError)


def source_status(check, day, cutoff, checked_at, *, ready_field, timely_clock, late_clock):
    try:
        evidence = check()
        if (
            evidence["opening_session_et"] != day.isoformat()
            or stamp(evidence["opening_cutoff_utc"]) != cutoff
        ):
            raise ValueError("Archived candidate reports a different opening or cutoff")
        ready = evidence[ready_field]
        clock = evidence[timely_clock if ready else late_clock]
        available = stamp(clock) if clock is not None else None
        if (ready and available is None) or (
            available is not None and (available > checked_at or (available <= cutoff) != ready)
        ):
            raise ValueError(
                "Archived candidate result disagrees with its local availability clock"
            )
    except UNREADABLE as error:
        return {"status": "unverified", "reason": str(error)}

    if ready:
        status = "verified_by_cutoff"
    elif available is not None:
        status = "observed_late"
    elif checked_at < cutoff:
        status = "pending"
    else:
        status = "missing_at_cutoff"
    return {"status": status, "pair_available_at_utc": clock, "evidence": evidence}


def opening_context_status(root, session, checked_at):
    cutoff = treasury.opening_cutoff(session)

    def session_folder(archive):
        return checked_path(root / archive / session.isoformat())

    summarize = partial(source_status, day=session, cutoff=cutoff, checked_at=checked_at)
    return {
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
            lambda: funding.audit(checked_path(root / funding.ARCHIVE), checked_at),
            ready_field="expected_pair_visible_by_cutoff",
            timely_clock="expected_pair_available_at_utc",
            late_clock="first_late_pair_at_utc",
        )
        if session == funding.SESSION
        else {"status": "not_scheduled"},
    }
