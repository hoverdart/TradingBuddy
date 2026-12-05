"""Archive sponsor responses and reconstruct observable distribution versions."""

import argparse
import base64
import hashlib
import json
from collections import Counter
from datetime import UTC, datetime
from decimal import InvalidOperation
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import requests
from audit_sector_distributions import SOURCE, issuer_request, parse_issuer_payments
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import SYMBOLS
from probe_sector_quote_clock import checked_path

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import write_json

ARCHIVE = Path("data/quarantine/sector-distribution-observations-v1")
SPY_ARCHIVE = Path("data/quarantine/spy-distribution-observations-v1")
SPY_SYMBOLS = ("SPY",)
START, END = "2026-12-04", "2027-01-06"
EX_START, EX_END = "2026-12-01", "2026-12-31"
EASTERN = ZoneInfo("America/New_York")


def parse_time(value):
    return utc(datetime.fromisoformat(value))


def rows_from_capture(record, symbol):
    if record["url"] != SOURCE or record["request"] != issuer_request(symbol):
        raise ValueError(f"Unexpected issuer request for {symbol}")
    received = parse_time(record["observed_at_utc"])
    if received < parse_time(record["requested_at_utc"]):
        raise ValueError(f"Backward clock in issuer observation for {symbol}")
    body = base64.b64decode(record["body"], validate=True)
    if hashlib.sha256(body).hexdigest() != record["sha256"]:
        raise ValueError(f"Changed issuer response for {symbol}")
    if record["status_code"] != 200 or record["transport_error"] is not None:
        return None
    return parse_issuer_payments(body, symbol, EX_START, EX_END)


def fetch_symbol(symbol):
    request = issuer_request(symbol)
    status, error, body = None, None, b""
    started = datetime.now(UTC)
    try:
        response = requests.get(SOURCE, params=request, timeout=(5, 12), allow_redirects=False)
        received = datetime.now(UTC)
        status, body = response.status_code, response.content
    except requests.RequestException as failure:
        received = datetime.now(UTC)
        error = type(failure).__name__
    return {
        "url": SOURCE,
        "request": request,
        "requested_at_utc": started.isoformat(),
        "observed_at_utc": received.isoformat(),
        "status_code": status,
        "transport_error": error,
        "sha256": hashlib.sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode("ascii"),
    }


def capture(archive, *, scheduled=False, symbols=SYMBOLS):
    now = datetime.now(UTC)
    day = now.astimezone(EASTERN).date().isoformat()
    if not START <= day <= END:
        return {"status": "outside_observation_window", "capture_date_et": day}
    if scheduled:
        today = schedule(day, day)
        if today.empty or now < today.close.iloc[0]:
            return {"status": "outside_scheduled_collection", "capture_date_et": day}
    folder = checked_path(archive / day / f"{now:%H%M%S%fZ}-{uuid4().hex}")
    folder.mkdir(mode=0o700, parents=True)
    results = {}
    for symbol in symbols:
        record = fetch_symbol(symbol)
        write_json(folder / f"{symbol}.json", record)
        try:
            rows = rows_from_capture(record, symbol)
            if rows is None:
                results[symbol] = {"error": record["transport_error"] or record["status_code"]}
            else:
                results[symbol] = {"december_records": len(rows)}
        except (KeyError, TypeError, InvalidOperation, ValueError) as error:
            results[symbol] = {"error": str(error)}
    status = "incomplete" if any("error" in entry for entry in results.values()) else "captured"
    return {"status": status, "capture_date_et": day, "symbols": results}


