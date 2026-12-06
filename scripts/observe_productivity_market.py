"""Capture C25 IEX snapshots around the BLS release and through the equity opening."""

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp
from time import sleep
from urllib.parse import urlencode

import observe_nfib_context as nfib
import observe_productivity_release as publisher
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from probe_sector_quote_clock import observation
from public_http_receipt import now_utc, request, stamp, verify_response

from buddycore.contracts import Bar
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

SESSION = publisher.REVISED
MARK = publisher.RELEASE
SYMBOLS = ("IWM", "SPY")
ENDPOINT = "https://data.alpaca.markets/v2/stocks/snapshots"
URL = f"{ENDPOINT}?{urlencode({'symbols': ','.join(SYMBOLS), 'feed': 'iex'})}"
MINUTE = timedelta(minutes=1)
WINDOW = timedelta(seconds=5)
OPENING_MINUTES = 30


@dataclass(frozen=True)
class Sample:
    start: datetime
    bar_start: datetime | None = None
    quote_open: datetime | None = None

    @property
    def deadline(self):
        return self.start + WINDOW


def calendar_windows(day=SESSION, mark=MARK):
    (session,) = schedule(str(day), str(day)).itertuples()
    opening, close = session.open.to_pydatetime(), session.close.to_pydatetime()
    if not mark < opening - MINUTE < opening + OPENING_MINUTES * MINUTE < close:
        raise ValueError("The scheduled release must precede the IWM opening window")
    opening_samples = {
        "before_open": Sample(opening - timedelta(seconds=10)),
        "just_after_open": Sample(opening + timedelta(seconds=2), quote_open=opening),
    }
    for index in range(1, OPENING_MINUTES + 1):
        closed = opening + index * MINUTE
        for label, delay in (("first", 2), ("second", 32)):
            opening_samples[f"m{index:02d}_{label}"] = Sample(
                closed + timedelta(seconds=delay), closed - MINUTE, opening
            )
    return {
        "release": (
            mark - MINUTE,
            {
                name: Sample(mark + timedelta(seconds=delay))
                for name, delay in (("before_release", -10), ("release", 5), ("first_poll", 65))
            },
        ),
        "backup": (mark + 6 * MINUTE, {"second_poll": Sample(mark + timedelta(seconds=365))}),
        "opening": (opening - MINUTE, opening_samples),
    }


def plan(windows, *, session=SESSION, mark=MARK, scope="c25_bls_and_iex_opening_snapshots_v1"):
    return {
        "scope": scope,
        "session_date_et": session.isoformat(),
        "release_mark_utc": mark.isoformat(),
        "symbols": list(SYMBOLS),
        "feed": "iex",
        "request_url": URL,
        "windows": {
            group: {
                "launch_at_utc": launch.isoformat(),
                "samples": {
                    name: {
                        "request_open_utc": sample.start.isoformat(),
                        "receipt_deadline_utc": sample.deadline.isoformat(),
                        "expected_bar_start_utc": sample.bar_start.isoformat()
                        if sample.bar_start
                        else None,
                    }
                    for name, sample in slots.items()
                },
            }
            for group, (launch, slots) in windows.items()
        },
    }


def capture(path, credentials, name, *, session=SESSION, started=None):
    record = request(
        URL,
        headers={
            "APCA-API-KEY-ID": credentials.key,
            "APCA-API-SECRET-KEY": credentials.secret,
            "Cache-Control": "no-cache",
        },
    )
    publish_timed_report(
        path,
        {
            **record,
            "sample": name,
            "planned_session_date_et": session.isoformat() if name else None,
            "adjustment": "raw",
            "transport_version": version("requests"),
            **({"started_at_utc": started.isoformat()} if started is not None else {}),
        },
    )


def run_due(folder, clock, windows, *, session=SESSION):
    for launch, slots in windows.values():
        if launch <= clock < max(sample.deadline for sample in slots.values()):
            break
    else:
        return False
    credentials = Credentials.from_environment()
    for name, sample in slots.items():
        delay = (sample.start - now_utc()).total_seconds()
        if delay > 0:
            sleep(delay)
        if not sample.start <= now_utc() < sample.deadline:
            continue
        attempt = checked(folder / name)
        try:
            attempt.mkdir(mode=0o700, parents=True)
        except FileExistsError:
            continue
        started = now_utc()
        if not sample.start <= started < sample.deadline:
            continue
        publish(checked(attempt / "started.json"), {"started_at_utc": started.isoformat()})
        if started <= now_utc() < sample.deadline:
            capture(attempt / "snapshot.json", credentials, name, session=session, started=started)
    return True


