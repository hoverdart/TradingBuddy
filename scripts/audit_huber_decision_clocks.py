"""Compare the clocks on the archived SIP inputs for each Huber decision."""

import argparse
import json
from collections import Counter
from datetime import date
from itertools import pairwise
from pathlib import Path

import audit_huber_input_coverage as inputs
import check_forward_health as health
import observe_forward_snapshot_availability as observations
from audit_forward_retrieval_cutoffs import checked
from opening_receipt_publication import publish_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/huber-decision-clocks-v1")


def input_evidence(day, role, snapshot, local, symbol, decision):
    status = snapshot["status"]
    result = {
        "source_session_et": day,
        "snapshot_status": status,
        "ready_under_bar_end_assumption": False,
        "http_terminal_status": "unobserved",
        "local_verification_status": "unobserved",
    }
    if status != "verified":
        if "reason" in snapshot:
            result["reason"] = snapshot["reason"]
        return result

    ready = (
        snapshot["opening_minutes_ready"] == inputs.OPENING_MINUTES
        if role == "opening"
        else snapshot["closing_minute_ready"]
    )
    digest = snapshot["manifest_sha256"]
    terminal = stamp(snapshot["terminal_page_received_at_utc"])
    result.update(
        ready_under_bar_end_assumption=ready,
        manifest_sha256=digest,
        selection_sha256=snapshot["selection_sha256"],
        terminal_http_page_received_at_utc=terminal.isoformat(),
        http_terminal_status="by_decision" if terminal <= decision else "after_decision",
    )
    if "error" in local:
        return {
            **result,
            "local_verification_status": "invalid_observation",
            "local_verification_error": local["error"],
        }
    versions = local["verified_snapshot_versions"]["bars"]
    match = versions.get(symbol, {}).get(digest)
    if match is None:
        return result

    available = stamp(match["first_verification_available_at_utc"])
    source = local["observations"][match["observation"]]
    if stamp(match["terminal_page_received_at_utc"]) != terminal or available < terminal:
        return {
            **result,
            "local_verification_status": "invalid_observation",
            "local_verification_error": "Local observation disagrees with the HTTP receipt clock",
        }
    return {
        **result,
        "local_verification_status": "by_decision" if available <= decision else "after_decision",
        "first_retained_local_verification_at_utc": available.isoformat(),
        "local_observation_sha256": source["observation_sha256"],
    }


def source_session(root, day, timing, cutoff):
    bars = {
        symbol: inputs.snapshot_requirements(root, day, symbol, timing, cutoff)
        for symbol in inputs.SYMBOLS
    }
    try:
        verification = observations.audit(root, date.fromisoformat(day), cutoff)
    except inputs.UNREADABLE as error:
        verification = {"error": str(error)}
    return bars, verification


def clock_status(pairs):
    rows = [row for symbols in pairs.values() for row in symbols.values()]
    return {
        "required_inputs": len(rows),
        "ready_under_bar_end_assumption": sum(
            row["ready_under_bar_end_assumption"] for row in rows
        ),
        "ready_with_terminal_http_receipt_by_decision": sum(
            row["ready_under_bar_end_assumption"] and row["http_terminal_status"] == "by_decision"
            for row in rows
        ),
        "ready_with_local_verification_by_decision": sum(
            row["ready_under_bar_end_assumption"]
            and row["local_verification_status"] == "by_decision"
            for row in rows
        ),
    }


def audit(root, repo, cutoff):
    calendar = inputs.registered_calendar(repo)
    cache, reports = {}, {}

    def evidence(session, timing, role, decision):
        day = session.date().isoformat()
        if day not in cache:
            cache[day] = source_session(root, day, timing, cutoff)
        snapshots, receipts = cache[day]
        return {
            symbol: input_evidence(day, role, snapshot, receipts, symbol, decision)
            for symbol, snapshot in snapshots.items()
        }

    for (prior, prior_timing), (session, timing) in pairwise(calendar.iterrows()):
        decision = timing.open + inputs.OPENING_MINUTES * inputs.MINUTE
        if decision > cutoff:
            break
        if timing.close - timing.open != inputs.REGULAR_MINUTES * inputs.MINUTE:
            continue
        pairs = {
            "prior_close": evidence(prior, prior_timing, "prior_close", decision),
            "opening": evidence(session, timing, "opening", decision),
        }
        reports[session.date().isoformat()] = {
            "decision_cutoff_utc": decision.isoformat(),
            "inputs": pairs,
            "clocks": clock_status(pairs),
        }
    totals = Counter(clock_status({}))
    for row in reports.values():
        for name, count in row["clocks"].items():
            totals[name] += count
    return {
        "scope": "registered_huber_decision_input_clocks",
        "registration": inputs.REGISTRATION,
        "as_of_utc": cutoff.isoformat(),
        "original_market_receipt_evidence": "unobserved_in_http_archive",
        "decisions_due": len(reports),
        "input_totals": dict(totals),
        "sessions": reports,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=health.DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    now = now_utc()
    cutoff = args.as_of or now
    if cutoff > now or (args.retain and args.as_of is not None):
        parser.error("Use a past audit cutoff, or retain a check at its current observation time")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive root")
        result = audit(root, Path(__file__).resolve().parents[1], cutoff)
        if args.retain:
            path = checked(root / ARCHIVE / f"{cutoff:%Y%m%dT%H%M%S%fZ}.json")
            publish_timed_report(path, result)
    except inputs.UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
