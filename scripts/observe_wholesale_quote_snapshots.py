"""Retain sparse XLI and SPY IEX quote snapshots around the December Census release."""

import argparse
import json
from datetime import UTC, timedelta
from pathlib import Path
from tempfile import mkdtemp
from time import sleep

import observe_wholesale_release as publisher
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from probe_sector_quote_clock import inspect_capture, request_capture
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule

SESSION = publisher.RELEASE.date()
MARK = publisher.RELEASE.astimezone(UTC)
SYMBOLS = ("XLI", "SPY")
LAUNCH = MARK - timedelta(minutes=1)
OFFSETS = (-10, 5, 30, 60, 120, 170)
WINDOW = timedelta(seconds=5)
SLOTS = {f"{offset:+d}s": MARK + timedelta(seconds=offset) for offset in OFFSETS}


def opening():
    (session,) = schedule(str(SESSION), str(SESSION)).itertuples()
    if (
        not session.open
        < LAUNCH
        <= min(SLOTS.values())
        < max(SLOTS.values()) + WINDOW
        < session.close
    ):
        raise ValueError("Wholesale IEX snapshots require a regular session around the release")
    return session.open.to_pydatetime()


def plan():
    return {
        "source": "alpaca_latest_quotes_rest",
        "feed": "iex",
        "symbols": list(SYMBOLS),
        "session_date_et": SESSION.isoformat(),
        "release_mark_utc": MARK.isoformat(),
        "launch_utc": LAUNCH.isoformat(),
        "slots": {
            name: {
                "request_open_utc": start.isoformat(),
                "receipt_deadline_utc": (start + WINDOW).isoformat(),
            }
            for name, start in SLOTS.items()
        },
    }


def run_due(folder, clock):
    if not LAUNCH <= clock < max(SLOTS.values()) + WINDOW:
        return False
    opening()
    credentials = Credentials.from_environment()
    for name, start in SLOTS.items():
        delay = (start - now_utc()).total_seconds()
        if delay > 0:
            sleep(delay)
        if not start <= now_utc() < start + WINDOW:
            continue
        slot = checked(folder / name)
        try:
            slot.mkdir(mode=0o700, parents=True)
        except FileExistsError:
            continue
        started = now_utc()
        if start <= started < start + WINDOW:
            report = request_capture(SESSION, credentials, started, symbols=SYMBOLS)
            publish_timed_report(slot / "response.json", report)
    return True


def preflight(root):
    folder = checked(root / "preflight")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = Path(mkdtemp(dir=folder))
    credentials = Credentials.from_environment()
    report = request_capture(None, credentials, now_utc(), symbols=SYMBOLS)
    publish_timed_report(path / "response.json", report)
    return {**inspect_capture(report, None, symbols=SYMBOLS), "archive": path.name}


def read_slot(folder, start, market_open, cutoff):
    publication = read_timed_report(folder / "response.json", cutoff) if start <= cutoff else None
    if publication is None:
        return {"status": "pending" if cutoff <= start + WINDOW else "unobserved"}
    raw, available = publication
    record = inspect_capture(
        json.loads(raw), SESSION, bounds=(market_open, start, start + WINDOW), symbols=SYMBOLS
    )
    received = stamp(record["received_at_utc"])
    if received > available:
        raise ValueError("Wholesale IEX snapshot publication precedes its HTTP receipt")
    if not record["on_time"]:
        status = "outside_receipt_window"
    elif record["batch"] is None:
        status = "source_unavailable"
    else:
        status = "observed"
    return {
        **record,
        "status": status,
        "available_at_utc": available.isoformat(),
        "published_by_deadline": available <= start + WINDOW,
    }


def readout(archive, folder, cutoff):
    market_open = opening()
    snapshots = {
        name: read_slot(checked(folder / name), start, market_open, cutoff)
        for name, start in SLOTS.items()
    }
    result = {**plan(), "as_of_utc": cutoff.isoformat(), "snapshots": snapshots}
    observed = [row for row in snapshots.values() if row["status"] == "observed"]
    if not observed:
        return result
    try:
        full = publisher.replay(
            checked(archive / "scheduled" / str(SESSION)),
            checked(archive / "baselines" / publisher.EDITION),
            cutoff,
        )
    except publisher.UNREADABLE as error:
        return {**result, "census_archive": {"status": "invalid", "reason": str(error)}}
    pairs = {
        name: stamp(row["available_at_utc"])
        for name, row in full["attempts"].items()
        if row["status"] == "verified" and "revision" in row
    }
    for row in observed:
        available = stamp(row["available_at_utc"])
        row["census_pairs_visible_at_publication"] = [
            name for name, clock in pairs.items() if clock <= available
        ]
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > clock):
        parser.error("Only status accepts a past --as-of clock")
    try:
        archive = checked(_check(args.root, collection=True) / publisher.ARCHIVE)
        root = checked(archive / "release-mark-iex-snapshots")
        folder = checked(root / "scheduled" / str(SESSION))
        if args.mode == "plan":
            report = plan()
        elif args.mode == "preflight":
            report = preflight(root)
        elif args.mode == "run-due" and not run_due(folder, clock):
            report = {"status": "outside_capture_window"}
        else:
            report = readout(archive, folder, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["batch"] is None)
    except (*publisher.UNREADABLE, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
