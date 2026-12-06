"""Measure calendar-selected XLF SIP quote conditions around midday and the close."""

import argparse
import gzip
import json
import sys
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_huber_active_quote_clock import displayed_liquidity
from check_forward_health import (
    DEFAULT_ROOT,
    calendar_quote_parameters,
    calendar_quote_snapshot,
    due_sessions,
    verify_calendar_quote_snapshot,
)
from check_sector_data_pilot import timestamp
from collect_forward_quotes import ARCHIVE as CALENDAR_QUOTES
from opening_receipt_publication import checked

from tradingbuddy.data.alpaca import Credentials, FetchError, HistoricalClient, MissingCredentials
from tradingbuddy.data.collect import SnapshotReuse
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/huber-exit-quote-context-v1")
SESSIONS = tuple(f"2026-12-{day:02}" for day in range(1, 5))
DURATION = timedelta(seconds=5)


def requests_for(now):
    due = due_sessions(now)
    if not set(SESSIONS) <= {str(session.date()) for session in due.index}:
        raise ValueError("The whole declared four-session quote pilot must be due")
    windows = {}
    for day in SESSIONS:
        timing = due.loc[day]
        if timing.close - timing.open != timedelta(minutes=390):
            raise ValueError("Expected a full session for every quote-pilot date")
        close = calendar_quote_parameters(timing, "exit")
        windows[day] = {"scheduled_sale": close}
        for role, start in (
            ("midday", timing.open + timedelta(minutes=150)),
            ("scheduled_exit_decision", timing.close - timedelta(minutes=7)),
        ):
            windows[day][role] = {
                **close,
                "start": start.isoformat(),
                "end": (start + DURATION).isoformat(),
            }
    return windows


def summarize_snapshot(path, params, day):
    received = verify_calendar_quote_snapshot(path, params, day)
    manifest_raw = checked(path / "manifest.json").read_bytes()
    manifest = json.loads(manifest_raw)
    start, end = (pd.Timestamp(params[field]) for field in ("start", "end"))
    quotes = []
    for page in manifest["pages"]:
        filename = page["raw_file"]
        compressed = checked(path / filename).read_bytes()
        if sha256(compressed).hexdigest() != manifest["checksums"][filename]:
            raise ValueError("The quote response changed after verification")
        payload = json.loads(gzip.decompress(compressed), parse_float=Decimal)
        quotes.extend((timestamp(row), row) for row in (payload["quotes"].get("XLF") or []))
    if len(quotes) != manifest["record_count"] or not all(
        start <= stamp <= end for stamp, _ in quotes
    ):
        raise ValueError("The quote snapshot disagrees with its verified coverage")
    return {
        "status": "verified",
        "manifest_sha256": sha256(manifest_raw).hexdigest(),
        "last_historical_page_receipt_utc": received.isoformat(),
        "provider_quotes": len(quotes),
        "exclusive_end_quotes": sum(stamp == end for stamp, _ in quotes),
        **displayed_liquidity({start: quotes}, start, end - start),
    }


def audit(root, now, client_factory=None):
    windows = requests_for(now)
    archive = checked(root / ARCHIVE)
    archive.mkdir(mode=0o700, parents=True, exist_ok=True)
    plan = {"symbol": "XLF", "feed": "sip", "requests": windows}
    plan_path = checked(archive / "calendar-plan.json")
    publish(plan_path, plan)
    original = SnapshotReuse(archive, resume=True)
    client = None
    sessions = {}
    for day, requests in windows.items():
        sessions[day] = results = {}
        for role, params in requests.items():
            try:
                if role == "scheduled_sale":
                    path = calendar_quote_snapshot(checked(root / CALENDAR_QUOTES), day, "exit")
                else:
                    path = original.index.get(original.key("quotes", params, [role]))
                    if path is None:
                        if client_factory is None:
                            raise FileNotFoundError("No archive for this declared quote window")
                        if client is None:
                            client = client_factory()
                        with redirect_stdout(sys.stderr):
                            path = original.get(client, "quotes", params, roles=[role])
                results[role] = summarize_snapshot(checked(path), params, day)
            except (OSError, KeyError, TypeError, ValueError, FetchError) as error:
                results[role] = {"status": "unverified", "reason": str(error)}
    return {
        "scope": "calendar_selected_historical_exit_quote_context_v1",
        "calendar_plan_sha256": sha256(plan_path.read_bytes()).hexdigest(),
        "share_size_unit": "shares",
        "original_local_receipt_times": "unknown",
        "sessions": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Collect missing declared SIP windows")
    args = parser.parse_args()
    try:
        root = checked(args.root.expanduser().absolute())
        if not root.is_dir():
            raise ValueError("Expected an existing private archive root")
        result = audit(
            root,
            datetime.now(UTC),
            (lambda: HistoricalClient(Credentials.from_environment())) if args.fetch else None,
        )
        complete = all(
            row["status"] == "verified"
            for session in result["sessions"].values()
            for row in session.values()
        )
        if complete:
            publish(checked(root / ARCHIVE / "quote-context.json"), result)
    except (OSError, KeyError, TypeError, ValueError, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return 0 if complete else 3


if __name__ == "__main__":
    raise SystemExit(main())
