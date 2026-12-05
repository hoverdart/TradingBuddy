"""Audit the event-time coverage of the registered XLF SIP active-interval tape."""

import argparse
import gzip
import json
import zlib
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from itertools import chain, groupby
from pathlib import Path

import collect_huber_active as active
import pandas as pd
from check_forward_health import DEFAULT_ROOT, active_quote_pages, active_request, due_sessions
from collect_huber_active_receipts import checked
from opening_quote_clock import MINUTE, checkpoint_cadence

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish, verify_bindings

ARCHIVE = Path("data/quarantine/huber-active-quote-clock-v1")
REGISTRATION = "huber-account-v1"


def project_minutes(records, start, end):
    previous = start
    at_expiry = 0
    by_minute = {}
    for minute, group in groupby(records, key=lambda row: row[0].floor("min")):
        if not previous <= minute <= end:
            raise ValueError("Active SIP quote minutes are outside the ordered request")
        previous = minute
        evidence = list(group)
        if minute == end:
            if any(stamp != end for stamp, _ in evidence):
                raise ValueError("Active SIP quote is after expiry")
            at_expiry = len(evidence)
        else:
            by_minute[minute] = evidence
    intervals = [
        {
            "minute_start_utc": minute.isoformat(),
            "minute_end_utc": (minute + MINUTE).isoformat(),
            **checkpoint_cadence(by_minute.get(minute, ()), minute + MINUTE, feed="sip"),
        }
        for minute in pd.date_range(start, end, freq="min", inclusive="left")
    ]
    return {
        "minutes": intervals,
        "records_at_exclusive_expiry": at_expiry,
        "active_records": sum(row["records"] for row in intervals),
        "latest_full_book_status_counts": dict(
            Counter(row["latest_event"]["status"] for row in intervals)
        ),
        "latest_price_status_counts": dict(
            Counter(row["latest_event_price_agreement"]["status"] for row in intervals)
        ),
    }


def audit_session(folder, timing):
    manifest = checked(folder / "manifest.json")
    if not manifest.is_file():
        return {"status": "missing_manifest"}
    raw = manifest.read_bytes()
    record = json.loads(raw)
    expected = active_request(timing)
    if record["params"] != expected:
        raise ValueError("Active SIP quote request differs from the registered interval")
    tape = checked(folder / "pages.gz")
    proof = {"request": expected, "manifest_sha256": sha256(raw).hexdigest()}
    if record.get("status") == "exceeds_limit":
        if record["limit"] != active.LIMIT or tape.exists():
            raise ValueError("Inconsistent active SIP byte-cap marker")
        return {**proof, "status": "exceeds_limit"}
    count, size = record["pages"], record["bytes"]
    if type(count) is not int or type(size) is not int or not 0 < 4 * count < size <= active.LIMIT:
        raise ValueError("Invalid active SIP page metadata")
    compressed = tape.read_bytes()
    checksum = sha256(compressed).hexdigest()
    if checksum != record["sha256"]:
        raise ValueError("Changed archived active SIP tape")
    start, end = (pd.Timestamp(expected[field]) for field in ("start", "end"))
    with gzip.GzipFile(fileobj=BytesIO(compressed)) as stream:
        pages = active_quote_pages(
            stream, count, size, start, end, expected["limit"], parse_float=Decimal
        )
        observations = chain.from_iterable(zip(stamps, rows, strict=True) for stamps, rows in pages)
        coverage = project_minutes(observations, start, end)
    return {
        **proof,
        "status": "verified" if coverage["active_records"] else "empty",
        "tape_sha256": checksum,
        "page_count": count,
        **coverage,
    }


def audit(root, repo, through, now):
    binding = verify_bindings(repo, REGISTRATION)
    binding_path = checked(repo / "research/registrations" / REGISTRATION / "bindings.json")
    binding_raw = binding_path.read_bytes()
    if json.loads(binding_raw) != binding:
        raise ValueError("Registration bindings changed during the audit")
    due = due_sessions(now).iloc[1:]
    due = due[due.close - due.open == timedelta(minutes=390)]
    if due.empty or through > due.index[-1].date():
        raise ValueError("Quote diagnostics require completed, due exchange sessions")
    sessions = {}
    for stamp, timing in due.iterrows():
        day = stamp.date()
        if day > through:
            break
        try:
            result = audit_session(checked(root / active.ARCHIVE / day.isoformat()), timing)
        except (OSError, EOFError, ValueError, TypeError, KeyError, zlib.error) as error:
            result = {"status": "invalid", "reason": str(error)}
        sessions[day.isoformat()] = result
    if not sessions:
        raise ValueError("No registered active-interval sessions are due through that date")
    return {
        "scope": "registered_active_quote_event_clock_coverage_only",
        "registration": REGISTRATION,
        "registration_bindings_sha256": sha256(binding_raw).hexdigest(),
        "through_session_et": through.isoformat(),
        "original_quote_receipts": "unobserved",
        "sessions": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive root")
        repo = Path(__file__).resolve().parents[1]
        report = audit(root, repo, args.through, datetime.now(UTC))
        incomplete = any(
            day["status"] in {"missing_manifest", "invalid"} for day in report["sessions"].values()
        )
        if not incomplete:
            publish(checked(root / ARCHIVE / args.through.isoformat() / "coverage.json"), report)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return int(incomplete)


if __name__ == "__main__":
    raise SystemExit(main())
