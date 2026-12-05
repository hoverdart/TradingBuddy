"""Reproduce an offline readiness decision from the committed halt journal."""

import argparse
import json
import sqlite3
from pathlib import Path

from pydantic import TypeAdapter

from buddycore.halt import HaltJournal, ReadinessAudit
from tradingbuddy.data.access import _check


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--halt-journal", type=Path, required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--decision-id", required=True)
    args = parser.parse_args()

    report = {"run_id": args.run_id, "decision_id": args.decision_id, "attempts": []}
    try:
        journal = HaltJournal(_check(args.halt_journal, collection=True), args.run_id)
        attempts = journal.audit(args.decision_id)
        report["attempts"] = TypeAdapter(tuple[ReadinessAudit, ...]).dump_python(
            attempts, mode="json"
        )
    except (OSError, ValueError, TypeError, sqlite3.Error) as error:
        status = "unverifiable"
        report["detail"] = str(error)
    else:
        if not attempts:
            status = "decision_not_found"
        elif any(
            attempt.inputs is None or not attempt.preceding_inputs_complete for attempt in attempts
        ):
            status = "incomplete_inputs"
        else:
            status = "verified"
    print(json.dumps({**report, "status": status}, sort_keys=True))
    return 0 if status == "verified" else 3


if __name__ == "__main__":
    raise SystemExit(main())
