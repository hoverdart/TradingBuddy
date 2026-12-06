"""Check forward archives and optionally request one collector retry through macOS launchd."""

import argparse
import gzip
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import zlib
from collections import Counter
from contextlib import nullcontext, redirect_stdout
from datetime import UTC, datetime, timedelta
from io import BytesIO, StringIO
from pathlib import Path
from uuid import uuid4

import collect_huber_active as active
import collect_huber_active_receipts as active_receipts
import pandas as pd
from check_forward_coverage import ARCHIVE as BAR_ARCHIVE
from check_forward_coverage import DEFAULT_ROOT, check
from collect_forward_quotes import ARCHIVE as QUOTE_ARCHIVE
from collect_forward_quotes import WINDOWS

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.data.snapshots import normalize, sha256, verify_snapshot, write_json
from tradingbuddy.data.validate import validate_bars

COLLECTORS = (
    "opening-structure-observer",
    "forward-calendar-quotes",
    "huber-account-active",
)
JOBS = (*COLLECTORS, "forward-coverage")
WAIT_SECONDS = 180
ACTIVE_STATES = {"running", "xpcproxy", "spawn scheduled"}
RECEIPTS = Path("data/quarantine/forward-collection-health")
FORWARD_SESSION_COUNT = 126
QUOTE_TIMEZONE = re.compile(r"(?:Z|[+-]\d{2}:\d{2})$")
HISTORICAL_QUOTE_BASIS = "unknown_historical_receipt_not_replay_eligible"


def archive_path(root, relative):
    path = root / relative
    if _check(path, collection=True) != path or any(p.is_symlink() for p in path.rglob("*")):
        raise ValueError(f"Unexpected symlink in {relative}")
    return path


def archive_clock(value):
    stamp = pd.Timestamp(value)
    if pd.isna(stamp) or stamp.utcoffset() != timedelta(0):
        raise ValueError("archive timestamp must be UTC")
    return stamp


def read_bound_page(path, checksums, raw_name, normalized_name):
    raw_file = (path / raw_name).read_bytes()
    normalized_file = (path / normalized_name).read_bytes()
    if (
        hashlib.sha256(raw_file).hexdigest() != checksums[raw_name]
        or hashlib.sha256(normalized_file).hexdigest() != checksums[normalized_name]
    ):
        raise ValueError("page bytes disagree with the verified manifest")
    return raw_file, pd.read_parquet(BytesIO(normalized_file))


def verify_normalized_fields(frame, source, label):
    try:
        # Parquet decodes list-valued quote conditions as arrays.
        pd.testing.assert_frame_equal(
            frame,
            source,
            check_exact=False,
            check_like=True,
            check_dtype=not frame.empty,
            rtol=0,
            atol=0,
        )
    except AssertionError as error:
        raise ValueError(
            f"normalized {label} fields disagree with the provider response"
        ) from error


def verify_forward_bar_snapshot(path, checksum, params, day, close):
    frame, terminal, _ = read_verified_forward_bar_snapshot(path, checksum, params, day, close)
    return len(frame), terminal


