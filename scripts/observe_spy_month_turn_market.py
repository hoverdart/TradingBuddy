"""Retain pre-boundary IEX quotes and delayed SIP closes for the SPY month turn."""

import argparse
import json
import time
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from market_quote_fields import positive, usable_quote
from opening_receipt_publication import publish_timed_report, read_timed_report
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule

ARCHIVE = Path("data/quarantine/spy-month-turn-market-receipts-v1")
CASH_EVIDENCE_SHA256 = "b32035c66f7652129217687fa4b26eb2ce5cc8bfb1a73198a3f9c26b8081d270"
DATES = {
    date(2026, 12, 30): "turn_entry",
    date(2027, 1, 6): "turn_exit",
    date(2027, 1, 7): "control_entry",
    date(2027, 1, 13): "control_exit",
}
QUOTE_URL = "https://data.alpaca.markets/v2/stocks/SPY/quotes/latest?feed=iex"
AUCTION_URL = "https://data.alpaca.markets/v2/stocks/auctions"
MINUTE = timedelta(minutes=1)
QUOTE_OFFSETS = {"preclose_iex": 10 * MINUTE, "pre_freeze_iex": MINUTE}
KINDS = (*QUOTE_OFFSETS, "closing_sip")
EASTERN = ZoneInfo("America/New_York")
UNREADABLE = (ArithmeticError, KeyError, OSError, RuntimeError, TypeError, ValueError)


def plan(session, kind):
    if session not in DATES or kind not in KINDS:
        raise ValueError("Expected a fixed month-turn session and source")
    day = session.isoformat()
    calendar = schedule(day, day)
    if len(calendar) != 1:
        raise ValueError("Fixed month-turn endpoint is no longer a scheduled session")
    opening, close = (calendar.iloc[0][column].to_pydatetime() for column in ("open", "close"))
    if close - opening != timedelta(hours=6, minutes=30):
        raise ValueError("A shortened session needs a separate broker clock review")
    broker = close - QUOTE_OFFSETS["preclose_iex"]
    if kind in QUOTE_OFFSETS:
        reference = close - QUOTE_OFFSETS[kind]
        launch = reference - MINUTE
        target = reference - timedelta(seconds=15)
        end = reference - timedelta(seconds=10)
        collection_end = receipt_due = reference
    else:
        launch = target = close + 20 * MINUTE
        end = target + MINUTE
        collection_end = end + 2 * MINUTE
        receipt_due = collection_end + MINUTE
    return {
        "session_date_et": day,
        "role": DATES[session],
        "kind": kind,
        "session_open_utc": opening.isoformat(),
        "scheduled_close_utc": close.isoformat(),
        "broker_reference_utc": broker.isoformat(),
        **({"venue_freeze_utc": reference.isoformat()} if kind == "pre_freeze_iex" else {}),
        "launch_at_utc": launch.isoformat(),
        "request_not_before_utc": target.isoformat(),
        "initial_request_end_exclusive_utc": end.isoformat(),
        "collection_end_utc": collection_end.isoformat(),
        "receipt_due_utc": receipt_due.isoformat(),
    }


def due_slot(now):
    day = now.astimezone(EASTERN).date()
    if day not in DATES:
        return None
    for kind in KINDS:
        timing = plan(day, kind)
        if (
            stamp(timing["launch_at_utc"])
            <= now
            < stamp(timing["initial_request_end_exclusive_utc"])
        ):
            return day, kind
    return None


def auction_parameters(close):
    return {
        "symbols": "SPY",
        "feed": "sip",
        "sort": "asc",
        "asof": "-",
        "limit": 10000,
        "start": close.isoformat(),
        "end": (pd.Timestamp(close) + pd.Timedelta(minutes=1, nanoseconds=-1)).isoformat(),
    }


def terminal_token(payload, seen):
    token = payload["next_page_token"]
    if token in (None, ""):
        return None
    if not isinstance(token, str) or token in seen:
        raise ValueError("Invalid or repeated closing-auction page token")
    seen.add(token)
    return token


