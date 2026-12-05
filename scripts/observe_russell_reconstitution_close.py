"""Collect IWM and SPY market-data receipts on the Russell observation pair."""

import argparse
import json
import time
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from market_quote_fields import positive, usable_quote
from observe_spy_month_turn_market import AUCTION_URL, auction_parameters, terminal_token
from opening_receipt_publication import publish_timed_report, read_timed_report
from pandas import Timestamp
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule

ARCHIVE = Path("data/quarantine/russell-reconstitution-close-v1/observations")
PUBLISHER_SHA256 = "fccd872965cbe907f621b762b862226cbece7d7417dcd5916ac6c63977fdd35c"
SYMBOLS = ("IWM", "SPY")
DATES = {date(2026, 12, 10): "preceding_session", date(2026, 12, 11): "reconstitution_session"}
CHECKPOINTS = ("before_broker_reference", "during_arca_freeze", "delayed_sip_auction")
EASTERN = ZoneInfo("America/New_York")
MINUTE = timedelta(minutes=1)
QUOTE_URL = "https://data.alpaca.markets/v2/stocks/quotes/latest?" + urlencode(
    {"symbols": ",".join(SYMBOLS), "feed": "iex"}
)
READ_ERRORS = (ArithmeticError, KeyError, OSError, RuntimeError, TypeError, ValueError)


def session_clocks(session):
    calendar = schedule(str(session), str(session))
    if len(calendar) != 1:
        raise ValueError("Russell observation requires a scheduled session")
    opening, closing = (calendar.iloc[0][name].to_pydatetime() for name in ("open", "close"))
    if closing - opening != timedelta(hours=6, minutes=30):
        raise ValueError("Russell observation requires a full session")
    return opening, closing


def plan(session, checkpoint):
    if session not in DATES or checkpoint not in CHECKPOINTS:
        raise ValueError("Unknown Russell observation checkpoint")
    opening, closing = session_clocks(session)
    if checkpoint == "delayed_sip_auction":
        launch = start = closing + 20 * MINUTE
        request_end, due = start + MINUTE, start + 3 * MINUTE
    else:
        boundary = closing - (
            10 * MINUTE if checkpoint == "before_broker_reference" else timedelta(0)
        )
        launch, due = boundary - MINUTE, boundary
        start, request_end = boundary - timedelta(seconds=15), boundary - timedelta(seconds=10)
    return {
        "publisher_evidence_sha256": PUBLISHER_SHA256,
        "session_date_et": str(session),
        "role": DATES[session],
        "checkpoint": checkpoint,
        "session_open_utc": opening.isoformat(),
        "session_close_utc": closing.isoformat(),
        "launch_at_utc": launch.isoformat(),
        "request_not_before_utc": start.isoformat(),
        "request_end_exclusive_utc": request_end.isoformat(),
        "receipt_due_utc": due.isoformat(),
    }


def due_slot(now):
    day = now.astimezone(EASTERN).date()
    if day in DATES:
        for checkpoint in CHECKPOINTS:
            timing = plan(day, checkpoint)
            if stamp(timing["launch_at_utc"]) <= now < stamp(timing["request_end_exclusive_utc"]):
                return day, checkpoint
    return None


def quote_evidence(page, opening, cutoff, available):
    raw, received = verify_response(page, QUOTE_URL, available)
    if raw is None:
        raise ValueError("Publication precedes the IEX response")
    result = {"http_received_at_utc": received.isoformat(), "http_status": page["http_status"]}
    if page["http_status"] != 200 or page["error"] is not None:
        return {**result, "status": "http_unavailable"}
    if available >= cutoff:
        return {**result, "status": "publication_at_or_after_cutoff"}
    quotes = json.loads(raw, parse_float=Decimal)["quotes"]
    if not isinstance(quotes, dict) or set(quotes) - set(SYMBOLS):
        raise ValueError("Unexpected batch quote response")
    marks = {}
    for symbol in SYMBOLS:
        row = quotes.get(symbol)
        if row is None:
            marks[symbol] = {"status": "missing"}
            continue
        event = timestamp(row)
        state = {"event_utc": event.isoformat()}
        if not opening <= event <= received:
            marks[symbol] = {**state, "status": "outside_receivable_session"}
        elif not usable_quote(row):
            marks[symbol] = {**state, "status": "unusable_quote"}
        else:
            bid, ask = row["bp"], row["ap"]
            marks[symbol] = {
                **state,
                "status": "two_sided",
                "age_at_cutoff_ns": (Timestamp(cutoff) - event).value,
                "spread_bps": round(float(20_000 * (ask - bid) / (ask + bid)), 6),
            }
    return {**result, "status": "verified_response", "symbols": marks}


def auction_cohort(close):
    return {**auction_parameters(close), "symbols": ",".join(SYMBOLS)}


def auction_pages(close, headers, deadline):
    base = params = auction_cohort(close)
    pages, tokens = [], set()
    while now_utc() < deadline:
        page = request(f"{AUCTION_URL}?{urlencode(params)}", headers=headers)
        pages.append(page)
        if page["http_status"] != 200 or page["error"] is not None:
            break
        body, _ = verify_response(page, page["url"], now_utc())
        try:
            token = terminal_token(json.loads(body), tokens)
        except (KeyError, TypeError, ValueError):
            break
        if token is None:
            break
        params = {**base, "page_token": token}
    return pages


