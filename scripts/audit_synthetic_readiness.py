"""Reproduce one offline readiness decision or a run's committed decision history."""

import argparse
import json
import sqlite3
from pathlib import Path

from pydantic import TypeAdapter

from buddycore.halt import HaltJournal, ReadinessAudit
from tradingbuddy.data.access import _check
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal
from tradingbuddy.research.synthetic_resume_readiness import verify_synthetic_resume_sources
from tradingbuddy.research.synthetic_session_control import verify_synthetic_session_sources


def _source_status(attempts, journal, orders):
    if orders is None and all(attempt.source_evidence is None for attempt in attempts):
        return None
    verified = []
    for attempt in attempts:
        evidence = attempt.source_evidence
        if evidence is None:
            verified.append(False)
            continue
        kind = evidence.get("kind")
        try:
            if kind in ("synthetic_resume_v1", "synthetic_entry_v1"):
                if orders is None:
                    return "order_journal_required"
                verified.append(
                    verify_synthetic_resume_sources(attempt, orders, halt_journal=journal)
                )
            elif kind in ("synthetic_session_v1", "synthetic_scheduled_shutdown_v1"):
                verified.append(verify_synthetic_session_sources(attempt, journal))
            else:
                raise ValueError("Unrecognized readiness source evidence")
        except (OSError, TypeError, ValueError, sqlite3.Error) as error:
            raise ValueError(
                f"Readiness sources at sequence {attempt.sequence}: {error}"
            ) from error
    return "verified" if verified and all(verified) else "incomplete_inputs"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--halt-journal", type=Path, required=True)
    parser.add_argument("--order-journal", type=Path, help="Verify retained restart evidence")
    parser.add_argument("--run-id", required=True)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--decision-id", help="Entry ID or shutdown:<shutdown ID>")
    scope.add_argument("--all-decisions", action="store_true", help="Audit the whole committed run")
    args = parser.parse_args()

    report = {"run_id": args.run_id, "decision_id": args.decision_id, "attempts": []}
    if args.all_decisions:
        report["scope"] = "run"
    try:
        journal = HaltJournal(_check(args.halt_journal, collection=True), args.run_id)
        attempts = journal.audit(args.decision_id)
        report["attempts"] = TypeAdapter(tuple[ReadinessAudit, ...]).dump_python(
            attempts, mode="json"
        )
        orders = None
        if args.order_journal is not None:
            orders = SyntheticOrderJournal(args.order_journal, args.run_id)
            if orders.path == journal.path:
                raise ValueError("Readiness source verification requires a separate order journal")
        source_status = _source_status(attempts, journal, orders)
        if source_status is not None:
            report["source_status"] = source_status
    except (OSError, ValueError, TypeError, sqlite3.Error) as error:
        status = "unverifiable"
        report["detail"] = str(error)
    else:
        if not attempts:
            status = "no_decisions" if args.all_decisions else "decision_not_found"
        elif any(
            (attempt.inputs is None and attempt.shutdown_source_evidence is None)
            or not attempt.preceding_inputs_complete
            for attempt in attempts
        ) or source_status in {"incomplete_inputs", "order_journal_required"}:
            status = "incomplete_inputs"
        else:
            status = "verified"
    print(json.dumps({**report, "status": status}, sort_keys=True))
    return 0 if status == "verified" else 3


if __name__ == "__main__":
    raise SystemExit(main())
