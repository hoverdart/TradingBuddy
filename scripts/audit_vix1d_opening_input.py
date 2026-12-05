"""Audit a normalized VIX1D receipt tape at the existing 10:00 Eastern cutoff."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

from tradingbuddy.data.access import _check
from tradingbuddy.research.vix1d_opening_input import Vix1dReceipt, opening_vix1d_input


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--receipts", required=True, type=Path, help="Vix1dReceipt JSON Lines file")
    parser.add_argument("--max-age-ms", type=int, help="Explicit maximum age for the candidate")
    args = parser.parse_args()
    try:
        path = _check(args.receipts, collection=True)
        limit = None if args.max_age_ms is None else timedelta(milliseconds=args.max_age_ms)
        with path.open("rb") as tape:
            receipts = (Vix1dReceipt.model_validate_json(line) for line in tape if line.strip())
            report = opening_vix1d_input(args.session, receipts, max_event_age=limit)
    except (OverflowError, OSError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