def collect(timing, headers):
    if timing["kind"] in QUOTE_OFFSETS:
        return [request(QUOTE_URL, headers=headers)]
    base = auction_parameters(stamp(timing["scheduled_close_utc"]))
    params, pages, seen = base, [], set()
    stop = stamp(timing["collection_end_utc"])
    while True:
        raw = request(f"{AUCTION_URL}?{urlencode(params)}", headers=headers)
        pages.append(raw)
        if raw["http_status"] != 200 or raw["error"] is not None:
            return pages
        body, _ = verify_response(raw, raw["url"], now_utc())
        try:
            token = terminal_token(json.loads(body), seen)
        except (KeyError, TypeError, ValueError):
            return pages
        if token is None:
            return pages
        if now_utc() >= stop:
            return pages
        params = {**base, "page_token": token}


def quote_receipt(raw, timing, available):
    if len(raw) != 1:
        raise ValueError("IEX latest-quote check requires one response")
    (page,) = raw
    body, received = verify_response(page, QUOTE_URL, available)
    if body is None:
        raise ValueError("Publication precedes the IEX response clock")
    result = {"response_received_at_utc": received.isoformat(), "http_status": page["http_status"]}
    if page["http_status"] != 200 or page["error"] is not None:
        return {**result, "status": "http_unavailable"}
    boundary = stamp(timing["receipt_due_utc"])
    if available >= boundary:
        return {**result, "status": "publication_at_or_after_reference"}
    payload = json.loads(body, parse_float=Decimal)
    if payload["symbol"] != "SPY":
        raise ValueError("IEX response names a different symbol")
    quote = payload["quote"]
    if not isinstance(quote, dict) or not usable_quote(quote):
        return {**result, "status": "unusable_quote"}
    event = timestamp(quote)
    if not stamp(timing["session_open_utc"]) <= event <= received:
        return {**result, "status": "quote_outside_receivable_session"}
    bid, ask = quote["bp"], quote["ap"]
    return {
        **result,
        "status": "two_sided_before_reference",
        "quote_event_utc": event.isoformat(),
        "event_age_at_reference_ns": (pd.Timestamp(boundary) - event).value,
        "spread_bps": round(float(20_000 * (ask - bid) / (ask + bid)), 6),
        "book": {
            key: format(Decimal(quote[key]).normalize(), "f")
            if key in {"bp", "ap", "bs", "as"}
            else quote[key]
            for key in ("bp", "ap", "bs", "as", "bx", "ax", "c", "z")
            if key in quote
        },
    }


def auction_receipt(raw, timing, available):
    close = stamp(timing["scheduled_close_utc"])
    base = auction_parameters(close)
    params, seen = base, set()
    prior = stamp(timing["request_not_before_utc"])
    marks = {"6": [], "M": []}
    session_seen = False
    for index, page in enumerate(raw):
        body, received = verify_response(page, f"{AUCTION_URL}?{urlencode(params)}", available)
        if body is None or stamp(page["requested_at_utc"]) < prior:
            raise ValueError("Closing-auction page chronology disagrees")
        prior = received
        if page["http_status"] != 200 or page["error"] is not None:
            if index != len(raw) - 1:
                raise ValueError("Unexpected pages after an unsuccessful closing-auction response")
            return {
                "status": "http_unavailable",
                "pages": len(raw),
                "http_status": page["http_status"],
            }
        try:
            payload = json.loads(body, parse_float=Decimal)
            token = terminal_token(payload, seen)
        except (KeyError, TypeError, ValueError):
            return {"status": "unverified_pagination", "pages": len(raw)}
        if (index == len(raw) - 1) != (token is None):
            return {"status": "unverified_pagination", "pages": len(raw)}
        params = {**base, "page_token": token}
        batch = payload["auctions"] or {}
        if not isinstance(batch, dict) or set(batch) - {"SPY"}:
            raise ValueError("Unexpected closing-auction response symbols")
        for session_row in batch.get("SPY", []):
            if session_seen or session_row["d"] != timing["session_date_et"]:
                raise ValueError("Duplicate or off-calendar closing-auction session")
            session_seen = True
            for row in session_row["c"] or []:
                condition = row["c"]
                if row["x"] != "P" or condition not in marks:
                    continue
                event = timestamp(row)
                if (
                    not close <= event < close + MINUTE
                    or event > received
                    or not positive(row["p"])
                ):
                    raise ValueError("Closing-auction mark falls outside its observed window")
                shares = row["s"]
                if condition == "6" and (type(shares) is not int or shares < 100):
                    raise ValueError("Expected a round-lot Arca closing trade")
                marks[condition].append(event.isoformat())
    return {
        "status": "complete_response",
        "pages": len(raw),
        "last_page_received_at_utc": prior.isoformat(),
        "arca_closing_trade_events_utc": marks["6"],
        "arca_official_close_events_utc": marks["M"],
    }


