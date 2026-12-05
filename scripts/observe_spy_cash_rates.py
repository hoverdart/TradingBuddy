"""Archive timestamped official EFFR observations for SPY opening diagnostics."""

import argparse
import base64
import json
from datetime import UTC, date, datetime, timedelta
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import requests
from check_forward_coverage import DEFAULT_ROOT
from effr_source import NY_FED, current_rows
from observe_sector_distributions import capture_paths, parse_time
from probe_sector_quote_clock import checked_path

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-effr-observations-v1")
START, END = date(2026, 12, 4), date(2027, 2, 1)
EASTERN = ZoneInfo("America/New_York")
LOOKBACK = timedelta(days=14)


def request_parameters(session):
    return {
        "startDate": (session - LOOKBACK).isoformat(),
        "endDate": (session - timedelta(days=1)).isoformat(),
        "type": "rate",
    }


def verified_rows(record, session):
    parameters = request_parameters(session)
    if record["url"] != NY_FED or record["request"] != parameters:
        raise ValueError("Wrong EFFR observation request")
    started = parse_time(record["requested_at_utc"])
    received = parse_time(record["observed_at_utc"])
    if (
        not START <= session <= END
        or started.astimezone(EASTERN).date() != session
        or received < started
    ):
        raise ValueError("Inconsistent EFFR observation timestamps or partition")
    body = base64.b64decode(record["body"], validate=True)
    if sha256(body).hexdigest() != record["sha256"]:
        raise ValueError("Changed EFFR response body")
    if record["status_code"] != 200 or record["transport_error"] is not None:
        raise ValueError(f"EFFR response {record['transport_error'] or record['status_code']}")
    return current_rows(
        body, date.fromisoformat(parameters["startDate"]), date.fromisoformat(parameters["endDate"])
    )


def capture(archive, *, scheduled=False):
    started = datetime.now(UTC)
    day = started.astimezone(EASTERN).date()
    if not START <= day <= END or (scheduled and day.weekday() >= 5):
        return {"status": "outside_observation_window", "request_date_et": day.isoformat()}
    params = request_parameters(day)
    status, error, body, server_date, cache_age = None, None, b"", None, None
    try:
        response = requests.get(NY_FED, params=params, timeout=(5, 20), allow_redirects=False)
        received = datetime.now(UTC)
        status, body = response.status_code, response.content
        server_date, cache_age = response.headers.get("Date"), response.headers.get("Age")
    except requests.RequestException as failure:
        received = datetime.now(UTC)
        error = type(failure).__name__
    record = {
        "url": NY_FED,
        "request": params,
        "requested_at_utc": started.isoformat(),
        "observed_at_utc": received.isoformat(),
        "status_code": status,
        "transport_error": error,
        "http_date": server_date,
        "http_age": cache_age,
        "sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode("ascii"),
    }
    filename = checked_path(
        archive / day.isoformat() / f"{started:%H%M%S%fZ}-{uuid4().hex}" / "EFFR.json"
    )
    publish(filename, record)
    result = {"request_date_et": day.isoformat(), "observed_at_utc": received.isoformat()}
    try:
        rows = verified_rows(record, day)
    except (InvalidOperation, KeyError, TypeError, ValueError) as failure:
        return {**result, "status": "incomplete", "error": str(failure)}
    return {**result, "status": "captured", "latest_effective_date": max(rows).isoformat()}


def rate_versions(samples):
    previous, versions, last_seen = {}, {}, None
    for seen, day, rates, digest in sorted(samples, key=lambda sample: sample[0]):
        if seen == last_seen:
            raise ValueError("Indistinguishable EFFR response receipts")
        lower, upper = day - LOOKBACK, day - timedelta(days=1)
        compared = {
            effective for effective in previous if lower <= effective <= upper
        } | rates.keys()
        for effective in sorted(compared):
            value = rates.get(effective)
            if value == previous.get(effective):
                continue
            versions.setdefault(effective, []).append(
                {
                    "available_at_utc": seen.isoformat(),
                    "percent_rate": str(value[0]) if value else None,
                    "revision_indicator": value[1] if value else None,
                    "source_sha256": digest,
                }
            )
            previous[effective] = value
        last_seen = seen
    return versions


def latest_before(versions, cutoff):
    for day, changes in sorted(versions.items(), reverse=True):
        visible = [change for change in changes if parse_time(change["available_at_utc"]) <= cutoff]
        if visible and visible[-1]["percent_rate"] is not None:
            return {"effective_date": day.isoformat(), **visible[-1]}
    return None


def audit(archive, as_of, *, include_receipt_hashes=False):
    as_of = utc(as_of)
    samples, failures = [], []
    receipt_hashes = {}
    for path in capture_paths(archive):
        if path.name != "EFFR.json":
            raise ValueError("Unexpected file in EFFR observation archive")
        raw = checked_path(path).read_bytes()
        record = json.loads(raw)
        seen = parse_time(record["observed_at_utc"])
        if seen > as_of:
            continue
        day = date.fromisoformat(path.parents[1].name)
        try:
            rows = verified_rows(record, day)
        except (InvalidOperation, KeyError, TypeError, ValueError) as error:
            failures.append({"observed_at_utc": seen.isoformat(), "error": str(error)})
            continue
        samples.append((seen, day, rows, record["sha256"]))
        if include_receipt_hashes:
            receipt_hashes[seen.isoformat()] = sha256(raw).hexdigest()
    versions = rate_versions(samples)
    if include_receipt_hashes:
        for changes in versions.values():
            for change in changes:
                change["source_receipt_sha256"] = receipt_hashes[change["available_at_utc"]]
    openings = {}
    calendar = schedule(START.isoformat(), END.isoformat())
    for row in calendar.itertuples():
        day = row.Index.date()
        cutoff = row.open + timedelta(minutes=2)
        latest = latest_before(versions, min(as_of, cutoff))
        openings[day.isoformat()] = {
            "cutoff_utc": cutoff.isoformat(),
            "cutoff_elapsed": as_of >= cutoff,
            "latest_rate_observed": latest,
            "calendar_day_age": (day - date.fromisoformat(latest["effective_date"])).days
            if latest
            else None,
            "same_day_responses_by_cutoff": sum(
                seen.astimezone(EASTERN).date() == day and seen <= cutoff
                for seen, _, _, _ in samples
            ),
        }
    return {
        "scope": "observed_effr_benchmark_publication",
        "as_of_utc": as_of.isoformat(),
        "successful_responses": len(samples),
        "failed_responses": failures,
        "openings": openings,
        "versions": {day.isoformat(): changes for day, changes in versions.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--scheduled", action="store_true")
    parser.add_argument("--as-of", type=parse_time)
    args = parser.parse_args()
    if (args.mode == "audit" and args.scheduled) or (args.mode == "capture" and args.as_of):
        parser.error("--scheduled applies to capture and --as-of applies to audit")
    try:
        archive = checked_path(_check(args.root, collection=True) / ARCHIVE)
        if args.mode == "capture":
            report = capture(archive, scheduled=args.scheduled)
        else:
            report = audit(archive, args.as_of or datetime.now(UTC))
        print(json.dumps(report, indent=2))
        return int(report.get("status") == "incomplete")
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
