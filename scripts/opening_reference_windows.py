"""Check opening-range and trailing-reference inputs by completed-minute boundary."""

from datetime import timedelta

OPENING_RANGE_MINUTES = 30
WICK_INPUT_MINUTES = 35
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


def wick_input_windows(expected, available_at, positive_volume):
    """Check the frozen H2 input history before each eligible candle close."""
    windows = {}
    for offset in range(WICK_INPUT_MINUTES, len(expected) + 1, 5):
        history = expected[:offset]
        final = history[-1]
        cutoff = final + MINUTE
        absent = [minute.isoformat() for minute in history if minute not in available_at]
        late = [
            minute.isoformat()
            for minute in history
            if minute in available_at and available_at[minute] > cutoff
        ]
        final_positive_at_cutoff = (
            final in positive_volume
            if final in available_at and available_at[final] <= cutoff
            else None
        )
        if absent or late:
            status = "history_incomplete_at_cutoff"
        elif not final_positive_at_cutoff:
            status = "final_minute_lacks_positive_volume"
        else:
            status = "inputs_available_at_cutoff"
        windows[str(offset)] = {
            "cutoff_utc": cutoff.isoformat(),
            "status": status,
            "required_minutes": offset,
            "unrecorded_minutes": absent,
            "minutes_available_after_cutoff": late,
            "final_minute_positive_volume_at_cutoff": final_positive_at_cutoff,
            "first_complete_history_at_utc": (
                max(available_at[minute] for minute in history).isoformat() if not absent else None
            ),
        }
    return windows
