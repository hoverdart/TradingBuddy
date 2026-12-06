"""Compare the C25 opening snapshots with two later raw IEX history vintages."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp

import observe_productivity_market as market
import observe_productivity_release as publisher
from audit_eia_crude_inventory import EASTERN
from audit_iex_opening_bar_versions import OHLCV, historical_request, historical_rows
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import (
    archived_body_receipts,
    archived_response_bytes,
    decode_archived_pages,
)
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient
from tradingbuddy.data.calendar import schedule

RELATIVE = Path("iex-opening-history")
CONTROL = date(2026, 12, 4)
SLOTS = {
    name: datetime.combine(market.SESSION, clock, EASTERN).astimezone(UTC)
    for name, clock in (("morning", time(10, 20)), ("post-close", time(16, 5)))
}
WINDOW = timedelta(minutes=5)
UNREADABLE = (*publisher.UNREADABLE, RuntimeError)


def opening(day):
    (session,) = schedule(str(day), str(day)).itertuples()
    return session.open.to_pydatetime()


def request_parameters(day, *, feed="iex"):
    return historical_request(
        opening(day), symbols=market.SYMBOLS, minutes=market.OPENING_MINUTES, feed=feed
    )


def plan():
    return {
        "scope": "c25_iex_opening_history_comparison_v1",
        "session_date_et": market.SESSION.isoformat(),
        "feed": "iex",
        "request": request_parameters(market.SESSION),
        "slots": {
            name: {
                "launch_at_utc": start.isoformat(),
                "receipt_deadline_utc": (start + WINDOW).isoformat(),
            }
            for name, start in SLOTS.items()
        },
    }


def minute_grid(day):
    start = opening(day)
    return tuple(start + index * market.MINUTE for index in range(market.OPENING_MINUTES))


def reconstruct(folder, day, after, deadline=None, *, feed="iex"):
    return reconstruct_window(folder, day, request_parameters(day, feed=feed), after, deadline)


def reconstruct_window(folder, day, parameters, after, deadline=None):
    feed = parameters["feed"]
    symbols = tuple(parameters["symbols"].split(","))
    start, end = (stamp(parameters[bound]) for bound in ("start", "end"))
    intervals, remainder = divmod(end - start, market.MINUTE)
    if intervals < 0 or remainder or start.second or start.microsecond:
        raise ValueError("Historical request must use an ordered, minute-aligned window")
    path = checked(folder / "historical-bars.json")
    raw = path.read_bytes()
    capture = json.loads(raw)
    pages = list(decode_archived_pages(capture, path.name, "bars", parameters, parse_float=Decimal))
    grid = {
        (symbol, start + index * market.MINUTE)
        for symbol in symbols
        for index in range(intervals + 1)
    }
    history = historical_rows(
        pages, grid, symbols=symbols, source=f"historical {feed.upper()} minute bar"
    )
    handoffs = [stamp(page["retrieved_at_utc"]) for page in capture["pages"]]
    if handoffs != sorted(handoffs) or handoffs[0] < after:
        raise ValueError(
            f"Historical {feed.upper()} page handoff precedes its window or is out of order"
        )
    receipt_fields = archived_body_receipts(capture["pages"], handoffs, after)
    if "http_body_receipts_utc" not in receipt_fields:
        raise ValueError(f"Historical {feed.upper()} body receipt clocks are missing")
    status = (
        "late_receipts" if deadline is not None and handoffs[-1] > deadline else "verified_history"
    )
    return {
        "status": status,
        "session_date_et": str(day),
        "request": parameters,
        "archive_sha256": sha256(raw).hexdigest(),
        "page_handoffs_utc": [clock.isoformat() for clock in handoffs],
        "record_counts": {symbol: sum(name == symbol for name, _ in history) for symbol in symbols},
        **receipt_fields,
    }, history


def collect(folder, day, after, deadline, client):
    path = checked(folder / "historical-bars.json")
    archived_response_bytes(path, "bars", request_parameters(day), client)
    report, _ = reconstruct(folder, day, after, deadline)
    transport = {"client": "HistoricalReceiptClient", "requests_version": version("requests")}
    publish_timed_report(folder / "history-receipt.json", {**report, "transport": transport})
    return report


def read_vintage(folder, start, cutoff):
    path = checked(folder / "history-receipt.json")
    publication = read_timed_report(path, cutoff) if cutoff >= start else None
    if publication is None:
        return {"status": "pending" if cutoff <= start + WINDOW else "unobserved"}, None
    raw, available = publication
    report = json.loads(raw)
    source = {key: value for key, value in report.items() if key != "transport"}
    expected, history = reconstruct(folder, market.SESSION, start, start + WINDOW)
    if (
        source != expected
        or stamp(source["page_handoffs_utc"][-1]) > available
        or not report["transport"]["requests_version"]
        or report["transport"]["client"] != "HistoricalReceiptClient"
    ):
        raise ValueError("Historical IEX publication differs from the retained archive")
    return {
        **report,
        "available_at_utc": available.isoformat(),
        "published_by_deadline": available <= start + WINDOW,
    }, history if report["status"] == "verified_history" else None


def run_due(root, clock):
    for name, start in SLOTS.items():
        if start <= clock < start + WINDOW:
            folder = checked(root / "scheduled" / name)
            path = checked(folder / "historical-bars.json")
            prior, _ = read_vintage(folder, start, clock)
            if prior["status"] != "pending":
                return True
            try:
                folder.mkdir(mode=0o700, parents=True)
            except FileExistsError:
                if not path.exists():
                    return True
                client = None
            else:
                client = HistoricalReceiptClient(Credentials.from_environment())
            collect(folder, market.SESSION, start, start + WINDOW, client)
            return True
    return False


def preflight(root):
    parent = checked(root / "preflight")
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(mkdtemp(dir=parent))
    return {
        **collect(
            folder,
            CONTROL,
            opening(CONTROL) + market.OPENING_MINUTES * market.MINUTE,
            None,
            HistoricalReceiptClient(Credentials.from_environment()),
        ),
        "archive": folder.name,
    }


def snapshot_rows(archive, cutoff):
    folder = checked(archive / "iex-opening-snapshots" / "scheduled" / str(market.SESSION))
    _, samples = market.calendar_windows()["opening"]
    return {
        name: market.read_slot(folder, name, sample, cutoff)
        for name, sample in samples.items()
        if sample.bar_start is not None
    }


def history_hash(row):
    return market.ohlcv_sha256(row[field] for field in OHLCV.values())


def comparison_status(first, later):
    if first is None:
        return "both_missing" if later is None else "later_only"
    if later is None:
        return "earlier_only"
    return "same" if first == later else "changed"


def compare(snapshots, history, grid):
    result = {}
    for symbol in market.SYMBOLS:
        minutes = []
        for number, start in enumerate(grid, 1):
            reference = history.get((symbol, start))
            later = history_hash(reference) if reference is not None else None
            comparisons = {}
            for poll in ("first", "second"):
                snapshot = snapshots[f"m{number:02d}_{poll}"]
                market_row = snapshot.get("symbols", {}).get(symbol, {})
                bar = market_row.get("minute_bar", {})
                first = bar.get("ohlcv_sha256") if bar.get("status") == "observed" else None
                available = snapshot.get("available_at_utc")
                comparisons[poll] = {
                    "status": comparison_status(first, later),
                    "snapshot_status": snapshot["status"],
                    "bar_status": bar.get("status", market_row.get("status")),
                    "bar_available_at_utc": available if first is not None else None,
                    "snapshot_available_at_utc": available,
                    "snapshot_published_by_deadline": snapshot.get("published_by_deadline"),
                }
            minutes.append({"bar_start_utc": start.isoformat(), **comparisons})
        result[symbol] = {
            "historical_minutes": sum((symbol, start) in history for start in grid),
            "snapshot_comparisons": {
                poll: dict(Counter(row[poll]["status"] for row in minutes))
                for poll in ("first", "second")
            },
            "minutes": minutes,
        }
    return result


def audit(archive, cutoff):
    root = checked(archive / RELATIVE)
    reports, histories = {}, {}
    for name, start in SLOTS.items():
        try:
            report, grid = read_vintage(checked(root / "scheduled" / name), start, cutoff)
        except UNREADABLE as error:
            reports[name] = {"status": "invalid_archive", "reason": str(error)}
        else:
            reports[name] = report
            if grid is not None:
                histories[name] = grid
    result = {**plan(), "as_of_utc": cutoff.isoformat(), "historical_vintages": reports}
    if not histories:
        return result
    try:
        snapshots = snapshot_rows(archive, cutoff)
    except UNREADABLE as error:
        return {**result, "snapshot_archive": {"status": "invalid_archive", "reason": str(error)}}
    grid = minute_grid(market.SESSION)
    result["snapshot_comparisons"] = {
        name: compare(snapshots, history, grid) for name, history in histories.items()
    }
    if {"morning", "post-close"} <= histories.keys():
        result["history_to_history"] = {
            symbol: dict(
                Counter(
                    comparison_status(
                        history_hash(histories["morning"][key])
                        if key in histories["morning"]
                        else None,
                        history_hash(histories["post-close"][key])
                        if key in histories["post-close"]
                        else None,
                    )
                    for key in ((symbol, start) for start in grid)
                )
            )
            for symbol in market.SYMBOLS
        }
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
        root = checked(archive / RELATIVE)
        if args.mode == "plan":
            report = plan()
        elif args.mode == "preflight":
            report = preflight(root)
        elif args.mode == "run-due" and not run_due(root, clock):
            report = {"status": "outside_capture_window"}
        else:
            report = audit(archive, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
