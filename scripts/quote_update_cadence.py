"""Measure the timing of usable quote updates on a supplied clock."""

from datetime import timedelta
from itertools import pairwise

from check_sector_data_pilot import usable_quote

SECOND = timedelta(seconds=1)
MILLISECOND = timedelta(milliseconds=1)


def quote_update_cadence(rows, start, end):
    """Count occupied one-second intervals without filling any missing intervals."""
    updates = [(at, row) for at, row in rows if start <= at < end]
    qualifying = sorted(at for at, row in updates if usable_quote(row))
    longest_gap = max(right - left for left, right in pairwise([start, *qualifying, end]))
    return {
        "quote_updates": len(updates),
        "two_sided_updates": len(qualifying),
        "seconds_with_two_sided_update": len({(at - start) // SECOND for at in qualifying}),
        "seconds_in_window": (end - start) // SECOND,
        "longest_gap_milliseconds": round(longest_gap / MILLISECOND, 6),
    }
