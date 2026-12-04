"""Timestamp local observations of the BLS and FRED monthly payroll series."""

import argparse
import base64
import csv
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import StringIO
from itertools import pairwise
from pathlib import Path

import requests
from audit_employment_quote_window import NEW_YORK, RELEASE, anchor
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/employment-release-publications-v1")
SERIES_MONTH = date(2026, 11, 1)
BLS_SERIES = "CES0000000001"
FRED_SERIES = "PAYEMS"
SOURCES = {
    "bls": (f"https://api.bls.gov/publicAPI/v2/timeseries/data/{BLS_SERIES}", {}),
    "fred": (
        "https://fred.stlouisfed.org/graph/fredgraph.csv",
        {"id": FRED_SERIES, "cosd": "2026-07-01", "coed": "2026-12-01"},
    ),
}
HTTP_METADATA = ("Date", "Age", "Last-Modified", "ETag")
UNREADABLE = (OSError, ValueError, KeyError, TypeError, InvalidOperation)


def month_values(entries):
    rows = {}
    for effective, value in entries:
        if effective.day != 1 or effective in rows:
            raise ValueError("Payroll observations require distinct month-start dates")
        if not isinstance(value, str):
            raise ValueError("Unexpected payroll observation representation")
        level = None if value in {"", ".", "-"} else Decimal(value)
        if level is not None and (not level.is_finite() or level <= 0):
            raise ValueError("Invalid payroll observation")
        rows[effective] = level
    if not any(value is not None for value in rows.values()):
        raise ValueError("No payroll observations in the source response")
    return rows


def read_bls(body):
    result = json.loads(body)
    if result["status"] != "REQUEST_SUCCEEDED":
        raise ValueError("BLS did not return a successful series payload")
    (series,) = result["Results"]["series"]
    if series["seriesID"] != BLS_SERIES:
        raise ValueError("Unexpected BLS payroll series")
    entries = []
    for row in series["data"]:
        period = row["period"]
        if period == "M13":
            continue
        if len(period) != 3 or period[0] != "M":
            raise ValueError("Unexpected BLS payroll period")
        entries.append((date(int(row["year"]), int(period[1:]), 1), row["value"]))
    return month_values(entries)


def read_fred(body):
    rows = csv.reader(StringIO(body.decode("utf-8-sig")))
    if next(rows, None) != ["observation_date", FRED_SERIES]:
        raise ValueError("Unexpected FRED payroll series header")
    return month_values((date.fromisoformat(day), value) for day, value in rows)


def capture(source, directory):
    endpoint, params = SOURCES[source]
    requested = datetime.now(UTC)
    status, body, error, metadata = None, b"", None, {}
    try:
        response = requests.get(endpoint, params=params, timeout=(4, 8), allow_redirects=False)
        received = datetime.now(UTC)
        status, body = response.status_code, response.content
        metadata = {key: response.headers[key] for key in HTTP_METADATA if key in response.headers}
    except requests.RequestException as failure:
        received = datetime.now(UTC)
        error = type(failure).__name__
    destination = safe_path(directory / f"{requested:%Y%m%dT%H%M%S%fZ}-{source}.json")
    publish(
        destination,
        {
            "source": source,
            "endpoint": endpoint,
            "request": params,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": received.isoformat(),
            "http_status": status,
            "http_metadata": metadata,
            "error": error,
            "sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode("ascii"),
        },
    )


def replay(record, source, received):
    endpoint, params = SOURCES[source]
    requested = utc(datetime.fromisoformat(record["requested_at_utc"]))
    body = base64.b64decode(record["body"], validate=True)
    if (
        (record["source"], record["endpoint"], record["request"]) != (source, endpoint, params)
        or requested.astimezone(NEW_YORK).date() != RELEASE
        or received < requested
        or record["sha256"] != sha256(body).hexdigest()
    ):
        raise ValueError("Payroll response provenance disagrees")
    if record["http_status"] != 200 or record["error"] is not None:
        raise ValueError(f"Payroll request returned {record['error'] or record['http_status']}")
    return read_bls(body) if source == "bls" else read_fred(body)


def audit_source(directory, source, as_of):
    samples, errors = [], []
    for path in sorted(directory.glob(f"*-{source}.json")):
        try:
            raw = safe_path(path).read_bytes()
            record = json.loads(raw)
            received = utc(datetime.fromisoformat(record["received_at_utc"]))
            if received > as_of:
                continue
            rows = replay(record, source, received)
            value = rows.get(SERIES_MONTH)
            latest_month = max(day for day, row in rows.items() if row is not None)
            samples.append(
                (
                    received,
                    {
                        "received_at_utc": received.isoformat(),
                        "latest_nonempty_month": latest_month.isoformat(),
                        "target_value": format(value.normalize(), "f")
                        if value is not None
                        else None,
                        "receipt_sha256": sha256(raw).hexdigest(),
                    },
                )
            )
        except UNREADABLE as failure:
            errors.append({"receipt": path.name, "reason": str(failure)})
    samples.sort(key=lambda item: item[0])
    if any(first[0] == second[0] for first, second in pairwise(samples)):
        raise ValueError("Indistinguishable payroll response receipt times")
    observations = [sample for _, sample in samples]
    first_target = last_missing = previous_value = None
    changes = []
    for observation in observations:
        value = observation["target_value"]
        if first_target is None:
            if value is None:
                last_missing = observation
            else:
                first_target = observation
        if value != previous_value:
            changes.append(observation)
            previous_value = value
    return {
        "successful_responses": len(observations),
        "latest_response": observations[-1] if observations else None,
        "first_response_with_target": first_target,
        "last_response_without_target_before_first": last_missing,
        "target_value_changes": changes,
        "errors": errors,
    }


def audit(directory, as_of):
    directory = safe_path(directory)
    as_of = utc(as_of)
    return {
        "scope": "local_payroll_series_receipt_observations",
        "scheduled_release_utc": anchor(RELEASE).isoformat(),
        "actual_bls_news_release_receipt": "unverified",
        "reference_month": SERIES_MONTH.isoformat(),
        "audited_at_utc": as_of.isoformat(),
        "sources": {source: audit_source(directory, source, as_of) for source in SOURCES},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        directory = safe_path(root / ARCHIVE / RELEASE.isoformat())
        if args.mode == "capture":
            if datetime.now(UTC).astimezone(NEW_YORK).date() != RELEASE:
                raise ValueError("The payroll collection is scoped to the scheduled release date")
            with ThreadPoolExecutor(max_workers=len(SOURCES)) as pool:
                list(pool.map(lambda source: capture(source, directory), SOURCES))
        report = audit(directory, datetime.now(UTC))
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
