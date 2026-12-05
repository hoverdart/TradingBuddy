import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_month_turn_coverage as month_turn  # noqa: E402


def test_month_turn_uses_complete_calendar_before_checking_split_bounds():
    (pair,) = month_turn.month_turn_pairs("2025-12-30", "2026-01-13").values()
    assert pair["status"] == "within_scope"
    assert pair["turn"]["entry_session_et"] == "2025-12-30"
    assert pair["turn"]["exit_session_et"] == "2026-01-06"
    assert pair["control"]["entry_session_et"] == "2026-01-07"
    assert pair["control"]["exit_session_et"] == "2026-01-13"
    assert pair["turn"]["elapsed_seconds"] != pair["control"]["elapsed_seconds"]

    (boundary,) = month_turn.month_turn_pairs("2025-12-31", "2026-01-13").values()
    assert boundary == {**pair, "status": "crosses_scope_boundary"}
    assert month_turn.summarize({"2025-12-31": boundary}, {})["counts"] == {
        "crosses_scope_boundary": 1
    }


def test_shortened_session_stays_in_the_exposure_and_evidence_stays_separate():
    pairs = month_turn.month_turn_pairs("2024-11-27", "2024-12-11")
    (pair,) = pairs.values()
    assert pair["turn"]["shortened_exposure_sessions_et"] == ["2024-11-29"]
    marks = month_turn.close_marks("present", ["event"])
    observations = {
        window[f"{side}_session_et"]: marks.copy()
        for window in (pair["turn"], pair["control"])
        for side in ("entry", "exit")
    }
    observations[pair["control"]["entry_session_et"]] = month_turn.close_marks("missing", ["event"])
    summary = month_turn.summarize(pairs, observations)
    assert summary["counts"]["within_scope"] == 1
    assert summary["counts"]["has_shortened_exposure_session"] == 1
    assert summary["counts"]["paired_arca_official_close_event"] == 1
    assert "paired_arca_closing_trade" not in summary["counts"]


def test_final_minute_requires_a_unique_completed_bar_at_the_scheduled_close():
    day = "2024-11-29"
    close = pd.Timestamp("2024-11-29T18:00:00Z")
    start = close - month_turn.MINUTE
    row = {
        "session_date": day,
        "event_time": start,
        "bar_start": start,
        "bar_end": close,
        "available_at": close,
        "availability_basis": month_turn.HISTORICAL_BAR_AVAILABILITY,
        "regular_session": True,
    }
    assert month_turn.final_minutes(pd.DataFrame([row]), {day: close}) == {day: True}
    for invalid in (
        [row, row],
        [{**row, "available_at": close + pd.Timedelta(microseconds=1)}],
        [{**row, "event_time": start - month_turn.MINUTE}],
    ):
        assert month_turn.final_minutes(pd.DataFrame(invalid), {day: close}) == {day: False}
