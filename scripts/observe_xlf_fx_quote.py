"""Archive one indicative GBP/USD quote with its provider and local receipt clocks."""

import argparse
import base64
import json
import re
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path

import requests
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/xlf-fx-receipt-v1")
URL = "https://www.live-rates.com/rates"
PAIR = "GBP/USD"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
FRESHNESS_WINDOW = timedelta(seconds=5)
REQUEST_LEAD = timedelta(seconds=2)


def cutoff_for(session):
    day = session.isoformat()
    calendar = schedule(day, day)
    if len(calendar) != 1:
        raise ValueError("The requested date must be an exchange session")
    return calendar.open.iloc[0].to_pydatetime() + timedelta(minutes=30)


def read_quote(body):
    payload = json.loads(body)
    if not isinstance(payload, list):
        raise ValueError("FX endpoint returned an unexpected response")
    selected = [row for row in payload if isinstance(row, dict) and row.get("currency") == PAIR]
    if len(selected) != 1:
        raise ValueError("Expected a single GBP/USD observation")
    row = selected[0]
    if not isinstance(row["timestamp"], str) or not re.fullmatch(r"[0-9]{13}", row["timestamp"]):
        raise ValueError("The quote timestamp must be a Unix millisecond string")
    event = EPOCH + timedelta(milliseconds=int(row["timestamp"]))
    bid, ask = Decimal(row["bid"]), Decimal(row["ask"])
    return event, bid, ask


def assess_quote(body, received, cutoff=None):
    event, bid, ask = read_quote(body)
    assessed_at = received if cutoff is None else cutoff
    if event > received:
        status = "provider_time_after_receipt"
    elif received > assessed_at:
        status = "received_after_cutoff"
    elif assessed_at - event > FRESHNESS_WINDOW:
        status = "outside_five_second_window"
    elif not (bid.is_finite() and ask.is_finite() and 0 < bid <= ask):
        status = "unusable_quote"
    else:
        status = "two_sided_by_cutoff" if cutoff else "two_sided_at_receipt"
    return {
        "status": status,
        "provider_event_at_utc": event.isoformat(),
        "received_at_utc": received.isoformat(),
        "cutoff_at_utc": cutoff.isoformat() if cutoff else None,
        "quote_age_at_receipt_ms": (received - event) / timedelta(milliseconds=1),
        "quote_age_at_assessment_ms": (assessed_at - event) / timedelta(milliseconds=1),
    }


def fetch_quote(directory, cutoff):
    if cutoff is not None:
        now = datetime.now(UTC)
        if not cutoff - timedelta(minutes=1) <= now < cutoff:
            raise ValueError("Start the observation in the minute before the cutoff")
        request_at = cutoff - REQUEST_LEAD
        while now < request_at:
            time.sleep(min(1, (request_at - now).total_seconds()))
            now = datetime.now(UTC)
    requested = datetime.now(UTC)
    if cutoff is not None and requested >= cutoff:
        raise ValueError("Observation launch missed the cutoff")
    response = requests.get(URL, timeout=8, allow_redirects=False)
    received = datetime.now(UTC)
    if received < requested:
        raise ValueError("Local clock regressed during the request")
    if response.status_code != 200:
        raise ValueError(f"Public FX endpoint returned HTTP {response.status_code}")
    body = response.content
    path = safe_path(directory / f"{received:%Y%m%dT%H%M%S%fZ}.json")
    publish(
        path,
        {
            "source_url": URL,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": received.isoformat(),
            "sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode("ascii"),
        },
    )
    return path


def verify_archive(path, cutoff, *, available_by=None):
    receipt = safe_path(path).read_bytes()
    record = json.loads(receipt)
    received = utc(datetime.fromisoformat(record["received_at_utc"]))
    if available_by is not None and received > utc(available_by):
        return None
    body = base64.b64decode(record["body"], validate=True)
    if record["source_url"] != URL or record["sha256"] != sha256(body).hexdigest():
        raise ValueError("Archived FX request or body checksum disagrees")
    request_at = record.get("requested_at_utc")
    if request_at is None and cutoff is not None:
        raise ValueError("A cutoff observation requires the local request timestamp")
    if request_at is not None:
        requested = utc(datetime.fromisoformat(request_at))
        if requested > received:
            raise ValueError("Archived FX request timestamp is after its receipt")
        if cutoff is not None and not cutoff - timedelta(minutes=1) <= requested < cutoff:
            raise ValueError("Archived FX request must begin in the minute before the cutoff")
    return {
        "scope": "indicative_fx_quote_observation_only",
        "provider": "Live-Rates",
        "pair": PAIR,
        "source_receipt_sha256": sha256(receipt).hexdigest(),
        **assess_quote(body, received, cutoff),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    scope = parser.add_mutually_exclusive_group(required=True)
    scope.add_argument("--session", type=date.fromisoformat)
    scope.add_argument("--preflight", action="store_true")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--reuse", help="Use an existing attempt name without requesting data")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        cutoff = cutoff_for(args.session) if args.session else None
        directory = safe_path(
            root / ARCHIVE / (args.session.isoformat() if cutoff else "preflight")
        )
        if args.reuse:
            if not re.fullmatch(r"\d{8}T\d{12}Z", args.reuse):
                raise ValueError("Unexpected FX observation attempt name")
            path = safe_path(directory / f"{args.reuse}.json")
        else:
            path = fetch_quote(directory, cutoff)
        result = verify_archive(path, cutoff)
        result["session_date_et"] = args.session.isoformat() if args.session else None
        destination = safe_path(path.with_name(f"{path.stem}-check.json"))
        publish(destination, result)
    except (
        OSError,
        KeyError,
        TypeError,
        ValueError,
        requests.RequestException,
        InvalidOperation,
    ) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    print(f"FX observation receipt: {destination}")
    return int(result["status"] not in {"two_sided_by_cutoff", "two_sided_at_receipt"})


if __name__ == "__main__":
    raise SystemExit(main())