def read_verified_forward_bar_snapshot(path, checksum, params, day, close):
    manifest = verify_snapshot(path)
    symbol = params["symbols"]
    if (
        manifest["checksum"] != checksum
        or manifest["request_parameters"] != params
        or manifest["kind"] != "bars"
        or manifest["symbol"] != symbol
        or manifest["feed"] != "sip"
        or manifest["adjustment"] != "raw"
        or manifest["vendor"] != "alpaca"
    ):
        raise ValueError("bar snapshot provenance disagrees")
    previous_receipt = archive_clock(manifest["retrieval_time_utc"])
    checked_at = pd.Timestamp.now(tz="UTC")
    if not close <= previous_receipt <= checked_at:
        raise ValueError("bar snapshot retrieval clock is outside the completed session")
    pages, checksums = manifest["pages"], manifest["checksums"]
    request, seen_tokens, frames = params, set(), []
    for index, page in enumerate(pages):
        raw_name = f"raw/{index:06}.json"
        normalized_name = f"normalized/{index:06}.parquet"
        if (
            page["raw_file"] != raw_name
            or page["request_parameters"] != request
            or raw_name not in checksums
            or normalized_name not in checksums
        ):
            raise ValueError("bar page provenance disagrees")
        receipt = archive_clock(page["retrieval_time_utc"])
        if not previous_receipt <= receipt <= checked_at:
            raise ValueError("bar page receipts are outside collection order or range")
        previous_receipt = receipt
        raw, frame = read_bound_page(path, checksums, raw_name, normalized_name)
        payload = json.loads(raw)
        source = normalize(
            Page(raw, payload, request, page["retrieval_time_utc"]), "bars", symbol, "sip", "raw"
        )
        if page["record_count"] != len(source):
            raise ValueError("bar page count disagrees with the provider response")
        verify_normalized_fields(frame, source, "bar")
        frames.append(frame)
        token = payload.get("next_page_token")
        terminal = token in (None, "")
        if terminal != (index == len(pages) - 1):
            raise ValueError("incomplete bar pagination")
        if not terminal:
            if not isinstance(token, str) or token in seen_tokens:
                raise ValueError("invalid or repeated bar continuation token")
            seen_tokens.add(token)
            request = {**params, "page_token": token}
    if not frames or 2 * len(frames) != len(checksums):
        raise ValueError("bar snapshot has missing or unregistered pages")
    frame = pd.concat(frames, ignore_index=True)
    if len(frame) != manifest["record_count"]:
        raise ValueError("bar snapshot count disagrees with the verified pages")
    quality = validate_bars(frame, day, day)
    if not quality["quality_pass"] or quality["missing_minutes"]:
        raise ValueError("bar data failed the regular-session quality check")
    return frame, previous_receipt, manifest


def forward_bar_snapshot(root, day, symbol, *, marker=None):
    folder = root / BAR_ARCHIVE / day / symbol
    record = json.loads((folder / "snapshot.json").read_bytes() if marker is None else marker)
    path = _check(root / record["path"], collection=True)
    if path.parent != folder:
        raise ValueError("snapshot outside session directory")
    return path, record["checksum"]


def check_bar_archive(root, now, due):
    if check(root, now):
        return 1
    verified = rows = 0
    for session, timing in due.iterrows():
        day = session.date().isoformat()
        for symbol in ("XLF", "SPY"):
            try:
                path, checksum = forward_bar_snapshot(root, day, symbol)
                verified_rows, _ = verify_forward_bar_snapshot(
                    path,
                    checksum,
                    bar_parameters(symbol, "sip", day, day),
                    day,
                    timing.close,
                )
                rows += verified_rows
            except (OSError, ValueError, KeyError, TypeError) as error:
                print(f"{day} {symbol} bar field verification failed: {error}")
            else:
                verified += 1
    expected = 2 * len(due)
    print(
        f"{verified}/{expected} due bar snapshots verified against provider responses ({rows} rows)"
    )
    return int(verified != expected)