def quote_coverage(row, received, opening):
    if row is None:
        return {"status": "missing"}
    try:
        event = timestamp(row)
        result = observation(row, event, received)
    except (KeyError, OverflowError, TypeError, ValueError):
        return {"status": "invalid"}
    if opening is not None and event < opening:
        result["status"] = "before_regular_open"
    return result


def ohlcv_sha256(values):
    return sha256(
        ",".join(str(Decimal(value).normalize()) for value in values).encode()
    ).hexdigest()


def bar_coverage(row, received, expected):
    if row is None:
        return {"status": "missing"}
    try:
        start = timestamp(row)
        if start != start.floor("min"):
            raise ValueError("Minute bar start is unaligned")
        end = start + MINUTE
        if end > received:
            status = "incomplete_at_receipt"
        elif expected is not None and start != expected:
            status = "different_minute"
        else:
            bar = Bar(
                start=start,
                end=end,
                open=row["o"],
                high=row["h"],
                low=row["l"],
                close=row["c"],
                volume=row["v"],
            )
            prices = (bar.open, bar.high, bar.low, bar.close, bar.volume)
            return {
                "status": "observed",
                "bar_start_utc": start.isoformat(),
                "ohlcv_sha256": ohlcv_sha256(prices),
            }
    except (ArithmeticError, KeyError, OverflowError, TypeError, ValueError):
        return {"status": "invalid"}
    return {"status": status, "bar_start_utc": start.isoformat()}


def inspect(raw, available, name, sample, *, session=SESSION, started=None):
    record = json.loads(raw)
    if (
        record["sample"] != name
        or record["planned_session_date_et"] != (session.isoformat() if name else None)
        or record["adjustment"] != "raw"
    ):
        raise ValueError("IEX market snapshot scope disagrees")
    body, received = verify_response(record, URL, available)
    if body is None:
        raise ValueError("IEX market snapshot publication precedes the receipt")
    requested = stamp(record["requested_at_utc"])
    recorded_start = record.get("started_at_utc")
    if (started is None and recorded_start is not None) or (
        started is not None
        and (recorded_start is None or stamp(recorded_start) != started or requested < started)
    ):
        raise ValueError("IEX market snapshot start disagrees with its attempt ledger")
    report = {
        "available_at_utc": available.isoformat(),
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": record["http_status"],
        "body_sha256": record["body_sha256"],
    }
    if started is not None:
        report["started_at_utc"] = started.isoformat()
    if sample is not None:
        report["published_by_deadline"] = available <= sample.deadline
        if not sample.start <= requested < sample.deadline or received > sample.deadline:
            return {**report, "status": "outside_receipt_window"}
    if record["http_status"] != 200 or record["error"] is not None:
        return {**report, "status": "source_unavailable", "error": record["error"]}
    try:
        snapshot = json.loads(body, parse_float=Decimal)
    except (ValueError, UnicodeError):
        return {**report, "status": "invalid_response"}
    if not isinstance(snapshot, dict) or set(snapshot) - set(SYMBOLS):
        return {**report, "status": "invalid_response"}
    symbols = {}
    for symbol in SYMBOLS:
        row = snapshot.get(symbol)
        if not isinstance(row, dict):
            symbols[symbol] = {"status": "missing" if row is None else "invalid"}
            continue
        symbols[symbol] = {
            "quote": quote_coverage(
                row.get("latestQuote"), received, sample.quote_open if sample else None
            )
        }
        if sample is None or sample.bar_start is not None:
            symbols[symbol]["minute_bar"] = bar_coverage(
                row.get("minuteBar"), received, sample.bar_start if sample else None
            )
    return {**report, "status": "observed", "symbols": symbols}


def preflight(root):
    folder = checked(root / "preflight")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    path = Path(mkdtemp(dir=folder)) / "snapshot.json"
    capture(path, Credentials.from_environment(), None)
    raw, available = read_timed_report(path, now_utc())
    return {**inspect(raw, available, None, None), "archive": path.parent.name}


