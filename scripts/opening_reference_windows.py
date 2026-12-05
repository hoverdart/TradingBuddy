"""Check opening-range and trailing-reference inputs by completed-minute boundary."""

from datetime import timedelta

OPENING_RANGE_MINUTES = 30
MINUTE = timedelta(minutes=1)


def reference_windows(expected, available_at, offsets):
    windows = {}
    for offset in offsets:
        if not OPENING_RANGE_MINUTES < offset <= len(expected):
            continue
        cutoff = expected[offset - 1] + MINUTE
        visible = [
            stamp in available_at and available_at[stamp] <= cutoff for stamp in expected[:offset]
        ]
        last_gap = max((index for index, present in enumerate(visible) if not present), default=-1)
        contiguous = offset - last_gap - 1
        windows[str(offset)] = {
            "cutoff_utc": cutoff.isoformat(),
            "opening_range_and_test_pair_complete": all(visible[:OPENING_RANGE_MINUTES])
            and all(visible[-2:]),
            "max_complete_trailing_lookback_minutes": max(0, contiguous - 2),
        }
    return windows
