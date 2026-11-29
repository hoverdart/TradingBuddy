"""Check the scheduled XLF/SPY archive without reading strategy results."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd

from tradingbuddy.data.access import load_collection
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.data.snapshots import verify_snapshot

DEFAULT_ROOT = Path.home() / "Library/Application Support/TradingBuddy-forward"
ARCHIVE = Path("data/quarantine/opening-structure-prospective")


def check(root: Path, now: datetime) -> int:
    calendar = schedule("2026-11-30", "2027-06-01")
    assert len(calendar) == 126
    completed = calendar[calendar.close <= now - timedelta(minutes=20)]
    verified = 0
    for session, row in completed.iterrows():
        day = session.date().isoformat()
        expected = pd.date_range(row.open, row.close, freq="min", inclusive="right")
        for symbol in ("XLF", "SPY"):
            folder = root / ARCHIVE / day / symbol
            marker = folder / "snapshot.json"
            if not marker.is_file():
                print(f"{day} {symbol} missing snapshot marker")
                continue
            try:
                record = json.loads(marker.read_text())
                snapshot = root / record["path"]
                if snapshot.resolve().parent != folder.resolve():
                    raise ValueError("snapshot outside session directory")
                manifest = verify_snapshot(snapshot)
                if manifest["checksum"] != record["checksum"] or manifest[
                    "request_parameters"
                ] != bar_parameters(symbol, "sip", day, day):
                    raise ValueError("snapshot provenance mismatch")
                actual = manifest["regular_session_record_count"]
                if actual != len(expected):
                    raise ValueError(f"{actual}/{len(expected)} regular minutes recorded")
                frame = load_collection(snapshot / "normalized")
                if len(frame) != manifest["record_count"]:
                    raise ValueError("snapshot record count mismatch")
                regular = frame.loc[frame.regular_session, ["bar_end", "session_date"]]
                observed = pd.DatetimeIndex(regular.bar_end)
                if not regular.session_date.eq(day).all() or not observed.sort_values().equals(
                    expected
                ):
                    missing = len(expected.difference(observed))
                    extra = len(observed.difference(expected))
                    duplicates = int(observed.duplicated().sum())
                    raise ValueError(
                        f"unexpected session timestamps ({missing} missing, {extra} extra, "
                        f"{duplicates} duplicates)"
                    )
            except (OSError, ValueError, KeyError, TypeError) as error:
                print(f"{day} {symbol} {error}")
                continue
            verified += 1
    due = 2 * len(completed)
    print(f"{verified}/{due} due symbol snapshots verified with complete minute coverage")
    return int(verified != due)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--include-quotes", action="store_true", help="Also verify due calendar quote windows"
    )
    args = parser.parse_args()
    if not args.root.is_dir():
        parser.error(f"deployment directory does not exist: {args.root}")
    now = datetime.now(UTC)
    status = check(args.root, now)
    if args.include_quotes:
        from collect_forward_quotes import ARCHIVE as QUOTE_ARCHIVE
        from collect_forward_quotes import collect

        try:
            collect(args.root / QUOTE_ARCHIVE, now, check_only=True)
        except (OSError, ValueError, KeyError, TypeError) as error:
            print(f"Forward quote coverage check failed: {error}")
            status = 1
    return status


if __name__ == "__main__":
    raise SystemExit(main())