def verify_calendar_quote_snapshot(path, params, day):
    manifest = verify_snapshot(path)
    symbol, feed = params["symbols"], params["feed"]
    if (
        manifest["request_parameters"] != params
        or manifest["kind"] != "quotes"
        or manifest["symbol"] != symbol
        or manifest["feed"] != feed
        or manifest["adjustment"] != "not_applicable"
    ):
        raise ValueError("quote snapshot request provenance disagrees")

    previous, end = pd.Timestamp(params["start"]), pd.Timestamp(params["end"])
    collection_started = archive_clock(manifest["retrieval_time_utc"])
    checked_at = pd.Timestamp.now(tz="UTC")
    if not end <= collection_started <= checked_at:
        raise ValueError("calendar quote retrieval starts outside the observation period")
    previous_receipt = collection_started
    pages, checksums = manifest["pages"], manifest["checksums"]
    request, seen_tokens, count = params, set(), 0
    for index, page in enumerate(pages):
        raw_name = f"raw/{index:06}.json.gz"
        normalized_name = f"normalized/{index:06}.parquet"
        if (
            page["raw_file"] != raw_name
            or page["request_parameters"] != request
            or raw_name not in checksums
            or normalized_name not in checksums
        ):
            raise ValueError("quote page provenance disagrees")
        receipt = archive_clock(page["retrieval_time_utc"])
        if not previous_receipt <= receipt <= checked_at:
            raise ValueError("calendar quote page receipts out of collection order or range")
        previous_receipt = receipt
        raw_file, frame = read_bound_page(path, checksums, raw_name, normalized_name)
        raw = gzip.decompress(raw_file)
        payload = json.loads(raw)
        quotes = payload["quotes"]
        if not isinstance(quotes, dict) or set(quotes) - {symbol}:
            raise ValueError("unexpected calendar quote symbols")
        rows = quotes.get(symbol, [])
        if rows is None:
            rows = []
        if not isinstance(rows, list) or len(rows) > params["limit"]:
            raise ValueError("invalid calendar quote list")
        raw_times = [row.get("t") if isinstance(row, dict) else None for row in rows]
        if not all(isinstance(stamp, str) and QUOTE_TIMEZONE.search(stamp) for stamp in raw_times):
            raise ValueError("calendar quote timestamp missing or without a timezone")
        stamps = pd.to_datetime(raw_times, format="ISO8601", utc=True)
        if len(stamps):
            if not (stamps.is_monotonic_increasing and previous <= stamps[0] <= stamps[-1] <= end):
                raise ValueError("calendar quote timestamps out of request order or range")
            previous = stamps[-1]

        if len(frame) != len(stamps) or page["record_count"] != len(stamps):
            raise ValueError("calendar quote page counts disagree")
        if len(stamps) and not pd.DatetimeIndex(frame.event_time).equals(stamps):
            raise ValueError("normalized quote timestamps disagree with the provider response")
        for column, expected in (
            ("symbol", symbol),
            ("feed", feed),
            ("session_date", day),
            ("vendor_response_hash", hashlib.sha256(raw).hexdigest()),
        ):
            if not frame[column].eq(expected).fillna(False).all():
                raise ValueError("normalized quote provenance disagrees with the provider response")
        if (
            frame.received_time.notna().any()
            or frame.available_at.notna().any()
            or not frame.availability_basis.eq(HISTORICAL_QUOTE_BASIS).fillna(False).all()
        ):
            raise ValueError("normalized historical quotes cannot establish replay availability")
        if not frame.retrieval_time.eq(page["retrieval_time_utc"]).fillna(False).all():
            raise ValueError("normalized quote retrieval clock disagrees with the page receipt")
        source = normalize(
            Page(raw, payload, request, page["retrieval_time_utc"]),
            "quotes",
            symbol,
            feed,
            "not_applicable",
        )
        verify_normalized_fields(frame, source, "quote")
        count += len(stamps)

        token = payload["next_page_token"]
        terminal = token in (None, "")
        if terminal != (index == len(pages) - 1):
            raise ValueError("incomplete quote pagination")
        if not terminal:
            if not isinstance(token, str) or token in seen_tokens:
                raise ValueError("invalid or repeated quote continuation token")
            seen_tokens.add(token)
            request = {**params, "page_token": token}

    if not count or count != manifest["record_count"] or 2 * len(pages) != len(checksums):
        raise ValueError("calendar quote snapshot counts disagree")
    return previous_receipt


def calendar_quote_snapshot(archive, day, role):
    snapshots = []
    for path in sorted((archive / day / role).glob("quotes-XLF-*")):
        marker = path / "manifest.json"
        if marker.is_file():
            manifest = json.loads(marker.read_bytes())
            if manifest["status"] == "complete" and manifest["record_count"] > 0:
                snapshots.append(path)
    if not snapshots:
        raise FileNotFoundError("No complete nonempty calendar quote snapshot")
    if len(snapshots) != 1:
        raise ValueError(f"expected one complete nonempty snapshot, found {len(snapshots)}")
    return snapshots[0]


def calendar_quote_parameters(timing, role):
    offset, duration = WINDOWS[role]
    start = timing.open + offset
    return {
        "symbols": "XLF",
        "feed": "sip",
        "start": start.isoformat(),
        "end": (start + duration).isoformat(),
        "sort": "asc",
        "limit": 10000,
    }


def check_calendar_quotes(archive, due):
    full = due[due.close - due.open == timedelta(minutes=390)]
    verified = 0
    for session, timing in full.iterrows():
        day = session.date().isoformat()
        for role in WINDOWS:
            params = calendar_quote_parameters(timing, role)
            try:
                verify_calendar_quote_snapshot(
                    calendar_quote_snapshot(archive, day, role), params, day
                )
            except (OSError, EOFError, ValueError, KeyError, TypeError, zlib.error) as error:
                print(f"{day} {role} quote window unverified: {error}")
                continue
            verified += 1
    expected = len(full) * len(WINDOWS)
    print(f"{verified}/{expected} due quote windows verified")
    return int(verified != expected)


