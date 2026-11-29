"""Archive calendar-selected XLF quotes without scoring any forward signals."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import fetch_snapshot, verify_snapshot

ARCHIVE = Path("data/quarantine/forward-calendar-quotes")
WINDOWS = {
    "decision": (timedelta(minutes=29), timedelta(minutes=1)),
    "entry": (timedelta(minutes=32), timedelta(seconds=5)),
    "exit": (timedelta(minutes=385), timedelta(seconds=5)),
}


def collect(archive: Path, now: datetime, *, check_only: bool = False) -> None:
    calendar = schedule("2026-11-30", "2027-06-01")
    if len(calendar) != 126:
        raise ValueError("Forward calendar no longer matches the registration")
    due = calendar[
        (calendar.close - calendar.open == timedelta(minutes=390))
        & (calendar.close <= now - timedelta(minutes=20))
    ]
    client = None
    verified = 0
    new = 0
    empty = []
    missing = []
    for day, session in due.iterrows():
        for role, (offset, duration) in WINDOWS.items():
            start = session.open + offset
            end = start + duration
            params = {
                "symbols": "XLF",
                "feed": "sip",
                "start": start.isoformat(),
                "end": end.isoformat(),
                "sort": "asc",
                "limit": 10000,
            }
            folder = archive / day.date().isoformat() / role
            complete = []
            for path in sorted(folder.glob("quotes-XLF-*")):
                marker = path / "manifest.json"
                if marker.is_file():
                    record = json.loads(marker.read_text())
                    if record["status"] == "complete" and record["record_count"] > 0:
                        complete.append(path)
            if complete:
                (path,) = complete
            else:
                if check_only:
                    missing.append(f"{day.date()} {role}")
                    continue
                folder.mkdir(parents=True, exist_ok=True)
                if client is None:
                    client = HistoricalClient(Credentials.from_environment())
                path = fetch_snapshot(client, folder, "quotes", params, roles=[role])
                new += 1
            manifest = verify_snapshot(path)
            if (
                manifest["request_parameters"] != params
                or manifest["symbol"] != "XLF"
                or manifest["feed"] != "sip"
            ):
                raise ValueError(f"Unusable forward quote snapshot: {path}")
            if manifest["record_count"] == 0:
                empty.append(f"{day.date()} {role}")
                continue
            verified += 1
    print(f"{verified}/{len(due) * len(WINDOWS)} due quote windows verified ({new} new)")
    if empty:
        raise ValueError(f"Empty provider quote windows: {', '.join(empty)}")
    if missing:
        raise ValueError(f"Missing usable quote windows: {', '.join(missing)}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-only", action="store_true", help="Verify without requesting data")
    args = parser.parse_args()
    collect(ARCHIVE, datetime.now(UTC), check_only=args.check_only)