def inspect(record, timing, available):
    responses = record["responses"]
    if record["timing"] != timing or not responses:
        raise ValueError("Month-turn receipt does not match its session or has no response")
    started = stamp(responses[0]["requested_at_utc"])
    if (
        not stamp(timing["request_not_before_utc"])
        <= started
        < stamp(timing["initial_request_end_exclusive_utc"])
    ):
        raise ValueError("Initial request started outside the fixed observation window")
    reader = quote_receipt if timing["kind"] in QUOTE_OFFSETS else auction_receipt
    return reader(responses, timing, available)


def path_for(root, session, kind):
    return checked_path(root / ARCHIVE / session.isoformat() / f"{kind}.json")


def audit(root, as_of):
    result = {}
    for session in DATES:
        for kind in KINDS:
            timing = plan(session, kind)
            try:
                stored = read_timed_report(path_for(root, session, kind), as_of)
                if stored is None:
                    cutoff = stamp(timing["receipt_due_utc"])
                    state = {"status": "pending" if as_of < cutoff else "no_published_receipt"}
                else:
                    raw, available = stored
                    state = {
                        "published_at_utc": available.isoformat(),
                        "receipt_sha256": sha256(raw).hexdigest(),
                        **inspect(json.loads(raw), timing, available),
                    }
            except UNREADABLE as error:
                state = {"status": "unverifiable", "reason": str(error)}
            result[f"{session.isoformat()}:{kind}"] = {**timing, **state}
    return {
        "cash_evidence_sha256": CASH_EVIDENCE_SHA256,
        "as_of_utc": as_of.isoformat(),
        "slots": result,
    }


def capture(root, session, kind):
    timing = plan(session, kind)
    path = path_for(root, session, kind)
    now = now_utc()
    if due_slot(now) != (session, kind):
        return {"status": "outside_capture_window"}
    if read_timed_report(path, now) is None:
        if path.exists():
            record = json.loads(path.read_bytes())
        else:
            credentials = Credentials.from_environment()
            headers = {
                "APCA-API-KEY-ID": credentials.key,
                "APCA-API-SECRET-KEY": credentials.secret,
                "Accept-Encoding": "identity",
            }
            delay = stamp(timing["request_not_before_utc"]) - now_utc()
            if delay > timedelta(0):
                time.sleep(delay.total_seconds())
            if due_slot(now_utc()) != (session, kind):
                return {"status": "outside_capture_window"}
            record = {"timing": timing, "responses": collect(timing, headers)}
        # Keep rejected and incomplete HTTP results for later review.
        publish_timed_report(path, record)
    return audit(root, now_utc())["slots"][f"{session.isoformat()}:{kind}"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("--as-of requires status and a current or earlier clock")
    try:
        root = _check(args.root, collection=True)
        if args.mode == "plan":
            result = [plan(day, kind) for day in DATES for kind in KINDS]
        elif args.mode == "status":
            result = audit(root, args.as_of or now)
        elif slot := due_slot(now):
            result = capture(root, *slot)
        else:
            result = {"status": "outside_capture_window"}
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