def active_quote_pages(stream, page_count, total_bytes, start, end, limit, *, parse_float=None):
    remaining = total_bytes
    previous = start
    seen = set()
    for index in range(page_count):
        prefix = stream.read(4)
        size = int.from_bytes(prefix, "big")
        if len(prefix) != 4 or not 0 < size <= remaining - 4:
            raise ValueError("invalid active quote page size")
        raw = stream.read(size)
        if len(raw) != size:
            raise ValueError("truncated active quote page")
        remaining -= size + 4
        payload = json.loads(raw, parse_float=parse_float)
        quotes = payload["quotes"]
        if quotes is None:
            quotes = {}
        if not isinstance(quotes, dict) or set(quotes) - {"XLF"}:
            raise ValueError("unexpected active quote symbols")
        rows = quotes.get("XLF", [])
        if not isinstance(rows, list) or len(rows) > limit:
            raise ValueError("invalid active quote list")
        raw_times = [row.get("t") if isinstance(row, dict) else None for row in rows]
        if not all(isinstance(stamp, str) and QUOTE_TIMEZONE.search(stamp) for stamp in raw_times):
            raise ValueError("active quote timestamp missing or without a timezone")
        stamps = pd.to_datetime(raw_times, format="ISO8601", utc=True)
        if rows and not (
            stamps.is_monotonic_increasing and previous <= stamps[0] <= stamps[-1] <= end
        ):
            raise ValueError("active quote page timestamps out of request order or range")
        if rows:
            previous = stamps[-1]
        token = payload["next_page_token"]
        terminal = token in (None, "")
        if terminal != (index == page_count - 1) or (
            not terminal and (not isinstance(token, str) or token in seen)
        ):
            raise ValueError("incomplete or repeated active quote pagination")
        if not terminal:
            seen.add(token)
        yield stamps, rows
    if remaining != 0 or stream.read(1):
        raise ValueError("active quote page lengths disagree with the manifest")


def count_active_quotes(path, page_count, total_bytes, start, end, limit):
    with gzip.open(path, "rb") as stream:
        return sum(
            len(rows)
            for _, rows in active_quote_pages(stream, page_count, total_bytes, start, end, limit)
        )


def active_request(timing):
    return {
        "symbols": "XLF",
        "feed": "sip",
        "sort": "asc",
        "limit": 10000,
        "start": (timing.open + timedelta(minutes=31)).isoformat(),
        "end": (timing.open + timedelta(minutes=60)).isoformat(),
    }


def check_active(archive, due):
    verified = capped = empty = 0
    for session, timing in due.iterrows():
        day = session.date().isoformat()
        folder = archive / day
        marker, pages = folder / "manifest.json", folder / "pages.gz"
        if not marker.is_file():
            detail = " (unpublished pages present)" if pages.is_file() else ""
            print(f"{day} active interval missing manifest{detail}")
            continue
        try:
            record = json.loads(marker.read_bytes())
            expected = active_request(timing)
            if record["params"] != expected:
                raise ValueError("request provenance mismatch")
            if record.get("status") == "exceeds_limit":
                if record["limit"] != active.LIMIT or pages.exists():
                    raise ValueError("inconsistent byte-cap marker")
                capped += 1
                print(f"{day} active interval exceeded the byte cap")
                continue
            if (
                type(record["pages"]) is not int
                or type(record["bytes"]) is not int
                or not 0 < 4 * record["pages"] < record["bytes"] <= active.LIMIT
            ):
                raise ValueError("invalid page metadata")
            if sha256(pages) != record["sha256"]:
                raise ValueError("page checksum mismatch")
            count = count_active_quotes(
                pages,
                record["pages"],
                record["bytes"],
                pd.Timestamp(expected["start"]),
                pd.Timestamp(expected["end"]),
                expected["limit"],
            )
        except (OSError, EOFError, ValueError, KeyError, TypeError, zlib.error) as error:
            print(f"{day} active interval invalid: {error}")
            continue
        if count:
            verified += 1
        else:
            empty += 1
            print(f"{day} active interval returned zero quotes")
    print(
        f"Active intervals (optional): {verified}/{len(due)} verified, "
        f"{capped} over byte cap, {empty} empty"
    )
    return int(verified + capped + empty != len(due))


