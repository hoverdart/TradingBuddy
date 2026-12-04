"""Record whether the IEX SPY and XLF latest quotes reach the regular-session cutoff."""

import argparse
import base64
import json
import time
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import requests
from audit_employment_quote_window import RELEASE, SYMBOLS
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp, usable_quote
from observe_xlf_equity_quotes import unique_object
from observe_xlf_fx_quote import cutoff_for
from probe_iex_quote_freshness import URL

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/employment-entry-quotes-v1")
FEED = "iex"
PARAMETERS = {"symbols": ",".join(SYMBOLS), "feed": FEED}
COMPARISON = date(2026, 12, 11)
SESSIONS = {RELEASE: "scheduled_employment_release", COMPARISON: "comparison_friday"}
REQUEST_LEAD = timedelta(seconds=2)
LAUNCH_LEAD = timedelta(seconds=65)
OPENING_WINDOW = timedelta(minutes=30)
UNREADABLE = (OSError, ValueError, TypeError, KeyError, OverflowError)


def capture(path, session, *, cutoff=None):
    credentials = Credentials.from_environment()
    if cutoff is None and session is not None:
        cutoff = cutoff_for(session)
    if cutoff is not None:
        delay = cutoff - REQUEST_LEAD - datetime.now(UTC)
        if delay > LAUNCH_LEAD:
            raise ValueError("Outside the employment entry quote preparation window")
        if delay > timedelta(0):
            time.sleep(delay.total_seconds())
    requested = datetime.now(UTC)
    if cutoff is not None and not cutoff - REQUEST_LEAD <= requested < cutoff:
        raise ValueError("Outside the employment entry quote request window")
    status, body, error = None, b"", None
    try:
        response = requests.get(
            URL,
            params=PARAMETERS,
            headers={
                "APCA-API-KEY-ID": credentials.key,
                "APCA-API-SECRET-KEY": credentials.secret,
                "Accept-Encoding": "identity",
            },
            timeout=(2, 3),
            allow_redirects=False,
        )
        received = datetime.now(UTC)
        status, body = response.status_code, response.content
    except requests.RequestException as failure:
        received = datetime.now(UTC)
        error = type(failure).__name__
    publish(
        safe_path(path),
        {
            "endpoint": URL,
            "parameters": PARAMETERS,
            "session_date_et": session.isoformat() if session is not None else None,
            "request_started_at_utc": requested.isoformat(),
            "response_received_at_utc": received.isoformat(),
            "http_status": status,
            "transport_error": error,
            "body_sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode("ascii"),
        },
    )


def quote_observation(row, received, cutoff, *, session_open):
    if row is None:
        return {"status": "missing"}
    if not isinstance(row, dict) or not isinstance(row.get("t"), str):
        return {"status": "invalid"}
    try:
        event = timestamp(row)
    except UNREADABLE:
        return {"status": "invalid"}
    if event > received:
        return {"status": "event_after_receipt"}
    result = {"event_at_utc": event.isoformat()}
    if cutoff is not None:
        result["age_ms_at_cutoff"] = round((cutoff - event) / timedelta(milliseconds=1), 6)
    if session_open is not None and event < session_open:
        return {**result, "status": "before_regular_open"}
    if not usable_quote(row):
        return {**result, "status": "unusable"}
    spread = 20_000 * (row["ap"] - row["bp"]) / (row["ap"] + row["bp"])
    return {**result, "status": "two_sided", "quoted_spread_bps": round(float(spread), 6)}


def replay(path, session, *, available_by=None, cutoff=None, session_role=None):
    raw = safe_path(path).read_bytes()
    record = json.loads(raw)
    opening_cutoff = cutoff_for(session) if session is not None else None
    if cutoff is None:
        cutoff = opening_cutoff
    session_open = opening_cutoff - OPENING_WINDOW if opening_cutoff is not None else None
    session_date = session.isoformat() if session is not None else None
    received = utc(datetime.fromisoformat(record["response_received_at_utc"]))
    if available_by is not None and received > utc(available_by):
        return None
    requested = utc(datetime.fromisoformat(record["request_started_at_utc"]))
    body = base64.b64decode(record["body"], validate=True)
    if (
        record["endpoint"] != URL
        or record["parameters"] != PARAMETERS
        or record["session_date_et"] != session_date
        or received < requested
        or cutoff is not None
        and not cutoff - REQUEST_LEAD <= requested < cutoff
        or record["body_sha256"] != sha256(body).hexdigest()
    ):
        raise ValueError("Employment entry quote receipt provenance disagrees")

    http_status = record["http_status"]
    transport_error = record["transport_error"]
    on_time = received <= cutoff if cutoff is not None and http_status is not None else None
    if http_status != 200 or transport_error is not None:
        observations = {symbol: {"status": "response_unavailable"} for symbol in SYMBOLS}
    elif on_time is False:
        observations = {symbol: {"status": "response_after_cutoff"} for symbol in SYMBOLS}
    else:
        payload = json.loads(body, parse_float=Decimal, object_pairs_hook=unique_object)
        quotes = payload["quotes"]
        if not isinstance(quotes, dict) or set(quotes) - set(SYMBOLS):
            raise ValueError("Unexpected quote envelope or symbol in the IEX response")
        observations = {
            symbol: quote_observation(
                quotes.get(symbol), received, cutoff, session_open=session_open
            )
            for symbol in SYMBOLS
        }
    return {
        "scope": "single_iex_rest_quote_snapshot",
        "feed": FEED,
        "session_date_et": session_date,
        "session_role": session_role
        or (SESSIONS[session] if session is not None else "transport_preflight"),
        "cutoff_utc": cutoff.isoformat() if cutoff is not None else None,
        "request_started_at_utc": requested.isoformat(),
        "response_received_at_utc": received.isoformat(),
        "http_status": http_status,
        "transport_error": transport_error,
        "response_received_by_cutoff": on_time,
        "receipt_sha256": sha256(raw).hexdigest(),
        "symbols": observations,
    }


def quote_blockers(report):
    return {
        symbol: quote["status"]
        for symbol, quote in report["symbols"].items()
        if quote["status"] != "two_sided"
    }


def read_verified_quote_rows(path, report):
    raw = safe_path(path).read_bytes()
    if sha256(raw).hexdigest() != report["receipt_sha256"]:
        raise ValueError("Entry REST archive changed during quote reconciliation")
    body = base64.b64decode(json.loads(raw)["body"], validate=True)
    return json.loads(body, parse_float=Decimal, object_pairs_hook=unique_object)["quotes"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "capture", "verify"))
    parser.add_argument("--session", type=date.fromisoformat, choices=tuple(SESSIONS))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    if (args.mode == "preflight") != (args.session is None):
        parser.error("Capture and verification require a session; preflight uses a separate clock")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        folder = (
            root / ARCHIVE / "preflight" / f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}"
            if args.session is None
            else root / ARCHIVE / args.session.isoformat()
        )
        path = safe_path(folder / "capture.json")
        if args.mode != "verify" and not path.exists():
            capture(path, args.session)
        report = replay(path, args.session)
        publish(safe_path(folder / "report.json"), report)
    except (*UNREADABLE, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    print(f"Employment entry quote archive: {folder}")
    return 3 if quote_blockers(report) else 0


if __name__ == "__main__":
    raise SystemExit(main())
