"""Inspect receipt-time states from a synthetic order journal."""

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from buddycore.contracts import MarketObservation
from tradingbuddy.data.access import _check
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order-journal", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--as-of", required=True, type=datetime.fromisoformat)
    parser.add_argument(
        "--quote-tape", type=Path, help="JSON Lines file of separate synthetic quote receipts"
    )
    args = parser.parse_args()
    try:
        journal = SyntheticOrderJournal(args.order_journal, args.run_id)
        if args.quote_tape is None:
            report = journal.timeline(args.as_of)
        else:
            with _check(args.quote_tape, collection=True).open() as stream:
                report = journal.timeline(
                    args.as_of,
                    quote_tape=(
                        MarketObservation.model_validate_json(line)
                        for line in stream
                        if line.strip()
                    ),
                )
    except (OSError, TypeError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
