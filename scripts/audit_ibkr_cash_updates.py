"""Audit a retained Interactive Brokers account callback stream without connecting to TWS."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from public_http_receipt import stamp

from tradingbuddy.data.access import _check
from tradingbuddy.research.ibkr_cash_evidence import (
    SECURITIES_KEY,
    TOTAL_KEY,
    examine_cash_updates,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--callbacks", required=True, type=Path, help="Local JSON Lines capture")
    parser.add_argument("--account-pin-file", required=True, type=Path, help="SHA-256 account pin")
    parser.add_argument("--max-cash-age-seconds", required=True, type=int)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument(
        "--balance-key", choices=(SECURITIES_KEY, TOTAL_KEY), default=SECURITIES_KEY
    )
    args = parser.parse_args()
    now = datetime.now(UTC)
    if args.as_of is not None and args.as_of > now:
        parser.error("The audit cutoff cannot be in the future")
    try:
        pin = _check(args.account_pin_file, collection=True).read_text().strip()
        with _check(args.callbacks, collection=True).open("rb") as lines:
            result = examine_cash_updates(
                lines,
                account_pin=pin,
                as_of=args.as_of or now,
                max_cash_age=timedelta(seconds=args.max_cash_age_seconds),
                balance_key=args.balance_key,
            )
    except (OSError, ValueError, KeyError, TypeError, AttributeError, OverflowError) as error:
        parser.exit(3, f"IBKR cash evidence could not be verified: {error}\n")
    print(json.dumps(result, sort_keys=True))
    return 0 if result["status"] == "current_balance_observed" else 3


if __name__ == "__main__":
    raise SystemExit(main())
