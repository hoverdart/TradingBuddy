"""Reconstruct CTA best odd-lot sides from a single Daily TAQ BOLO file."""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from itertools import groupby
from typing import Literal

import pandas as pd

Action = Literal["keep", "clear", "replace"]

# Daily TAQ flattens the current-quote and appendage variants into the same side fields.
INDICATORS: dict[str, tuple[Action, Action]] = {
    "B": ("keep", "replace"),
    "C": ("keep", "replace"),
    "D": ("keep", "clear"),
    "E": ("replace", "keep"),
    "F": ("replace", "replace"),
    "G": ("replace", "replace"),
    "H": ("replace", "clear"),
    "I": ("clear", "keep"),
    "J": ("clear", "replace"),
    "K": ("clear", "replace"),
    "L": ("clear", "clear"),
    "M": ("replace", "keep"),
    "N": ("replace", "replace"),
    "O": ("replace", "replace"),
    "P": ("replace", "clear"),
}


@dataclass(frozen=True)
class Side:
    published_at: pd.Timestamp
    price: Decimal | None = None
    size: Decimal | None = None
    participant: str | None = None
    market_maker: str | None = None


@dataclass(frozen=True)
class Book:
    # A missing Side means its state is unknown. A Side with no price records a clear.
    bid: Side | None = None
    offer: Side | None = None


@dataclass(frozen=True)
class Update:
    symbol: str
    sequence: int
    book: Book


@dataclass(frozen=True)
class Batch:
    published_at: pd.Timestamp
    changes: dict[str, Book]
    updates: tuple[Update, ...]
    cross_symbol_sequence_reversals: int

    @property
    def records(self) -> int:
        return len(self.updates)


def publication_time(session: date, raw_time: str) -> pd.Timestamp:
    if len(raw_time) != 15 or not raw_time.isascii() or not raw_time.isdigit():
        raise ValueError("Expected a 15-digit SIP publication clock")
    local = pd.Timestamp(
        f"{session.isoformat()} {raw_time[:2]}:{raw_time[2:4]}:{raw_time[4:6]}.{raw_time[6:]}"
    )
    return local.tz_localize("America/New_York").tz_convert("UTC")


def update_side(prior, action, row, side, published_at):
    participant, price, size, market_maker = (
        row[key].strip()
        for key in (
            f"OL {side} Participant",
            f"OL {side} Price",
            f"OL {side} Size",
            f"OL FINRA {side} MMID",
        )
    )
    if action == "keep":
        if any((participant, price, size, market_maker)):
            raise ValueError(f"Unchanged CTA {side} contains a side update")
        return prior
    if action == "clear":
        if participant or market_maker or not price or Decimal(price) != 0:
            raise ValueError(f"Invalid CTA {side} clear")
        if size and Decimal(size) != 0:
            raise ValueError(f"Invalid CTA {side} clear size")
        return Side(published_at)
    price_value = Decimal(price) if price else None
    size_value = Decimal(size) if size else None
    if (
        len(participant) != 1
        or price_value is None
        or not price_value.is_finite()
        or price_value <= 0
        or (size_value is not None and (not size_value.is_finite() or size_value < 0))
    ):
        raise ValueError(f"Invalid CTA {side} replacement")
    return Side(published_at, price_value, size_value, participant, market_maker or None)


def publication_batches(rows: Iterable[Mapping[str, str]], session: date) -> Iterator[Batch]:
    """Apply complete equal-time groups and keep each symbol's sequence independent."""
    books: dict[str, Book] = {}
    sequences: dict[str, int] = {}
    previous_time = None
    for raw_time, group in groupby(rows, key=lambda row: row["Time"]):
        published_at = publication_time(session, raw_time)
        if previous_time is not None and published_at <= previous_time:
            raise ValueError("CTA file is out of SIP publication order")
        previous_time = published_at
        changes = {}
        updates = []
        reversals = 0
        previous_sequence = None
        for row in group:
            symbol = row["Symbol"].strip()
            sequence = int(row["Sequence Number"])
            indicator = row["BOLO Indicator"]
            if row["Source of Quote"] != "C" or not symbol or indicator not in INDICATORS:
                raise ValueError("Unrecognized CTA BOLO update")
            if sequence <= sequences.get(symbol, 0):
                raise ValueError(f"CTA BOLO sequence did not advance for {symbol}")
            sequences[symbol] = sequence
            if previous_sequence is not None and sequence < previous_sequence:
                reversals += 1
            previous_sequence = sequence
            prior = books.get(symbol, Book())
            bid, offer = INDICATORS[indicator]
            book = Book(
                update_side(prior.bid, bid, row, "Bid", published_at),
                update_side(prior.offer, offer, row, "Offer", published_at),
            )
            books[symbol] = changes[symbol] = book
            updates.append(Update(symbol, sequence, book))
        yield Batch(published_at, changes, tuple(updates), reversals)
