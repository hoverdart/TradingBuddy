"""Measure joint quote availability from a SIP archive or a single live IEX batch."""

import argparse
import base64
import hashlib
import json
import time
from datetime import UTC, date, datetime, timedelta
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import requests
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import ARCHIVE as SIP_ARCHIVE
from check_sector_data_pilot import (
    NEW_YORK,
    SYMBOLS,
    archived_pages,
    market_rows,
    pilot_window,
    requests_for,
    timestamp,
    usable_quote,
)
from probe_iex_quote_freshness import DRILL_DATA_AGE_MS, URL

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256, write_json

ARCHIVE = Path("data/quarantine/sector-quote-clock-v1")
PARAMETERS = {"symbols": ",".join(SYMBOLS), "feed": "iex"}
MAX_AGE = timedelta(milliseconds=DRILL_DATA_AGE_MS)
WINDOW = timedelta(seconds=5)
PILOT_COVERAGE_HASH = "c83ce8bee55e857af5cae315b545c2dab0aa81c63b7d951851f5918c5ac43b29"


def checked_path(path):
    if _check(path, collection=True) != path:
        raise ValueError(f"Symlink in sector quote evidence: {path.name}")
    return path


def observation(row, event, cutoff):
    age = cutoff - event
    if age < timedelta(0):
        status = "future"
    elif not usable_quote(row):
        status = "unusable"
    elif age > MAX_AGE:
        status = "stale"
    else:
        status = "present"
    return {
        "status": status,
        "event_at_utc": event.isoformat(),
        "age_ms": age / timedelta(milliseconds=1),
    }


def joint_event_time(rows, cutoff):
    result = {}
    for symbol in SYMBOLS:
        visible = [(event, row) for event, row in rows[symbol] if event <= cutoff]
        if not visible:
            result[symbol] = {"status": "missing"}
            continue
        latest = max(event for event, _ in visible)
        at_latest = [row for event, row in visible if event == latest]
        result[symbol] = observation(at_latest[0], latest, cutoff)
        if any(row != at_latest[0] for row in at_latest[1:]):
            result[symbol]["status"] = "ambiguous"
    return result


def cohort_status(rows, *, symbols=SYMBOLS):
    passing = sum(row["status"] == "present" for row in rows.values())
    return {"all_present": passing == len(symbols), "present": passing, "symbols": rows}


def historical():
    root = _check(SIP_ARCHIVE, collection=True)
    manifest = checked_path(root / "coverage.json")
    if sha256(manifest) != PILOT_COVERAGE_HASH:
        raise ValueError("Changed coverage manifest from the sector pilot")
    coverage = json.loads(manifest.read_bytes())
    tape = checked_path(root / "opening-quotes.json")
    digest = sha256(tape)
    if digest != coverage["source_hashes"]["opening-quotes"]:
        raise ValueError("Changed SIP quote archive from the sector pilot")
    sessions, mark = pilot_window()
    _, kind, parameters = next(
        row for row in requests_for(sessions, mark) if row[0] == "opening-quotes"
    )
    raw_rows = market_rows(archived_pages(tape, kind, parameters, None), "quotes")
    rows = {}
    for symbol in SYMBOLS:
        if any(not mark <= event <= mark + WINDOW for event, _ in raw_rows[symbol]):
            raise ValueError("Historical quote lies outside the original request")
        rows[symbol] = [(event, row) for event, row in raw_rows[symbol] if event < mark + WINDOW]
    return {
        "feed": "sip",
        "session_date_et": str(mark.tz_convert(NEW_YORK).date()),
        "original_receipt_times": "unknown",
        "quote_archive_sha256": digest,
        "cutoffs": {
            str(seconds): cohort_status(joint_event_time(rows, mark + timedelta(seconds=seconds)))
            for seconds in range(1, 6)
        },
    }


def session_bounds(session):
    calendar = schedule(session.isoformat(), session.isoformat())
    if len(calendar) != 1:
        raise ValueError("Session date is absent from the exchange calendar")
    opening = calendar.open.iloc[0].to_pydatetime()
    mark = opening + timedelta(minutes=2)
    return opening, mark + timedelta(seconds=1), mark + WINDOW


def scheduled_folder(root, session):
    return checked_path(root / ARCHIVE / session.isoformat())


def quote_batch(body, received, opening=None, *, symbols=SYMBOLS):
    quotes = json.loads(body)["quotes"]
    if not isinstance(quotes, dict) or set(quotes) - set(symbols):
        raise ValueError("Unexpected symbols or invalid IEX quote envelope")
    rows = {}
    for symbol in symbols:
        row = quotes.get(symbol)
        if row is None:
            rows[symbol] = {"status": "missing"}
            continue
        if not isinstance(row, dict):
            rows[symbol] = {"status": "invalid"}
            continue
        try:
            event = timestamp(row)
        except (KeyError, OverflowError, TypeError, ValueError):
            rows[symbol] = {"status": "invalid"}
            continue
        rows[symbol] = observation(row, event, received)
        if opening is not None and event < opening:
            rows[symbol]["status"] = "before_regular_open"
    return cohort_status(rows, symbols=symbols)


