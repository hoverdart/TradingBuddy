"""Compare read-only Alpaca paper market metadata with the installed NYSE calendar."""

import argparse
import base64
import json
import re
from datetime import UTC, date, datetime, time
from hashlib import sha256
from pathlib import Path

import requests
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.alpaca_trade_window import utc_timestamp
from tradingbuddy.research.registration import publish
from tradingbuddy.research.synthetic_session_control import SyntheticSessionClock
from tradingbuddy.strategies.replay import EASTERN

BASE = "https://paper-api.alpaca.markets/v3"
MARKET = "XNYS"
START, END = date(2026, 12, 4), date(2027, 1, 4)
EARLY_CLOSE, HOLIDAY = date(2026, 12, 24), date(2026, 12, 25)
ARCHIVE = Path("data/quarantine/paper-market-calendar-v1")
ATTEMPT = re.compile(r"\d{8}T\d{12}Z")
UNREADABLE = (OSError, ValueError, KeyError, TypeError, OverflowError)


def requested_evidence():
    session = SyntheticSessionClock.for_date(EARLY_CLOSE)
    if session is None:
        raise ValueError("The scheduled December 24 session is absent")
    projections = {
        "projected_halt_due": session.shutdown_due_at,
        "projected_early_close": session.closing,
        "projected_holiday": datetime.combine(HOLIDAY, time(10), EASTERN).astimezone(UTC),
    }
    return {
        "calendar": (
            f"{BASE}/calendar/{MARKET}",
            {"start": START.isoformat(), "end": END.isoformat(), "timezone": "UTC"},
        ),
        "current_clock": (f"{BASE}/clock", {"markets": "NYSE"}),
        **{
            name: (f"{BASE}/clock", {"markets": "NYSE", "time": instant.isoformat()})
            for name, instant in projections.items()
        },
    }


def capture(path, endpoint, params, credentials):
    requested = datetime.now(UTC)
    http_status, body, error = None, b"", None
    try:
        response = requests.get(
            endpoint,
            params=params,
            headers={
                "APCA-API-KEY-ID": credentials.key,
                "APCA-API-SECRET-KEY": credentials.secret,
                "Accept-Encoding": "identity",
            },
            timeout=(4, 8),
            allow_redirects=False,
        )
        received = datetime.now(UTC)
        http_status, body = response.status_code, response.content
    except requests.RequestException as failure:
        received = datetime.now(UTC)
        error = type(failure).__name__
    publish(
        safe_path(path),
        {
            "endpoint": endpoint,
            "request": params,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": received.isoformat(),
            "status": http_status,
            "error": error,
            "sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode("ascii"),
        },
    )


def read_receipt(path, endpoint, params):
    raw = safe_path(path).read_bytes()
    record = json.loads(raw)
    requested = utc_timestamp(record["requested_at_utc"])
    received = utc_timestamp(record["received_at_utc"])
    body = base64.b64decode(record["body"], validate=True)
    if (
        (record["endpoint"], record["request"]) != (endpoint, params)
        or received < requested
        or record["sha256"] != sha256(body).hexdigest()
    ):
        raise ValueError("Paper market metadata receipt provenance disagrees")
    if record["status"] != 200 or record["error"] is not None:
        raise ValueError(
            f"Paper market metadata request returned {record['error'] or record['status']}"
        )
    return json.loads(body), requested, received, sha256(raw).hexdigest()


def local_sessions():
    calendar = schedule(START.isoformat(), END.isoformat())
    return {row.Index.date(): (row.open, row.close) for row in calendar.itertuples()}


def compare_calendar(payload, expected, *, start=START, end=END):
    if payload["market"]["mic"] != MARKET:
        raise ValueError("Unexpected market identity in the paper calendar")
    sessions = payload["calendar"]
    if not isinstance(sessions, list):
        raise ValueError("Expected a list of core sessions in the paper calendar")
    broker = {}
    for row in sessions:
        day = date.fromisoformat(row["date"])
        opening, closing = (utc_timestamp(row[value]) for value in ("core_start", "core_end"))
        if (
            day in broker
            or not start <= day <= end
            or opening >= closing
            or any(value.tz_convert(EASTERN).date() != day for value in (opening, closing))
        ):
            raise ValueError("Invalid or duplicate core session in the paper calendar")
        broker[day] = opening, closing
    missing = sorted(expected.keys() - broker.keys())
    unexpected = sorted(broker.keys() - expected.keys())
    paired = sorted(broker.keys() & expected.keys())
    mismatched = [day for day in paired if broker[day] != expected[day]]
    return {
        "matching_sessions": len(paired) - len(mismatched),
        "missing_sessions": [day.isoformat() for day in missing],
        "unexpected_sessions": [day.isoformat() for day in unexpected],
        "different_hours": {
            day.isoformat(): {
                "paper_utc": [value.isoformat() for value in broker[day]],
                "local_utc": [value.isoformat() for value in expected[day]],
            }
            for day in mismatched
        },
        "early_closes": {
            day.isoformat(): broker[day][1].isoformat()
            for day in paired
            if day not in mismatched and broker[day][1].tz_convert(EASTERN).time() < time(16)
        },
        "agrees": not (missing or unexpected or mismatched),
    }


