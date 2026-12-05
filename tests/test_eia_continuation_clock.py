import importlib
from datetime import date
from pathlib import Path

import pandas as pd
import pytest


@pytest.fixture
def planner(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("plan_eia_continuation_clock")


def test_both_publisher_polls_fit_the_supplemental_capture(planner):
    repo = Path(__file__).resolve().parents[1]
    draft = planner.ClockDraft.model_validate_json((repo / planner.PROPOSAL).read_bytes())
    result = planner.report(draft, "synthetic")
    assert result["status"] == "draft"
    assert len(result["release_sessions"]) == 6
    first = result["release_sessions"][0]
    assert first["primary_window_end_utc"] == "2026-12-09T15:38:00+00:00"
    assert first["planned_capture_end_utc"] == "2026-12-09T15:44:00+00:00"
    after_first = first["scenarios"]["just_after_poll_1"]
    assert after_first["decision_cutoff_utc"] == "2026-12-09T15:37:00+00:00"
    assert after_first["decision_in_primary_window"]
    after_second = first["scenarios"]["just_after_poll_2"]
    assert after_second["decision_cutoff_utc"] == "2026-12-09T15:42:00+00:00"
    assert not after_second["decision_in_primary_window"]
    assert after_second["observation_in_supplemental_capture"]
    assert first["worst_case_observe_through_utc"] == first["planned_capture_end_utc"]
    assert first["additional_observation_minutes_after_primary_window"] == 6


def test_exact_minute_boundary_and_late_publisher_deadline(planner):
    repo = Path(__file__).resolve().parents[1]
    draft = planner.ClockDraft.model_validate_json((repo / planner.PROPOSAL).read_bytes())
    mark = pd.Timestamp("2026-12-09T15:30:00Z")
    last = mark + pd.Timedelta(minutes=8)
    window = planner.setup_window(mark, last, draft.timing)
    assert window["reference_start_utc"] == last.isoformat()
    assert planner.setup_window(mark, last + pd.Timedelta(microseconds=1), draft.timing) is None


def test_market_status_waits_for_supplemental_collection(planner, tmp_path):
    paired = importlib.import_module("audit_eia_matched_receipts")
    slot = planner.market.plan()[date(2026, 12, 9)]
    deadline = planner.market.planned_capture_end(slot) + planner.market.BAR_GRACE
    pending, _ = paired.market_evidence(
        tmp_path.resolve(), slot, deadline - pd.Timedelta(microseconds=1)
    )
    completed, _ = paired.market_evidence(tmp_path.resolve(), slot, deadline)
    assert pending == {"status": "pending"}
    assert completed == {"status": "unobserved"}