def auction_evidence(pages, session, close, started, published):
    if not pages:
        return {"status": "no_auction_response", "pages": 0}
    base = params = auction_cohort(close)
    marks = {symbol: {"closing_trade": [], "official_close": []} for symbol in SYMBOLS}
    seen, tokens = set(), set()
    prior = started
    for index, page in enumerate(pages):
        body, received = verify_response(page, f"{AUCTION_URL}?{urlencode(params)}", published)
        if body is None or not prior <= stamp(page["requested_at_utc"]):
            raise ValueError("Unexpected closing-auction receipt clock")
        if page["http_status"] != 200 or page["error"] is not None:
            if index != len(pages) - 1:
                raise ValueError("Unexpected responses after an unsuccessful auction request")
            return {
                "status": "incomplete_response",
                "http_status": page["http_status"],
                "pages": len(pages),
            }
        prior = received
        try:
            payload = json.loads(body, parse_float=Decimal)
            token = terminal_token(payload, tokens)
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError("Invalid closing-auction pagination") from error
        if (index == len(pages) - 1) != (token is None):
            raise ValueError("Incomplete closing-auction pagination")
        params = {**base, "page_token": token}
        batch = payload["auctions"] or {}
        if not isinstance(batch, dict) or set(batch) - set(SYMBOLS):
            raise ValueError("Unexpected symbols in closing auction")
        for symbol, days in batch.items():
            for row in days:
                if symbol in seen or row["d"] != str(session):
                    raise ValueError("Wrong or duplicate auction session")
                seen.add(symbol)
                for mark in row["c"] or []:
                    condition = {"6": "closing_trade", "M": "official_close"}.get(mark["c"])
                    if mark["x"] != "P" or condition is None:
                        continue
                    event = timestamp(mark)
                    if not (
                        close <= event < close + MINUTE
                        and event <= received
                        and positive(mark["p"])
                    ):
                        raise ValueError("Arca mark falls outside its observed minute")
                    marks[symbol][condition].append(event.isoformat())
    return {"status": "complete_response", "pages": len(pages), "symbols": marks}


def path_for(root, day, checkpoint):
    return checked_path(root / ARCHIVE / str(day) / f"{checkpoint}.json")


def inspect(raw, timing, available):
    if raw["timing"] != timing:
        raise ValueError("Receipt does not match the fixed Russell checkpoint")
    started = stamp(raw["started_at_utc"])
    if (
        not stamp(timing["request_not_before_utc"])
        <= started
        < stamp(timing["request_end_exclusive_utc"])
    ):
        raise ValueError("Request started outside the Russell checkpoint")
    if timing["checkpoint"] == "delayed_sip_auction":
        if raw["source"] and stamp(raw["source"][0]["requested_at_utc"]) >= stamp(
            timing["request_end_exclusive_utc"]
        ):
            raise ValueError("First SIP request started outside the Russell checkpoint")
        return auction_evidence(
            raw["source"],
            timing["session_date_et"],
            stamp(timing["session_close_utc"]),
            started,
            available,
        )
    if stamp(raw["source"]["requested_at_utc"]) != started:
        raise ValueError("Saved IEX request clock disagrees")
    return quote_evidence(
        raw["source"],
        stamp(timing["session_open_utc"]),
        stamp(timing["receipt_due_utc"]),
        available,
    )


def audit(root, as_of):
    result = {}
    for day in DATES:
        for checkpoint in CHECKPOINTS:
            timing = plan(day, checkpoint)
            try:
                stored = read_timed_report(path_for(root, day, checkpoint), as_of)
                if stored is None:
                    status = (
                        "pending" if as_of < stamp(timing["receipt_due_utc"]) else "missing_receipt"
                    )
                    evidence = {"status": status}
                else:
                    raw, available = stored
                    evidence = {
                        "available_at_utc": available.isoformat(),
                        "receipt_sha256": sha256(raw).hexdigest(),
                        **inspect(json.loads(raw), timing, available),
                    }
            except READ_ERRORS as error:
                evidence = {"status": "unverifiable", "reason": str(error)}
            result[f"{day}:{checkpoint}"] = {**timing, **evidence}
    return {"as_of_utc": as_of.isoformat(), "slots": result}


def capture(root, day, checkpoint):
    timing = plan(day, checkpoint)
    path = path_for(root, day, checkpoint)
    if read_timed_report(path, now_utc()) is None:
        if path.exists():
            record = json.loads(path.read_bytes())
        else:
            credentials = Credentials.from_environment()
            pause = (stamp(timing["request_not_before_utc"]) - now_utc()).total_seconds()
            if pause > 0:
                time.sleep(pause)
            started = now_utc()
            if due_slot(started) != (day, checkpoint):
                return {"status": "outside_capture_window"}
            headers = {
                "APCA-API-KEY-ID": credentials.key,
                "APCA-API-SECRET-KEY": credentials.secret,
                "Accept-Encoding": "identity",
            }
            if checkpoint == "delayed_sip_auction":
                source = auction_pages(
                    stamp(timing["session_close_utc"]), headers, stamp(timing["receipt_due_utc"])
                )
            else:
                source = request(QUOTE_URL, headers=headers)
                started = stamp(source["requested_at_utc"])
            record = {"timing": timing, "started_at_utc": started.isoformat(), "source": source}
        publish_timed_report(path, record)
    return audit(root, now_utc())["slots"][f"{day}:{checkpoint}"]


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
            result = [plan(day, kind) for day in DATES for kind in CHECKPOINTS]
        elif args.mode == "status":
            result = audit(root, args.as_of or now)
        elif (slot := due_slot(now)) is not None:
            result = capture(root, *slot)
        else:
            result = {"status": "outside_capture_window"}
    except READ_ERRORS as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
