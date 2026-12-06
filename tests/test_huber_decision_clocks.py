import importlib
from datetime import timedelta
from pathlib import Path

import pytest

from tradingbuddy.data.calendar import schedule


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_huber_decision_clocks")


def test_input_clocks_require_the_same_snapshot_and_include_exact_cutoff(audit):
    decision = audit.stamp("2026-12-01T15:00:00Z")
    tick = timedelta(microseconds=1)
    terminal = (decision - tick).isoformat()
    snapshot = {
        "status": "verified",
        "opening_minutes_ready": 30,
        "terminal_page_received_at_utc": terminal,
        "manifest_sha256": "selected",
        "selection_sha256": "marker",
    }
    match = {
        "first_verification_available_at_utc": decision.isoformat(),
        "terminal_page_received_at_utc": terminal,
        "observation": "retained",
    }
    local = {
        "verified_snapshot_versions": {"bars": {"XLF": {"unselected": match}}},
        "observations": {"retained": {"observation_sha256": "local-proof"}},
    }

    def read(cutoff):
        return audit.input_evidence("2026-12-01", "opening", snapshot, local, "XLF", cutoff)

    result = read(decision)
    assert result["http_terminal_status"] == "by_decision"
    assert result["local_verification_status"] == "unobserved"
    local["verified_snapshot_versions"]["bars"]["XLF"]["selected"] = match
    assert read(decision - tick)["local_verification_status"] == "after_decision"
    at_decision = read(decision)
    assert at_decision["local_verification_status"] == "by_decision"
    assert at_decision["local_observation_sha256"] == "local-proof"

    match["terminal_page_received_at_utc"] = decision.isoformat()
    broken = read(decision)
    assert broken["http_terminal_status"] == "by_decision"
    assert broken["local_verification_status"] == "invalid_observation"


def test_clock_audit_uses_shortened_previous_session_and_admits_a_decision_at_its_cutoff(
    audit, monkeypatch, tmp_path
):
    calendar = schedule("2026-11-25", "2026-11-30")
    assert list(calendar.index.strftime("%Y-%m-%d")) == ["2026-11-25", "2026-11-27", "2026-11-30"]
    decision = audit.stamp("2026-11-30T15:00:00Z")
    monkeypatch.setattr(audit.inputs, "registered_calendar", lambda _: calendar)
    called = []

    def source(_root, day, timing, cutoff):
        called.append(day)
        assert cutoff == decision
        snapshot = (
            {
                "status": "verified",
                "closing_minute_ready": True,
                "opening_minutes_ready": 30,
                "terminal_page_received_at_utc": timing.close.isoformat(),
                "manifest_sha256": f"manifest-{day}",
                "selection_sha256": f"selection-{day}",
            }
            if day == "2026-11-27"
            else {"status": "not_yet_retrieved"}
        )
        return (
            dict.fromkeys(audit.inputs.SYMBOLS, snapshot),
            {"verified_snapshot_versions": {"bars": {}}},
        )

    monkeypatch.setattr(audit, "source_session", source)
    before = audit.audit(tmp_path, tmp_path, decision - timedelta(microseconds=1))
    assert before["decisions_due"] == 0 and not called
    result = audit.audit(tmp_path, tmp_path, decision)
    assert called == ["2026-11-27", "2026-11-30"]
    assert set(result["sessions"]) == {"2026-11-30"}
    assert result["input_totals"] == {
        "required_inputs": 4,
        "ready_under_bar_end_assumption": 2,
        "ready_with_terminal_http_receipt_by_decision": 2,
        "ready_with_local_verification_by_decision": 0,
    }
