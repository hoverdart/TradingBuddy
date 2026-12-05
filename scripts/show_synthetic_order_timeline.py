"""Inspect receipt-time states from a synthetic order journal."""

import argparse
import json
import sqlite3
from datetime import datetime
from pathlib import Path

from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order-journal", required=True, type=Path)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--as-of", required=True, type=datetime.fromisoformat)
    args = parser.parse_args()
    try:
        journal = SyntheticOrderJournal(args.order_journal, args.run_id)
        report = journal.timeline(args.as_of)
    except (OSError, TypeError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
