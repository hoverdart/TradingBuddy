"""Reconcile SPY between the December Russell snapshot and expiration stream."""

import argparse
import json
from datetime import date, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import observe_expiration_close_quotes as expiration
import observe_russell_reconstitution_close as russell
import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from compare_iex_opening_quotes import stream_rows
from employment_entry_stream import compare_rest
from market_quote_fields import usable_quote
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, stamp, verify_response
from quote_record_identity import quote_key
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

SESSION = date(2026, 12, 11)
WINDOWS = {
    "preceding_reference": "before_broker_reference",
    "final_regular_minute": "during_arca_freeze",
}
ARCHIVE = Path("data/quarantine/shared-spy-close-quote-v1")
READ_ERRORS = (ArithmeticError, KeyError, OSError, RuntimeError, TypeError, ValueError)


def compare_spy(quote, raw, cutoff, response, recorded_through):
    """Use one exact minute from an already verified IEX transcript."""
    mark = pd.Timestamp(cutoff)
    response = pd.Timestamp(response)
    rows = [
        (event, row, received)
        for symbol, event, row, received in stream_rows(
            raw, mark - timedelta(minutes=1), mark, received_through=pd.Timestamp(recorded_through)
        )
        if symbol == "SPY"
    ]
    if (quote.get("bx"), quote.get("ax")) != ("V", "V") or any(
        (row.get("bx"), row.get("ax")) != ("V", "V") for _, row, _ in rows if usable_quote(row)
    ):
        raise ValueError("A two-sided SPY quote disagrees with the IEX venue")
    result = compare_rest(quote, rows, mark, response)
    if result["status"] != "compared":
        return result
    event = timestamp(quote)
    target = quote_key(event.value, quote)
    alternatives = {quote_key(t.value, row) for t, row, _ in rows if t == event} - {target}
    newer = {t for t, _, received in rows if t > event and received <= response}
    return {
        **result,
        "rest_quote_event_utc": event.isoformat(),
        "distinct_other_stream_quotes_at_rest_event_time": len(alternatives),
        "newer_stream_event_times_visible_by_rest_response": len(newer),
    }


def read_rest(root, checkpoint, cutoff, as_of):
    timing = russell.plan(SESSION, checkpoint)
    if stamp(timing["receipt_due_utc"]) != cutoff:
        raise ValueError("Russell and expiration clocks disagree")
    stored = read_timed_report(russell.path_for(root, SESSION, checkpoint), as_of)
    if stored is None:
        return {"status": "pending" if as_of < cutoff else "not_observed"}, None
    raw, available = stored
    packet = json.loads(raw)
    verified = russell.inspect(packet, timing, available)
    detail = {
        "receipt_sha256": sha256(raw).hexdigest(),
        "available_at_utc": available.isoformat(),
        "http_received_at_utc": verified["http_received_at_utc"],
        "status": verified["status"],
    }
    if verified["status"] != "verified_response":
        return detail, None
    detail["status"] = verified["symbols"]["SPY"]["status"]
    if detail["status"] != "two_sided":
        return detail, None
    body, _ = verify_response(packet["source"], russell.QUOTE_URL, available)
    return detail, json.loads(body, parse_float=Decimal)["quotes"]["SPY"]


def read_pair(root, window, checkpoint, as_of):
    _, cutoff = expiration.bounds(SESSION, window)
    stream = expiration.read_window(root, SESSION, window, as_of)
    rest, quote = read_rest(root, checkpoint, cutoff, as_of)
    result = {
        "cutoff_at_utc": cutoff.isoformat(),
        "stream": {key: value for key, value in stream.items() if key != "symbols"},
        "rest": rest,
    }
    if stream["status"] != "verified" or quote is None:
        status = "pending" if "pending" in (stream["status"], rest["status"]) else "incomplete"
        return {**result, "status": status}
    raw = safe_read(root / expiration.ARCHIVE / str(SESSION) / window / "frames.jsonl")
    if sha256(raw).hexdigest() != stream["frames_sha256"]:
        raise ValueError("IEX frame bytes changed after window verification")
    return {
        **result,
        **compare_spy(
            quote,
            raw,
            cutoff,
            stamp(rest["http_received_at_utc"]),
            stamp(stream["observe_through_utc"]),
        ),
    }


def audit(root, as_of):
    windows = {}
    for window, checkpoint in WINDOWS.items():
        try:
            windows[window] = read_pair(root, window, checkpoint, as_of)
        except READ_ERRORS as error:
            windows[window] = {"status": "unverifiable", "reason": str(error)}
    return {
        "scope": "shared_spy_iex_close_quote_receipts",
        "session_date_et": SESSION.isoformat(),
        "as_of_utc": as_of.isoformat(),
        "symbol": "SPY",
        "feed": "iex",
        "windows": windows,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and args.as_of > now:
        parser.error("--as-of must be a current or earlier UTC cutoff")
    try:
        root = _check(args.root, collection=True)
        result = audit(root, args.as_of or now)
        if args.retain:
            day = root / ARCHIVE / str(SESSION)
            path = checked(day / f"{now:%Y%m%dT%H%M%S%fZ}.json")
            publish(path, result)
            result["retained_receipt"] = str(path.relative_to(root))
    except READ_ERRORS as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
