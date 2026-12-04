"""Audit the trade counts on original IEX opening-minute bar receipts."""

import json
from hashlib import sha256

from probe_alpaca_stream import MINUTE, MODEL_MINUTES, decode_message, opening_bar_events
from verify_alpaca_stream import parse_utc, safe_read

from tradingbuddy.research.alpaca_bar_revisions import project_bar_revisions


def count_receipts(raw_frames, session, opened, symbol):
    initial, updates, counts = [], [], {}
    for line in raw_frames.splitlines():
        frame = json.loads(line)
        received = parse_utc(frame["received_at"])
        raw = frame["raw"]
        for message in decode_message(raw):
            tag = message["T"]
            if tag not in ("b", "u") or message.get("S") != symbol:
                continue
            observations = opening_bar_events(
                raw,
                [message],
                received,
                opened,
                session,
                minutes=MODEL_MINUTES,
                include_updates=True,
            )
            if not observations:
                continue
            ((_, item),) = observations
            counts[(tag, item)] = message.get("n")
            (initial if tag == "b" else updates).append(item)
    return initial, updates, counts


def summarize(rows, counts, expected, symbol, latest=None, unresolved=()):
    updated = {} if latest is None else latest
    unresolved = set(unresolved)
    observed, missing_bars, missing_counts, invalid_counts = [], [], [], []
    for minute in expected:
        key = (symbol, minute)
        if key in unresolved:
            continue
        if key in updated:
            item, tag = updated[key], "u"
        elif key in rows:
            item, tag = rows[key], "b"
        else:
            missing_bars.append(minute.isoformat())
            continue
        count = counts[tag, item]
        if count is None:
            missing_counts.append(minute.isoformat())
        elif type(count) is not int or count < 0:
            invalid_counts.append(minute.isoformat())
        else:
            observed.append(count)
    return {
        "reported_trades": sum(observed) if observed else None,
        "minutes_with_counts": len(observed),
        "missing_bar_minutes_utc": missing_bars,
        "missing_count_minutes_utc": missing_counts,
        "invalid_count_minutes_utc": invalid_counts,
        "unresolved_update_minutes_utc": [stamp.isoformat() for _, stamp in sorted(unresolved)],
    }


def audit(archive, session, opened, cutoff, deadline, symbol, verification):
    raw = safe_read(archive / "frames.jsonl")
    if sha256(raw).hexdigest() != verification["frames_sha256"]:
        raise ValueError("IEX trade counts disagree with the verified bar frames")
    initial, updates, counts = count_receipts(raw, session, opened, symbol)
    expected = [opened + minute * MINUTE for minute in range(MODEL_MINUTES)]
    update_channel = "bar_revisions" in verification
    checkpoints = {}
    for key, as_of in (("opening_mark", cutoff), ("capture_deadline", deadline)):
        originals, revised, unresolved = project_bar_revisions(initial, updates, as_of)
        row = {
            "as_of_utc": as_of.isoformat(),
            "first_published": summarize(originals, counts, expected, symbol),
        }
        if update_channel:
            row["latest_visible"] = summarize(
                originals, counts, expected, symbol, revised, unresolved
            )
        checkpoints[key] = row
    return {"scope": "iex_first_30_minute_reported_trade_counts", "checkpoints": checkpoints}
