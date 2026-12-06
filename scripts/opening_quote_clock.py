"""Project opening quote coverage from original exchange and local receipt times."""

import json
from bisect import bisect_left, bisect_right
from collections import Counter
from dataclasses import dataclass
from decimal import Decimal
from io import BytesIO
from itertools import groupby

import pandas as pd
from check_sector_data_pilot import timestamp, usable_quote
from probe_alpaca_stream import MINUTE, SYMBOLS, decode_message
from quote_update_cadence import quote_update_cadence

from tradingbuddy.research.quote_price_agreement import price_agreement

BOOK_FIELDS = ("bx", "bp", "bs", "ax", "ap", "as")
MINUTE_NS = pd.Timedelta(MINUTE).value


def event_books(rows, minute, *, feed="iex"):
    if feed not in {"iex", "sip"}:
        raise ValueError("Expected an explicit IEX or SIP quote feed")
    previous = minute
    for stamp, events in groupby(rows, key=lambda event: event[0]):
        if not previous <= stamp < minute + MINUTE:
            raise ValueError(f"Quote record outside the ordered, half-open {feed.upper()} minute")
        previous = stamp
        books = {}
        for _, event in events:
            if (
                feed == "iex"
                and usable_quote(event)
                and (event.get("bx"), event.get("ax")) != ("V", "V")
            ):
                raise ValueError("Two-sided quote disagrees with the requested IEX venue")
            key = tuple(event.get(field) for field in BOOK_FIELDS)
            books[key] = event
        yield stamp, books


@dataclass
class LatestBook:
    event_ns: int
    books: dict

    def add(self, key, received, usable):
        self.books.setdefault(key, (received, usable))


def later_book(current, incoming):
    if current is None or incoming.event_ns > current.event_ns:
        return incoming
    if incoming.event_ns == current.event_ns:
        for key, (received, usable) in incoming.books.items():
            current.add(key, received, usable)
    return current


def boundary_state(book, boundary):
    if book is None:
        return {"status": "no_visible_quote"}
    event_at = pd.Timestamp(book.event_ns, unit="ns", tz="UTC")
    result = {
        "quote_event_at_utc": event_at.isoformat(),
        "event_age_ns": boundary.value - book.event_ns,
        "event_in_completed_minute": boundary.value - book.event_ns <= MINUTE_NS,
    }
    if len(book.books) != 1:
        return {**result, "status": "conflicting_quotes"}
    ((received, usable),) = book.books.values()
    return {
        **result,
        "status": "two_sided_quote" if usable else "unusable_quote",
        **({"first_receipt_at_utc": received.isoformat()} if received is not None else {}),
    }


def book_prices(book):
    ((_, bid, _, _, ask, _),) = book.books
    bid, ask = Decimal(bid), Decimal(ask)
    return {
        "bid": str(bid),
        "ask": str(ask),
        "spread_bps": str((ask - bid) * 20_000 / (ask + bid)),
    }


def price_only_state(book, full_book):
    if full_book["status"] != "conflicting_quotes":
        return full_book
    status = price_agreement(
        (bp, ap, usable) for (_, bp, _, _, ap, _), (_, usable) in book.books.items()
    )
    if status != "two_sided_quote":
        return {**full_book, "status": status}
    receipts = [received for received, _ in book.books.values() if received is not None]
    return {
        **full_book,
        "status": status,
        **({"first_receipt_at_utc": min(receipts).isoformat()} if receipts else {}),
    }


def checkpoint_cadence(rows, cutoff, *, feed="iex"):
    """Describe exchange-event coverage in the minute preceding a cutoff."""
    start = cutoff - MINUTE
    candidates = []
    conflicts = 0
    latest = None
    for stamp, books in event_books(rows, start, feed=feed):
        latest = LatestBook(
            stamp.value, {key: (None, usable_quote(row)) for key, row in books.items()}
        )
        if len(books) == 1:
            (row,) = books.values()
            candidates.append((stamp, row))
        else:
            conflicts += 1
    cadence = quote_update_cadence(candidates, start, cutoff)
    full_book = boundary_state(latest, cutoff)
    return {
        "records": len(rows),
        "conflicting_timestamps": conflicts,
        "unambiguous_two_sided_timestamps": cadence["two_sided_updates"],
        "seconds_with_unambiguous_two_sided_update": cadence["seconds_with_two_sided_update"],
        "max_gap_including_window_edges_ms": cadence["longest_gap_milliseconds"],
        "latest_event": full_book,
        "latest_event_price_agreement": price_only_state(latest, full_book),
    }


def boundary_coverage(cutoffs):
    return {
        "both_symbols_two_sided": sum(
            all(item["status"] == "two_sided_quote" for item in row["symbols"].values())
            for row in cutoffs
        ),
        "both_symbols_two_sided_from_completed_minute": sum(
            all(
                item["status"] == "two_sided_quote" and item["event_in_completed_minute"]
                for item in row["symbols"].values()
            )
            for row in cutoffs
        ),
    }