def report_active_receipt_coverage(root, due):
    if due.empty:
        return
    counts = Counter()
    publications = Counter()
    for session in due.index:
        day = session.date()
        try:
            report = active_receipts.audit(root, day)
        except (OSError, EOFError, ValueError, KeyError, TypeError, zlib.error) as error:
            print(f"{day} active interval HTTP receipts invalid: {error}")
            counts["invalid"] += 1
            publications["unverified"] += 1
            continue
        publication = report["archive_publication"]
        source = (
            publication["observation"]
            if publication["status"] == "verified"
            else publication["status"]
        )
        publications[source] += 1
        status = report["status"]
        if status == "verified":
            if any(not attempt["tape_present_at_start"] for attempt in report["matching_attempts"]):
                status = "before_tape_publication"
            else:
                status = "later_only"
        elif status == "no_matching_attempt":
            print(f"{day} active interval HTTP receipt attempts did not match the archived bytes")
        counts[status] += 1
    no_tape = counts["archive_pending"] + counts["exceeds_limit"]
    print(
        f"Active interval historical HTTP receipts ({len(due)} due): "
        f"{counts['before_tape_publication']} with a match from before publication, "
        f"{counts['later_only']} matched later only, "
        f"{counts['retrieval_receipts_unknown']} unknown, "
        f"{counts['no_matching_attempt']} unmatched, {counts['invalid']} invalid, "
        f"{no_tape} without archived tape. Original market reception remains unknown."
    )
    print(
        f"Active interval archive publication ({len(due)} due): "
        f"{publications['collection']} observed after collection, "
        f"{publications['recovery']} recovered later, "
        f"{publications['unrecorded']} unrecorded, "
        f"{publications['unverified']} unverified, "
        f"{publications['not_applicable']} without a tape due to the byte cap."
    )


def due_sessions(now):
    calendar = schedule("2026-11-30", "2027-06-01")
    if len(calendar) != FORWARD_SESSION_COUNT:
        raise ValueError("Forward calendar no longer matches the registration")
    return calendar[calendar.close <= now - timedelta(minutes=20)]


def archive_status(root, now):
    root = _check(root, collection=True)
    due = due_sessions(now)
    latest = "none" if due.empty else due.index[-1].date().isoformat()
    print(f"Latest due exchange session: {latest} ({len(due)}/{FORWARD_SESSION_COUNT} due)")
    active_due = due.iloc[1:]
    active_due = active_due[active_due.close - active_due.open == timedelta(minutes=390)]

    verifiers = {
        "opening-structure-observer": (BAR_ARCHIVE, lambda _: check_bar_archive(root, now, due)),
        "forward-calendar-quotes": (QUOTE_ARCHIVE, lambda path: check_calendar_quotes(path, due)),
        "huber-account-active": (active.ARCHIVE, lambda path: check_active(path, active_due)),
    }
    status = {}
    for job, (relative, verify) in verifiers.items():
        try:
            path = archive_path(root, relative)
        except (OSError, ValueError) as error:
            print(f"{relative.name} coverage check failed: {error}")
            status[job] = None
            continue
        try:
            status[job] = not verify(path)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            print(f"{relative.name} coverage check failed: {error}")
            status[job] = False
    report_active_receipt_coverage(root, active_due)
    return status


def check_archive(root, now):
    return int(not all(archive_status(root, now).values()))