def _record_versions(observations):
    history, previous, updated_at = {}, {}, None
    for receipt, rows, digest in sorted(observations, key=lambda row: row[0]):
        if receipt == updated_at:
            raise ValueError("Issuer observations share an indistinguishable receipt time")
        for ex in sorted(previous.keys() | rows.keys()):
            current = rows.get(ex)
            if current == previous.get(ex):
                continue
            history.setdefault(ex, []).append(
                {
                    "observed_at_utc": receipt.isoformat(),
                    "previous_complete_observation_at_utc": (
                        updated_at.isoformat() if updated_at else None
                    ),
                    "source_sha256": digest,
                    "issuer_record": (
                        None
                        if current is None
                        else {"payable_date": current[0], "exact_amount": str(current[1])}
                    ),
                }
            )
        previous, updated_at = rows, receipt
    return history


def capture_paths(archive):
    if not archive.exists():
        return
    for day in sorted(checked_path(archive).iterdir()):
        for run in sorted(checked_path(day).iterdir()):
            yield from sorted(checked_path(run).glob("*.json"))


def audit(archive, as_of, *, symbols=SYMBOLS, include_latest_receipt=False, include_receipts=False):
    cutoff = utc(as_of)
    observations = {symbol: [] for symbol in symbols}
    receipts = {symbol: {} for symbol in symbols}
    failed, complete_days = Counter(), {}
    for path in capture_paths(archive):
        raw = checked_path(path).read_bytes()
        record = json.loads(raw)
        seen = parse_time(record["observed_at_utc"])
        if seen > cutoff:
            continue
        day = path.parents[1].name
        if not START <= day <= END or path.stem not in observations:
            raise ValueError(f"Unexpected archive partition for {path.name}")
        if parse_time(record["requested_at_utc"]).astimezone(EASTERN).date().isoformat() != day:
            raise ValueError(f"Wrong archive session date for {path.name}")
        symbol = path.stem
        try:
            rows = rows_from_capture(record, symbol)
        except (KeyError, TypeError, InvalidOperation, ValueError):
            failed[symbol] += 1
            continue
        if rows is None:
            failed[symbol] += 1
            continue
        observations[symbol].append((seen, rows, record["sha256"]))
        if include_receipts:
            receipts[symbol][seen.isoformat()] = {
                "available_at_utc": seen.isoformat(),
                "source_sha256": record["sha256"],
                "source_receipt_sha256": hashlib.sha256(raw).hexdigest(),
            }
        complete_days.setdefault(day, set()).add(symbol)
    result = {
        "as_of_utc": cutoff.isoformat(),
        "successful_observations": {
            symbol: len(records) for symbol, records in observations.items()
        },
        "failed_observations": dict(failed),
        "funds_captured_by_day_et": {day: len(funds) for day, funds in complete_days.items()},
        "versions": {symbol: _record_versions(records) for symbol, records in observations.items()},
    }
    if include_receipts:
        result["successful_receipts"] = {
            symbol: {at: records[at] for at in sorted(records)}
            for symbol, records in receipts.items()
        }
    if include_latest_receipt:
        result["latest_successful_receipts"] = {}
        for symbol, records in observations.items():
            if records:
                received, _, digest = max(records, key=lambda row: row[0])
                result["latest_successful_receipts"][symbol] = {
                    "available_at_utc": received.isoformat(),
                    "source_sha256": digest,
                }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--cohort", choices=("sector", "spy"), default="sector")
    parser.add_argument("--as-of", type=parse_time)
    parser.add_argument("--scheduled", action="store_true")
    args = parser.parse_args()
    if (args.mode == "audit" and args.scheduled) or (args.mode == "capture" and args.as_of):
        parser.error("--scheduled applies to capture and --as-of applies to audit")
    try:
        relative, symbols = (
            (SPY_ARCHIVE, SPY_SYMBOLS) if args.cohort == "spy" else (ARCHIVE, SYMBOLS)
        )
        archive = checked_path(_check(args.root, collection=True) / relative)
        if args.mode == "capture":
            report = capture(archive, scheduled=args.scheduled, symbols=symbols)
        else:
            report = audit(archive, args.as_of or datetime.now(UTC), symbols=symbols)
        print(json.dumps(report, indent=2))
        return 1 if report.get("status") == "incomplete" else 0
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