def compare_clock(payload, params, requested, received, expected):
    (row,) = payload["clocks"]
    if row["market"]["mic"] != MARKET or type(row["is_market_day"]) is not bool:
        raise ValueError("Unexpected market identity or day flag in the paper clock")
    phase = row["phase"]
    if phase not in {"closed", "overnight", "pre", "core", "lunch", "post"}:
        raise ValueError("Unknown paper market phase")
    at = utc_timestamp(row["timestamp"])
    simulated_time = params.get("time")
    if simulated_time is not None:
        clock_basis = "requested_projection"
        time_agrees = at == utc_timestamp(simulated_time)
    else:
        clock_basis = "observed_current"
        time_agrees = requested <= at <= received

    day = at.tz_convert(EASTERN).date()
    position = expected.get(day)
    next_open = min((start for start, _ in expected.values() if start > at), default=None)
    next_close = min((end for _, end in expected.values() if end > at), default=None)
    paper_open = utc_timestamp(row["next_market_open"])
    paper_close = utc_timestamp(row["next_market_close"])
    in_calendar = START <= day <= END and next_open is not None and next_close is not None
    checks = {
        "clock_time_agrees": time_agrees,
        "within_reference_coverage": in_calendar,
        "market_day_agrees": in_calendar and row["is_market_day"] == (position is not None),
        "core_session_agrees": in_calendar
        and (phase == "core") == (position is not None and position[0] <= at < position[1]),
        "next_open_agrees": next_open is not None and paper_open == next_open,
        "next_close_agrees": next_close is not None and paper_close == next_close,
    }
    return {
        "clock_basis": clock_basis,
        "timestamp_utc": at.isoformat(),
        "session_date_et": day.isoformat(),
        "paper_phase": phase,
        "paper_market_day": row["is_market_day"],
        "paper_next_open_utc": paper_open.isoformat(),
        "paper_next_close_utc": paper_close.isoformat(),
        "checks": checks,
        "agrees": all(checks.values()),
    }


def audit(directory, requests_by_name):
    expected = local_sessions()
    sources = {}
    for name, (endpoint, params) in requests_by_name.items():
        try:
            raw, requested, received, digest = read_receipt(
                directory / f"{name}.json", endpoint, params
            )
            if name == "calendar":
                result = compare_calendar(raw, expected)
            else:
                result = compare_clock(raw, params, requested, received, expected)
            sources[name] = {
                **result,
                "received_at_utc": received.isoformat(),
                "receipt_sha256": digest,
            }
        except UNREADABLE as error:
            sources[name] = {"agrees": False, "error": str(error)}
    return {
        "scope": "read_only_paper_market_calendar",
        "market": MARKET,
        "calendar_start_et": START.isoformat(),
        "calendar_end_et": END.isoformat(),
        "status": "agrees"
        if all(result["agrees"] for result in sources.values())
        else "unresolved",
        "sources": sources,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "verify"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--attempt")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        if args.mode == "verify" and (not args.attempt or not ATTEMPT.fullmatch(args.attempt)):
            raise ValueError("Verification requires the UTC capture attempt identifier")
        if args.mode == "capture" and args.attempt:
            raise ValueError("Capture creates a new attempt")
        attempt = args.attempt or datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        directory = safe_path(root / ARCHIVE / attempt)
        evidence = requested_evidence()
        if args.mode == "capture":
            credentials = Credentials.from_environment()
            directory.mkdir(mode=0o700, parents=True)
            for name, (endpoint, params) in evidence.items():
                capture(directory / f"{name}.json", endpoint, params, credentials)
        elif not directory.is_dir():
            raise ValueError("The requested capture attempt does not exist")
        report = audit(directory, evidence)
        publish(safe_path(directory / "report.json"), report)
    except (*UNREADABLE, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    print(f"Paper market metadata attempt: {attempt}")
    return int(report["status"] != "agrees")


if __name__ == "__main__":
    raise SystemExit(main())
