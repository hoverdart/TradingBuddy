"""Check whether books at one quote timestamp agree on both prices."""

from collections.abc import Iterable
from decimal import Decimal
from typing import Literal


def price_agreement(
    books: Iterable[tuple[Decimal | None, Decimal | None, bool]],
) -> Literal["two_sided_quote", "conflicting_quotes", "unusable_quote"]:
    rows = tuple(books)
    if len({(bid, ask) for bid, ask, _ in rows}) > 1:
        return "conflicting_quotes"
    if not rows or not all(usable for _, _, usable in rows):
        return "unusable_quote"
    return "two_sided_quote"
