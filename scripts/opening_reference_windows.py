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


def input_timing(required, available_at, cutoff):
    absent = [minute.isoformat() for minute in required if minute not in available_at]
    late = [
        minute.isoformat()
        for minute in required
        if minute in available_at and available_at[minute] > cutoff
    ]
    first_complete = max(available_at[minute] for minute in required) if not absent else None
    return absent, late, first_complete


def h1_input_windows(expected, available_at, first_observer_deadline):
    """Check the frozen H1 opening range and the exact completed crossing pair."""
    windows = {}
    for offset in range(OPENING_RANGE_MINUTES + 1, len(expected) + 1):
        cutoff = expected[offset - 1] + MINUTE
        pair = expected[offset - 2 : offset]
        required = (
            expected[:OPENING_RANGE_MINUTES]
            + expected[max(OPENING_RANGE_MINUTES, offset - 2) : offset]
        )
        absent, late, complete = input_timing(required, available_at, cutoff)
        windows[str(offset)] = {
            "cutoff_utc": cutoff.isoformat(),
            "crossing_pair_minute_starts_utc": [minute.isoformat() for minute in pair],
            "required_minutes": len(required),
            "unrecorded_minutes": absent,
            "minutes_available_after_cutoff": late,
            "inputs_available_at_cutoff": not (absent or late),
            "first_complete_inputs_at_utc": complete.isoformat() if complete else None,
        }
        if offset == OPENING_RANGE_MINUTES + 1:
            windows[str(offset)].update(
                {
                    "observer_deadline_utc": first_observer_deadline.isoformat(),
                    "inputs_complete_by_observer_deadline": (
                        complete is not None and complete <= first_observer_deadline
                    ),
                }
            )
    return windows


def wick_input_windows(expected, available_at, positive_volume):
    """Check the frozen H2 input history before each eligible candle close."""
    windows = {}
    for offset in range(WICK_INPUT_MINUTES, len(expected) + 1, 5):
        history = expected[:offset]
        final = history[-1]
        cutoff = final + MINUTE
        absent, late, complete = input_timing(history, available_at, cutoff)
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
            "first_complete_history_at_utc": complete.isoformat() if complete else None,
        }
    return windows