def subscription_epoch(subscriptions, interruptions, at, *, frame=False):
    subscribed = bisect_right(subscriptions, at)
    # A frame may share the failure's clock tick, but a cutoff at that tick is disconnected.
    interrupted = (bisect_left if frame else bisect_right)(interruptions, at)
    if not subscribed or (
        interrupted and subscriptions[subscribed - 1] <= interruptions[interrupted - 1]
    ):
        return None
    return subscribed - 1


def quote_clock(
    frames,
    *,
    opening,
    minutes,
    started,
    finished,
    subscriptions,
    continuous,
    allowed_channels,
    mixed_frames,
    expected_frame_count,
    compare_price_agreement=False,
    interruptions=None,
    include_final_prices=False,
    sample_by_second=False,
):
    opening_ns = pd.Timestamp(opening).value
    step = pd.Timedelta(seconds=1) if sample_by_second else pd.Timedelta(MINUTE)
    slots = [{} for _ in range(minutes * (60 if sample_by_second else 1))]
    required = set(mixed_frames)
    counts, clock_conflicts = Counter(), Counter()
    prior_receipt = started
    frame_count = 0
    for line in BytesIO(frames):
        frame_count += 1
        if not line.endswith(b"\n"):
            raise ValueError("Incomplete opening quote envelope")
        envelope = json.loads(line)
        received = timestamp({"t": envelope["received_at"]})
        if not subscriptions or not max(prior_receipt, subscriptions[0]) <= received <= finished:
            raise ValueError("Opening quote receipt outside its subscription, order, or deadline")
        epoch = (
            subscription_epoch(subscriptions, interruptions, received, frame=True)
            if interruptions is not None
            else 0
        )
        if epoch is None:
            raise ValueError(
                "Opening quote receipt falls inside an observed subscription interruption"
            )
        prior_receipt = received
        rows = decode_message(envelope["raw"], parse_float=Decimal)
        if any(row["T"] not in allowed_channels for row in rows):
            raise ValueError("Unconfirmed channel in opening quote archive")
        quotes = [row for row in rows if row["T"] == "q"]
        if not quotes:
            raise ValueError("Opening quote archive frame has no quotes")
        required.discard(line)
        for row in quotes:
            symbol = row.get("S")
            if symbol not in SYMBOLS:
                raise ValueError("Unexpected symbol in opening quote archive")
            counts[symbol] += 1
            stamp = timestamp(row)
            if stamp > received:
                clock_conflicts[symbol] += 1
                continue
            if stamp.value < opening_ns:
                continue
            # An event at the boundary first qualifies at the following boundary.
            known_ns = max(received.value, stamp.value + 1) - opening_ns
            slot = (known_ns - 1) // step.value
            if slot >= len(slots):
                continue
            usable = usable_quote(row)
            if usable and (row.get("bx"), row.get("ax")) != ("V", "V"):
                raise ValueError("Two-sided quote has an unexpected IEX venue")
            key = epoch, symbol
            latest = slots[slot].get(key)
            if latest is None or stamp.value > latest.event_ns:
                latest = slots[slot][key] = LatestBook(stamp.value, {})
            if stamp.value == latest.event_ns:
                latest.add(tuple(row.get(key) for key in BOOK_FIELDS), received, usable)

    if required or frame_count != expected_frame_count:
        raise ValueError("Opening quote frames disagree with the capture record")
    states = {}
    cutoffs = []
    price_cutoffs = []
    for index, slot in enumerate(slots, start=1):
        boundary = pd.Timestamp(opening) + index * step
        for key, incoming in slot.items():
            states[key] = later_book(states.get(key), incoming)
        clock = {"boundary_utc": boundary.isoformat()}
        epoch = 0
        if interruptions is not None:
            epoch = (
                subscription_epoch(subscriptions, interruptions, boundary)
                if boundary <= finished
                else None
            )
            clock["subscription_at_utc"] = (
                subscriptions[epoch].isoformat() if epoch is not None else None
            )
            clock["connection_state"] = (
                "capture_ended"
                if boundary > finished
                else "no_active_subscription"
                if epoch is None
                else "subscribed"
            )
        books = {symbol: states.get((epoch, symbol)) for symbol in SYMBOLS}
        full = {symbol: boundary_state(book, boundary) for symbol, book in books.items()}
        if sample_by_second or (include_final_prices and index == len(slots)):
            for symbol, state in full.items():
                if state["status"] == "two_sided_quote":
                    state.update(book_prices(books[symbol]))
        cutoffs.append({**clock, "symbols": full})
        if compare_price_agreement:
            price_cutoffs.append(
                {
                    **clock,
                    "symbols": {
                        symbol: price_only_state(book, full[symbol])
                        for symbol, book in books.items()
                    },
                }
            )
    return {
        "status": "verified" if continuous and not clock_conflicts else "unverified",
        "continuous_subscription_from_open": continuous,
        "quote_frames": frame_count,
        "observed_quote_messages": {symbol: counts[symbol] for symbol in SYMBOLS},
        "event_after_receipt_count": {symbol: clock_conflicts[symbol] for symbol in SYMBOLS},
        **boundary_coverage(cutoffs),
        "cutoffs": cutoffs,
        **({"price_only_cutoffs": price_cutoffs} if compare_price_agreement else {}),
    }
