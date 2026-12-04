"""Measure one eligible quote spread per second on a declared IEX or SIP clock."""

from statistics import median

from check_sector_data_pilot import usable_quote
from opening_quote_clock import MINUTE, event_books
from quote_update_cadence import SECOND


def spread_sampling(rows, start, feed):
    event_spreads = []
    last_by_second = {}
    for timestamp, books in event_books(rows, start, feed=feed):
        spread = None
        if len(books) == 1:
            (quote,) = books.values()
            if usable_quote(quote):
                bid, ask = quote["bp"], quote["ap"]
                spread = float(20_000 * (ask - bid) / (ask + bid))
                event_spreads.append(spread)
        last_by_second[(timestamp - start) // SECOND] = spread
    second_spreads = [spread for spread in last_by_second.values() if spread is not None]
    return {
        "unambiguous_timestamp_count": len(event_spreads),
        "median_by_unambiguous_timestamp_bps": round(median(event_spreads), 6)
        if event_spreads
        else None,
        "sampled_seconds": len(second_spreads),
        "seconds_without_update": MINUTE // SECOND - len(last_by_second),
        "seconds_with_unusable_or_conflicting_latest": len(last_by_second) - len(second_spreads),
        "median_by_second_bps": round(median(second_spreads), 6) if second_spreads else None,
    }


def received_second_spreads(records, start, feed):
    """Sample books that arrived by the end of the second containing their event."""
    visible, timely_seconds, late_seconds = [], set(), set()
    late_records = 0
    for event, quote, received in records:
        if not start <= event < start + MINUTE or received < event:
            raise ValueError("Quote event or receipt outside the spread sampling scope")
        second = (event - start) // SECOND
        if received > start + (second + 1) * SECOND:
            late_records += 1
            late_seconds.add(second)
        else:
            visible.append((event, quote))
            timely_seconds.add(second)
    visible.sort(key=lambda item: item[0])
    return {
        **spread_sampling(visible, start, feed),
        "records_received_after_second_end": late_records,
        "seconds_with_only_late_updates": len(late_seconds - timely_seconds),
    }
