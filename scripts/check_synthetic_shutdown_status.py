"""Show the latest local shutdown evidence from an offline rehearsal."""

import argparse
import json
import sqlite3
from dataclasses import asdict
from pathlib import Path

from buddycore.halt import HaltJournal
from tradingbuddy.research.synthetic_shutdown import latest_synthetic_shutdown_check


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--halt-journal", required=True, type=Path)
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
