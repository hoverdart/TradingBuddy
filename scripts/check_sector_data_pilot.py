"""Check and optionally archive one unscored SIP sector data pilot."""

import argparse
import base64
import hashlib
import json
import math
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

import pandas as pd

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.alpaca_receipts import ReceiptPage
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/sector-data-pilot-v1")
SYMBOLS = ("XLB", "XLC", "XLE", "XLF", "XLI", "XLK", "XLP", "XLRE", "XLU", "XLV", "XLY")
START, END = "2018-06-01", "2018-12-31"
ACTION_DATES = ("cash_dividends", "forward_splits", "reverse_splits", "unit_splits")
NEW_YORK = "America/New_York"


def pilot_window():
    calendar = schedule(START, END)
    month_ends = tuple(calendar.groupby(calendar.index.to_period("M")).tail(1).index)
    next_session = schedule("2019-01-01", "2019-01-07").iloc[0]
    return month_ends, next_session.open + pd.Timedelta(minutes=2)


def action_request():
    return {"symbols": ",".join(SYMBOLS), "start": START, "end": END}


def requests_for(month_ends, opening_mark):
    symbols = ",".join(SYMBOLS)
    sip = {"symbols": symbols, "feed": "sip", "limit": 10000, "sort": "asc"}
    raw = {**sip, "adjustment": "raw", "asof": "-"}
    for session in month_ends:
        start = session.tz_localize(NEW_YORK).tz_convert("UTC")
        yield (
            str(session.date()),
            "bars",
            {
                **raw,
                "timeframe": "1Day",
                "start": start.isoformat(),
                "end": start.isoformat(),
            },
        )
    bounds = {"start": opening_mark.isoformat(), "end": opening_mark.isoformat()}
    yield "opening-bar", "bars", {**raw, "timeframe": "1Min", **bounds}
    end = opening_mark + pd.Timedelta(seconds=5)
    yield "opening-quotes", "quotes", {**sip, **bounds, "end": end.isoformat()}
    yield "actions", "corporate_actions", action_request()


def timestamp(row):
    stamp = pd.Timestamp(row["t"])
    if pd.isna(stamp) or stamp.tz is None:
        raise ValueError("Missing timezone or timestamp in provider record")
    return stamp.tz_convert("UTC")


def positive(value):
    return type(value) in (int, float, Decimal) and math.isfinite(value) and value > 0


def usable_quote(row):
    return all(positive(row.get(key)) for key in ("bp", "ap", "bs", "as")) and (
        row["bp"] <= row["ap"]
    )


def market_rows(payloads, kind, *, symbols=SYMBOLS):
    rows = defaultdict(list)
    for payload in payloads:
        batch = payload[kind]
        if batch is None:
            continue
        if not isinstance(batch, dict) or set(batch) - set(symbols):
            raise ValueError(f"Unexpected symbols or response shape in {kind}")
        for symbol, items in batch.items():
            rows[symbol].extend((timestamp(item), item) for item in items)
    return rows


def bar_status(rows, mark, field):
    if any(stamp != mark for stamp, _ in rows):
        raise ValueError("Bar timestamp outside its exact request")
    if len(rows) != 1:
        return "duplicate" if rows else "missing"
    row = rows[0][1]
    return "present" if positive(row.get(field)) and positive(row.get("v")) else "unusable"


def quote_status(rows, mark):
    end = mark + pd.Timedelta(seconds=5)
    if any(not mark <= stamp <= end for stamp, _ in rows):
        raise ValueError("Quote timestamp outside its request")
    rows = [(stamp, row) for stamp, row in rows if stamp < end]
    if not rows:
        return {"status": "missing", "events": 0}
    first = min(stamp for stamp, _ in rows)
    at_first = [row for stamp, row in rows if stamp == first]
    quote = at_first[0]
    if any(row != quote for row in at_first[1:]):
        status = "ambiguous"
    elif usable_quote(quote):
        status = "present"
    else:
        status = "unusable"
    return {"status": status, "events": len(rows), "first_event_at_utc": first.isoformat()}


def action_status(payloads):
    rows = {symbol: Counter() for symbol in SYMBOLS}
    for payload in payloads:
        for kind, events in payload["corporate_actions"].items():
            if kind not in ACTION_DATES:
                continue
            for event in events:
                symbol = event["symbol"]
                if symbol not in rows:
                    raise ValueError("Unexpected corporate action symbol")
                counts = rows[symbol]
                counts[kind] += 1
                ex = pd.Timestamp(event.get("ex_date"))
                processed = pd.Timestamp(event.get("process_date"))
                if pd.isna(ex) or not pd.Timestamp(START) <= ex <= pd.Timestamp(END):
                    counts["missing_or_outside_ex_date"] += 1
                if pd.isna(processed) or pd.isna(ex) or processed > ex:
                    counts["unknown_or_late_process_date"] += 1
                if kind == "cash_dividends":
                    pay = pd.Timestamp(event.get("payable_date") or event.get("pay_date"))
                    if pd.isna(pay) or pd.isna(ex) or pay < ex:
                        counts["unusable_payable_date"] += 1
    return rows


