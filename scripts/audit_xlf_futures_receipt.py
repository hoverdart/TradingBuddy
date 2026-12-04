"""Replay a private XLF futures quote receipt at 10:00 a.m. Eastern."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT
from observe_xlf_fx_quote import cutoff_for

from tradingbuddy.data.access import _check
from tradingbuddy.research.futures_quote_receipt import verify_futures_quote

ARCHIVE = Path("data/quarantine/xlf-futures-receipt-v1")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--contract", required=True)
    parser.add_argument("--max-quote-age-ms", required=True, type=int)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        cutoff = cutoff_for(args.session)
        if datetime.now(UTC) < cutoff:
            print(json.dumps({"cutoff_utc": cutoff.isoformat(), "status": "pending"}))
            return
        raw = safe_path(root / ARCHIVE / args.session.isoformat() / "capture.json").read_bytes()
        result = verify_futures_quote(
            raw,
            contract=args.contract,
            cutoff=cutoff,
            max_quote_age=timedelta(milliseconds=args.max_quote_age_ms),
        )
    except (OSError, OverflowError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