def _read_due_slot(folder, name, sample, cutoff, session):
    attempt = checked(folder / name)
    published = read_timed_report(attempt / "snapshot.json", cutoff)
    ledger = checked(attempt / "started.json")
    try:
        raw = ledger.read_bytes()
    except FileNotFoundError:
        started = None
    else:
        started = stamp(json.loads(raw)["started_at_utc"])
        if started <= cutoff and not sample.start <= started < sample.deadline:
            raise ValueError("IEX market snapshot attempt started outside its sample window")
    if published is None:
        if started is not None and started <= cutoff:
            return {"status": "capture_unpublished", "started_at_utc": started.isoformat()}
        return {"status": "pending" if cutoff <= sample.deadline else "unobserved"}
    return inspect(*published, name, sample, session=session, started=started)


def read_slot(folder, name, sample, cutoff, *, session=SESSION):
    if cutoff < sample.start:
        return {"status": "pending"}
    try:
        return _read_due_slot(folder, name, sample, cutoff, session)
    except (ArithmeticError, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        return {"status": "invalid_archive", "reason": str(error)}


def opening_bar_hashes(snapshots, symbol, minute):
    hashes = {}
    for label in ("first", "second"):
        row = snapshots[f"m{minute:02d}_{label}"]
        bar = row.get("symbols", {}).get(symbol, {}).get("minute_bar", {})
        hashes[label] = bar.get("ohlcv_sha256") if bar.get("status") == "observed" else None
    return hashes


def opening_summary(snapshots):
    summary = {}
    for symbol in SYMBOLS:
        counts = {
            "expected": OPENING_MINUTES,
            "first_observed": 0,
            "second_observed": 0,
            "observed_in_either": 0,
            "changed_between_samples": 0,
        }
        for index in range(1, OPENING_MINUTES + 1):
            hashes = opening_bar_hashes(snapshots, symbol, index)
            for label, digest in hashes.items():
                counts[f"{label}_observed"] += digest is not None
            first, second = hashes["first"], hashes["second"]
            counts["observed_in_either"] += first is not None or second is not None
            counts["changed_between_samples"] += (
                first is not None and second is not None and first != second
            )
        summary[symbol] = counts
    return summary


def readout(archive, folder, cutoff, windows):
    snapshots = {
        name: read_slot(folder, name, sample, cutoff)
        for _, slots in windows.values()
        for name, sample in slots.items()
    }
    result = {
        **plan(windows),
        "as_of_utc": cutoff.isoformat(),
        "snapshots": snapshots,
        "opening_minute_bars": opening_summary(snapshots),
    }
    nfib_clocks, jobs_clock = {}, None
    try:
        context = nfib.replay(checked(archive / nfib.RELATIVE), cutoff)
        result["nfib"] = context
        nfib_clocks = {
            name: stamp(row["available_at_utc"])
            for name, row in context["attempts"].items()
            if row["status"] == "verified"
        }
        if context["earlier_jobs"] is not None:
            jobs_clock = stamp(context["earlier_jobs"]["available_at_utc"])
    except nfib.UNREADABLE as error:
        result["nfib"] = {"status": "invalid_archive", "reason": str(error)}
    observed = [row for row in snapshots.values() if row["status"] == "observed"]
    if not observed:
        return result
    pairs = {}
    try:
        full = publisher.replay(archive, checked(archive / "scheduled" / str(SESSION)), cutoff)
        pairs = {
            name: stamp(row["available_at_utc"])
            for name, row in full["attempts"].items()
            if row["status"] == "verified" and "revision_percentage_points" in row
        }
    except publisher.UNREADABLE as error:
        result["bls_archive"] = {"status": "invalid", "reason": str(error)}
    for row in observed:
        available = stamp(row["available_at_utc"])
        row["bls_pairs_visible_at_publication"] = [
            name for name, clock in pairs.items() if clock <= available
        ]
        if result["nfib"].get("status") != "invalid_archive":
            row["nfib_jobs_visible_at_publication"] = (
                jobs_clock is not None and jobs_clock <= available
            )
            row["nfib_full_polls_visible_at_publication"] = [
                name for name, clock in nfib_clocks.items() if clock <= available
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
        windows = calendar_windows()
        archive = checked(_check(args.root, collection=True) / publisher.ARCHIVE)
        root = checked(archive / "iex-opening-snapshots")
        folder = checked(root / "scheduled" / str(SESSION))
        if args.mode == "plan":
            report = plan(windows)
        elif args.mode == "preflight":
            report = preflight(root)
        elif args.mode == "run-due" and not run_due(folder, clock, windows):
            report = {"status": "outside_capture_window"}
        else:
            report = readout(archive, folder, args.as_of or now_utc(), windows)
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "observed")
    except (*publisher.UNREADABLE, RuntimeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