def archived_response_bytes(path, kind, parameters, client):
    if not path.exists():
        if client is None:
            raise ValueError(f"Missing {path.name}. Use --fetch to collect the pilot.")
        pages = [
            {
                "body": base64.b64encode(page.body).decode("ascii"),
                "sha256": hashlib.sha256(page.body).hexdigest(),
                "request": page.parameters,
                "retrieved_at_utc": page.retrieved_at,
                **(
                    {"response_received_at_utc": page.response_received_at}
                    if isinstance(page, ReceiptPage)
                    else {}
                ),
            }
            for page in client.pages(kind, parameters)
        ]
        publish(path, {"kind": kind, "request": parameters, "pages": pages})
    return path.read_bytes()


def archived_body_receipts(pages, handoffs, after):
    """Validate optional HTTP body clocks against the completed, sequential page handoffs."""
    if not any("response_received_at_utc" in page for page in pages):
        return {}
    if not all("response_received_at_utc" in page for page in pages):
        raise ValueError("Historical archive mixes recorded and missing HTTP body clocks")
    clocks = [timestamp({"t": page["response_received_at_utc"]}) for page in pages]
    if clocks[0] <= after or any(
        body < previous or body > handoff
        for body, previous, handoff in zip(clocks, [after, *handoffs[:-1]], handoffs, strict=True)
    ):
        raise ValueError("Historical HTTP body receipt disagrees with its page handoff")
    return {"http_body_receipts_utc": [clock.isoformat() for clock in clocks]}


def decode_archived_pages(capture, source_name, kind, parameters, *, parse_float=float):
    if capture["kind"] != kind or capture["request"] != parameters or not capture["pages"]:
        raise ValueError(f"Wrong request or no pages in {source_name}")
    request = parameters
    seen = set()
    for index, page in enumerate(capture["pages"]):
        body = base64.b64decode(page["body"], validate=True)
        if page["request"] != request or hashlib.sha256(body).hexdigest() != page["sha256"]:
            raise ValueError(f"Changed request or response in {source_name}")
        payload = json.loads(body, parse_float=parse_float)
        token = payload.get("next_page_token")
        final = index == len(capture["pages"]) - 1
        if final != (token in (None, "")) or (
            not final and (not isinstance(token, str) or token in seen)
        ):
            raise ValueError(f"Incomplete or repeated pagination in {source_name}")
        if not final:
            seen.add(token)
            request = {**parameters, "page_token": token}
        yield payload


def archived_pages(path, kind, parameters, client, *, parse_float=float):
    capture = json.loads(archived_response_bytes(path, kind, parameters, client))
    yield from decode_archived_pages(capture, path.name, kind, parameters, parse_float=parse_float)


def audit(root, client=None):
    root = _check(root, collection=True)
    if "quarantine" not in root.parts:
        raise ValueError("Pilot snapshots must stay in quarantine")
    sessions, opening_mark = pilot_window()
    paths, payloads = {}, {}
    for name, kind, params in requests_for(sessions, opening_mark):
        path = root / f"{name}.json"
        if _check(path, collection=True) != path:
            raise ValueError(f"Symlink in pilot archive: {path.name}")
        payloads[name] = list(archived_pages(path, kind, params, client))
        paths[name] = sha256(path)
    formation = {symbol: {} for symbol in SYMBOLS}
    for session in sessions:
        name = str(session.date())
        mark = session.tz_localize(NEW_YORK).tz_convert("UTC")
        rows = market_rows(payloads[name], "bars")
        for symbol in SYMBOLS:
            formation[symbol][name] = bar_status(rows[symbol], mark, "c")
    bars = market_rows(payloads["opening-bar"], "bars")
    quotes = market_rows(payloads["opening-quotes"], "quotes")
    return {
        "scope": "coverage_only",
        "feed": "sip",
        "opening_session_date_et": str(opening_mark.tz_convert(NEW_YORK).date()),
        "opening_mark_utc": opening_mark.isoformat(),
        "source_hashes": paths,
        "formation": formation,
        "opening_bar": {symbol: bar_status(bars[symbol], opening_mark, "o") for symbol in SYMBOLS},
        "opening_quotes": {
            symbol: quote_status(quotes[symbol], opening_mark) for symbol in SYMBOLS
        },
        "vendor_action_checks": action_status(payloads["actions"]),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Retrieve missing pilot snapshots")
    args = parser.parse_args()
    try:
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        report = audit(ARCHIVE, client)
        output = _check(ARCHIVE, collection=True) / "coverage.json"
        if _check(output, collection=True) != output:
            raise ValueError("Symlink in pilot archive: coverage.json")
        publish(output, report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