def verify_capture(path, session):
    source = json.loads(checked_path(path).read_bytes())
    bounds = session_bounds(session) if session is not None else None
    return inspect_capture(source, session, bounds=bounds)


def inspect_capture(source, session, *, bounds=None, symbols=SYMBOLS):
    raw = base64.b64decode(source["body"], validate=True)
    digest = hashlib.sha256(raw).hexdigest()
    started = utc(datetime.fromisoformat(source["requested_at_utc"]))
    received = utc(datetime.fromisoformat(source["received_at_utc"]))
    if (
        source["endpoint"] != URL
        or source["parameters"] != batch_parameters(symbols)
        or source["sha256"] != digest
        or source["planned_session_date_et"] != (session.isoformat() if session else None)
        or received < started
    ):
        raise ValueError("Sector IEX capture provenance mismatch")
    opening = None
    on_time = False
    if bounds is not None:
        opening, earliest, deadline = bounds
        on_time = earliest <= started < deadline and received <= deadline
    batch = None
    error = source["transport_error"]
    if source["http_status"] == 200:
        try:
            batch = quote_batch(raw, received, opening, symbols=symbols)
        except (KeyError, ValueError, UnicodeError):
            error = "invalid_quote_response"
    return {
        "feed": "iex",
        "session_date_et": source["planned_session_date_et"],
        "requested_at_utc": started.isoformat(),
        "received_at_utc": received.isoformat(),
        "receipt_date_et": received.astimezone(ZoneInfo(NEW_YORK)).date().isoformat(),
        "response_sha256": digest,
        "http_status": source["http_status"],
        "error": error,
        "on_time": on_time if bounds is not None else None,
        "qualified": bool(on_time and batch and batch["all_present"]),
        "batch": batch,
    }


def batch_parameters(symbols):
    return {**PARAMETERS, "symbols": ",".join(symbols)}


def request_capture(session, credentials, started, *, symbols=SYMBOLS):
    parameters = batch_parameters(symbols)
    status, body, error = None, b"", None
    try:
        response = requests.get(
            URL,
            params=parameters,
            headers={
                "APCA-API-KEY-ID": credentials.key,
                "APCA-API-SECRET-KEY": credentials.secret,
                "Accept-Encoding": "identity",
            },
            allow_redirects=False,
            timeout=(2, 3),
        )
        received = datetime.now(UTC)
        status, body = response.status_code, response.content
    except requests.RequestException as failure:
        received = datetime.now(UTC)
        error = type(failure).__name__
    return {
        "endpoint": URL,
        "parameters": parameters,
        "planned_session_date_et": session.isoformat() if session else None,
        "requested_at_utc": started.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": status,
        "transport_error": error,
        "transport_version": version("requests"),
        "body": base64.b64encode(body).decode("ascii"),
        "sha256": hashlib.sha256(body).hexdigest(),
    }


def capture(root, session, *, wait=False):
    if session:
        _, earliest, deadline = session_bounds(session)
        folder = scheduled_folder(root, session)
        path = folder / "capture.json"
        if checked_path(path).exists():
            return verify_capture(path, session)
        delay = (earliest - datetime.now(UTC)).total_seconds()
        if wait and 0 < delay <= 65:
            time.sleep(delay)
        if not earliest <= datetime.now(UTC) < deadline:
            raise ValueError("Outside the declared sector quote request window")
    else:
        folder = checked_path(root / ARCHIVE / "preflight" / uuid4().hex)
        path = folder / "capture.json"
    credentials = Credentials.from_environment()
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    started = datetime.now(UTC)
    if session and not earliest <= started < deadline:
        raise ValueError("Local setup consumed the sector quote request window")
    write_json(path, request_capture(session, credentials, started))
    return verify_capture(path, session)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("historical", "preflight", "capture", "verify"))
    parser.add_argument("--session", type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--wait", action="store_true", help="Allow launch a minute before capture")
    args = parser.parse_args()
    if args.mode in ("capture", "verify") and args.session is None:
        parser.error("A scheduled capture or verification requires --session")
    if args.mode in ("preflight", "historical") and args.session is not None:
        parser.error("Historical audit and transport preflight use separate clocks")
    if args.wait and args.mode != "capture":
        parser.error("--wait applies only to scheduled capture")
    try:
        if args.mode == "historical":
            print(json.dumps(historical(), indent=2))
            return 0
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        if args.mode == "verify":
            report = verify_capture(
                scheduled_folder(root, args.session) / "capture.json", args.session
            )
        else:
            report = capture(root, args.session, wait=args.wait)
        print(json.dumps(report, indent=2))
        if args.mode == "preflight":
            return 0 if report["batch"] is not None else 3
        return 0 if report["qualified"] else 3
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
