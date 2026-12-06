"""Measure the first quote received after H1's required bars were committed."""

import json
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from itertools import groupby

import pandas as pd
from check_sector_data_pilot import timestamp, usable_quote
from opening_quote_clock import BOOK_FIELDS, LatestBook, book_prices, subscription_epoch
from probe_alpaca_stream import decode_message


def receipt_frames(raw):
    for line in BytesIO(raw):
        envelope = json.loads(line)
        yield (
            timestamp({"t": envelope["received_at"]}),
            envelope["raw"],
            line,
            envelope.get("subscription_at_utc"),
        )


def book_at_receipt(group, received, ready):
    latest = None
    digests = set()
    for _, raw, line, _ in group:
        for row in decode_message(raw, parse_float=Decimal):
            if row["T"] != "q" or row["S"] != "XLF":
                continue
            event = timestamp(row)
            if not ready < event <= received:
                continue
            if latest is None or event.value > latest.event_ns:
                latest = LatestBook(event.value, {})
                digests.clear()
            if event.value == latest.event_ns:
                usable = usable_quote(row) and (row.get("bx"), row.get("ax")) == ("V", "V")
                latest.add(tuple(row.get(key) for key in BOOK_FIELDS), received, usable)
                digests.add(sha256(line).hexdigest())
    if latest is None or len(latest.books) != 1 or not next(iter(latest.books.values()))[1]:
        return None
    return {
        "quote_event_at_utc": pd.Timestamp(latest.event_ns, unit="ns", tz="UTC").isoformat(),
        "quote_received_at_utc": received.isoformat(),
        "wait_after_bar_commit_ns": received.value - ready.value,
        "quote_event_age_at_receipt_ns": received.value - latest.event_ns,
        "quote_frame_sha256s": sorted(digests),
        **book_prices(latest),
    }


def quote_handoff(
    raw, first_commit, deadline, subscriptions, interruptions, *, require_frame_subscription=False
):
    """Use a verified IEX archive; only post-commit events on the same connection qualify."""
    result = {
        "basis": "quote_local_receipt_after_required_bar_disk_commit",
        "deadline_utc": deadline.isoformat(),
    }
    if first_commit is None:
        return {**result, "status": "required_bar_commits_unavailable"}
    ready = pd.Timestamp(first_commit)
    result["required_bars_committed_at_utc"] = ready.isoformat()
    if ready > deadline:
        return {**result, "status": "required_bars_committed_after_deadline"}
    epoch = subscription_epoch(subscriptions, interruptions, ready)
    if epoch is None:
        return {**result, "status": "subscription_unavailable_at_bar_commit"}
    expected_subscription = pd.Timestamp(subscriptions[epoch]).isoformat()
    for received, group in groupby(receipt_frames(raw), key=lambda frame: frame[0]):
        if received <= ready:
            continue
        if (
            received > deadline
            or subscription_epoch(subscriptions, interruptions, received) != epoch
        ):
            break
        if require_frame_subscription:
            group = tuple(group)
            if any(frame[3] is None for frame in group):
                return {**result, "status": "quote_frame_subscription_unverified"}
            if any(frame[3] != expected_subscription for frame in group):
                return {**result, "status": "subscription_changed_before_quote"}
        if quote := book_at_receipt(group, received, ready):
            return {**result, "status": "subsequent_quote_received", **quote}
    if subscription_epoch(subscriptions, interruptions, deadline) != epoch:
        return {**result, "status": "subscription_changed_before_quote"}
    return {**result, "status": "subsequent_quote_not_observed"}
