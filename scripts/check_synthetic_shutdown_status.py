"""Show the latest local shutdown evidence from an offline rehearsal."""

import argparse
import json
import sqlite3
from dataclasses import asdict, replace
from pathlib import Path

from buddycore.halt import HaltJournal
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal
from tradingbuddy.research.synthetic_shutdown import (
    RECONCILED_STATES,
    latest_synthetic_shutdown_check,
    verify_shutdown_order_evidence,
)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--halt-journal", required=True, type=Path)
    parser.add_argument("--order-journal", type=Path)
    parser.add_argument("--receipt-directory", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--shutdown-id", required=True)
    args = parser.parse_args()
    try:
        report = latest_synthetic_shutdown_check(
            HaltJournal(args.halt_journal, args.run_id), args.shutdown_id, args.receipt_directory
        )
    except (OSError, TypeError, ValueError, sqlite3.Error) as error:
        report = None
        reasons = ["shutdown_receipt_unverifiable"]
        detail = str(error)
    else:
        reasons = ["shutdown_receipt_missing"]
        detail = None

    if report is not None and report.state in RECONCILED_STATES:
        failure = None
        try:
            if args.order_journal is None:
                raise ValueError("The order journal is required to verify the account receipt")
            subsequent = verify_shutdown_order_evidence(
                report,
                SyntheticOrderJournal(args.order_journal, args.run_id),
                args.receipt_directory,
            )
        except (OSError, TypeError, ValueError, sqlite3.Error) as error:
            detail = str(error)
            failure = "shutdown_order_evidence_unverifiable"
        else:
            if subsequent.conflict is not None:
                detail = (
                    "A conflicting order receipt was recorded at "
                    f"{subsequent.conflict.available_at_utc.isoformat()}"
                )
                failure = "order_receipt_conflict"
            elif report.state == "confirmed_flat" and subsequent.newest_receipt_at is not None:
                detail = (
                    "Newest committed order receipt was available at "
                    f"{subsequent.newest_receipt_at.isoformat()}"
                )
                failure = "order_receipts_after_shutdown_check"
        if failure is not None:
            report = replace(
                report,
                state="account_unverified",
                reasons=(failure,),
                held_shares=None,
                open_order_count=None,
            )

    payload = (
        asdict(report)
        if report is not None
        else {
            "run_id": args.run_id,
            "shutdown_id": args.shutdown_id,
            "state": "shutdown_unverified",
            "reasons": reasons,
            "held_shares": None,
            "open_order_count": None,
        }
    )
    if detail is not None:
        payload["detail"] = detail
    payload["operator_attention_required"] = payload["state"] != "confirmed_flat"
    print(json.dumps(payload, default=str, sort_keys=True))
    return 3 if payload["operator_attention_required"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