def launchd_fields(root, job):
    label = f"org.tradingbuddy.{job}"
    service = f"gui/{os.getuid()}/{label}"
    try:
        result = subprocess.run(
            ["launchctl", "print", service],
            capture_output=True,
            text=True,
            timeout=5,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        print(f"{label}: launchd status unavailable")
        return None
    fields = dict(re.findall(r"^\t([^\t\n]+?) = ([^\n]+)$", result.stdout, re.MULTILINE))
    if fields.get("working directory") != str(root.resolve()):
        print(f"{label}: launchd working directory does not match selected archive")
        return None
    return service, fields


def run_count(fields):
    count = fields.get("runs", "")
    return int(count) if count.isdecimal() else None


def retry_collection(root, now, status):
    final_open = schedule("2027-06-01", "2027-06-01").open.iloc[0]
    waiting = {}
    for job in COLLECTORS:
        if status[job] is not False:
            continue
        if job == "opening-structure-observer" and now >= final_open:
            print(f"{job}: use the registered endpoint workflow for bar recovery")
            continue
        info = launchd_fields(root, job)
        if info is None:
            continue
        service, fields = info
        state, runs = fields.get("state"), run_count(fields)
        if state in ACTIVE_STATES:
            waiting[job] = runs
            continue
        if state != "not running" or runs is None:
            print(f"{job}: cannot confirm an idle collector and its run count")
            continue
        try:
            subprocess.run(
                ["launchctl", "kickstart", service],
                capture_output=True,
                timeout=10,
                check=True,
            )
        except (OSError, subprocess.SubprocessError):
            print(f"{job}: launchd retry request failed")
            continue
        print(f"{job}: requested one collection retry")
        waiting[job] = runs + 1

    if not waiting:
        return status
    deadline = time.monotonic() + WAIT_SECONDS
    while waiting and (remaining := deadline - time.monotonic()) > 0:
        time.sleep(min(5, remaining))
        for job, minimum_runs in list(waiting.items()):
            info = launchd_fields(root, job)
            if info is None:
                continue
            _, fields = info
            runs = run_count(fields)
            if (
                fields.get("state") == "not running"
                and runs is not None
                and (minimum_runs is None or runs >= minimum_runs)
            ):
                del waiting[job]
    if waiting:
        print(f"Collector completion still unconfirmed: {', '.join(waiting)}")
    print("Rechecking forward archive after collection retry")
    return archive_status(root, now)


def check_launchd(root):
    if sys.platform != "darwin":
        print("Scheduler status unavailable outside macOS. Use --archive-only for archive checks.")
        return 1
    status = 0
    for job in JOBS:
        label = f"org.tradingbuddy.{job}"
        info = launchd_fields(root, job)
        if info is None:
            status = 1
            continue
        _, fields = info
        state = fields.get("state", "unknown state")
        exit_code = fields.get("last exit code")
        signal = fields.get("last terminating signal")
        if signal:
            outcome = f"last terminating signal {signal}"
            status = 1
        elif exit_code is not None and exit_code.lstrip("-").isdigit():
            outcome = f"last exit {exit_code}"
            status |= int(exit_code != "0")
        elif fields.get("runs") == "0" or state in ACTIVE_STATES:
            outcome = "awaiting first exit"
        else:
            outcome = "last exit unavailable"
            status = 1
        print(f"{label}: {state}, {outcome}")
    return status


def record_health_receipt(root, cutoff, initial, final, mode, scheduler, diagnostics):
    due = due_sessions(cutoff)
    session = due.index[-1].date().isoformat() if len(due) else None
    parent = root / RECEIPTS / (session or "before-first-session")
    if _check(parent, collection=True) != parent:
        raise ValueError("The health receipt directory contains a symlink")
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    finished = datetime.now(UTC)
    name = f"{finished:%Y%m%dT%H%M%S%fZ}-{uuid4().hex}.json"
    path = parent / name
    write_json(
        path,
        {
            "scope": "forward_collection_coverage",
            "session_date_et": session,
            "coverage_cutoff_at_utc": cutoff.isoformat(),
            "completed_at_utc": finished.isoformat(),
            "due_sessions": len(due),
            "mode": mode,
            "initial_archive_checks": initial,
            "final_archive_checks": final,
            "scheduler_checks_passed": scheduler,
            "status": "verified" if all(final.values()) and scheduler is not False else "failed",
            "diagnostics": diagnostics.splitlines(),
            "checker_sha256": sha256(Path(__file__)),
        },
    )
    print(f"Forward collection receipt: {path}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT, help="Deployment directory")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--archive-only", action="store_true", help="Skip macOS scheduler checks")
    mode.add_argument(
        "--retry-collection", action="store_true", help="Retry failed archive checks via launchd"
    )
    parser.add_argument("--write-receipt", action="store_true", help="Archive the coverage result")
    args = parser.parse_args()
    if args.retry_collection and sys.platform != "darwin":
        parser.error("collection retries require macOS launchd")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            parser.error(f"deployment directory does not exist: {root}")
        now = datetime.now(UTC)
        buffered = StringIO()
        scheduler = None
        with redirect_stdout(buffered) if args.write_receipt else nullcontext():
            initial = archive_status(root, now)
            final = retry_collection(root, now, initial) if args.retry_collection else initial
            if not args.archive_only and not args.retry_collection:
                scheduler = check_launchd(root) == 0
        if args.write_receipt:
            diagnostics = buffered.getvalue()
            print(diagnostics, end="")
            kind = "archive-only" if args.archive_only else "archive-and-scheduler"
            if args.retry_collection:
                kind = "retry-collection"
            record_health_receipt(root, now, initial, final, kind, scheduler, diagnostics)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    return int(not all(final.values()) or scheduler is False)


if __name__ == "__main__":
    raise SystemExit(main())
