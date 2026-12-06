import importlib
import json
from datetime import timedelta
from pathlib import Path

import pytest


@pytest.mark.parametrize("late", [False, True])
def test_h1_account_view_respects_publication_and_preserves_cash_unknown(
    monkeypatch, tmp_path, late
):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    recorder = importlib.import_module("observe_h1_paper_account")
    publication = importlib.import_module("opening_receipt_publication")
    summary = importlib.import_module("check_opening_research_receipts")
    session = recorder.SESSION
    start, cutoff = recorder.observation_window(session)
    tick = timedelta(microseconds=1)
    published = cutoff + tick if late else cutoff
    completed = cutoff - tick
    row = {
        "endpoint": recorder.BASE,
        "started_at_utc": start.isoformat(),
        "completed_at_utc": completed.isoformat(),
        "identity_verified_twice": True,
        "status": "matching_empty_observations",
        "blockers": [],
        "market_clock": {"regular_session_open": True},
        "settled_cash_evidence": {"status": "unverified"},
    }
    assert (
        recorder.record(
            tmp_path,
            session,
            clock=lambda: start - tick,
            read=lambda: pytest.fail("premature request"),
        )["status"]
        == "outside_observation_window"
    )
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    clocks = iter((start, published))
    saved = recorder.record(tmp_path, session, clock=lambda: next(clocks), read=lambda: row)
    assert recorder.view(tmp_path, session, cutoff - tick)["status"] == "pending"
    if late:
        assert recorder.view(tmp_path, session, cutoff)["status"] == "not_observed"
        assert saved["status"] == "published_after_cutoff"
        assert "settled_cash_evidence" not in saved
    else:
        assert saved["status"] == "observed_by_cutoff" and saved["regular_session_open"] is True
        assert saved["settled_cash_evidence"]["status"] == "unverified"
    assert saved["cash_account_eligibility"] == "unverified"

    checked_at = cutoff + timedelta(minutes=52)
    report = summary.session_status(tmp_path, session, checked_at, include_h1_paper_account=True)
    assert report["h1_paper_account_observation"] == {
        "scheduled_at_utc": cutoff.isoformat(),
        **saved,
    }
    assert "h1_paper_account_observation" not in summary.session_status(
        tmp_path, session, checked_at
    )

    def premarket(root, requested, at, decision_cutoff):
        assert (root, requested, at, decision_cutoff) == (tmp_path, session, checked_at, cutoff)
        return {"status": "observed", "purpose": "premarket_status_on_this_subscription_only"}

    def quote_reference(root, requested, at):
        assert (root, requested, at) == (tmp_path, session, checked_at)
        return {"status": "verified", "basis": "post_capture_local_frame_receipts"}

    monkeypatch.setattr(summary.premarket_status, "view", premarket)
    monkeypatch.setattr(summary.quote_conditions, "paper_quote_view", quote_reference)
    readout = summary.session_status(
        tmp_path,
        session,
        checked_at,
        include_h1_inputs=True,
        include_h1_reconciliation=True,
        include_h1_quote_visibility=True,
        include_h1_paper_account=True,
        include_h1_readout=True,
    )[summary.H1_READOUT_SECTION]
    assert readout["status"] == "requires_review"
    assert readout["paper_account_observation_status"] == saved["status"]
    assert readout["decision_cutoff_utc"] == cutoff.isoformat()
    assert readout["independent_quote_deadline_utc"] == (cutoff + timedelta(seconds=45)).isoformat()
    assert readout["cash_account_eligibility"] == "unverified"
    assert readout["xlf_bar_inputs_available_by_cutoff"] is None
    assert (
        readout["premarket_subscription"]["purpose"] == "premarket_status_on_this_subscription_only"
    )
    assert (
        readout["post_capture_paper_quote_reference"]["basis"]
        == "post_capture_local_frame_receipts"
    )

    report_path = tmp_path / summary.STATUS_ARCHIVE / f"{(checked_at + tick):{summary.STAMP}}.json"
    report_path.parent.mkdir(parents=True)
    report_path.write_text(
        json.dumps(
            {
                "scope": "scheduled_opening_research_input_receipts",
                "checked_at_utc": checked_at.isoformat(),
                "available_at_utc": (checked_at + tick).isoformat(),
                "include_h1_paper_account": True,
                "sessions": [report],
            }
        )
    )
    assert (
        "h1_paper_account_observation"
        in summary.verify_saved_report(report_path, tmp_path, checked_at + tick)[
            "verified_sections"
        ][session.isoformat()]
    )


def test_h1_retry_publishes_saved_failure_at_its_real_clock(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    recorder = importlib.import_module("observe_h1_paper_account")
    publication = importlib.import_module("opening_receipt_publication")
    session = recorder.SESSION
    start, cutoff = recorder.observation_window(session)
    path = recorder.record_path(tmp_path, session)
    path.parent.mkdir(parents=True)
    payload = {
        "scope": recorder.SCOPE,
        "session_date_et": session.isoformat(),
        "collector_started_at_utc": start.isoformat(),
        "read_failed": "Timeout",
    }
    publication.publish(path, payload)
    retry = cutoff + timedelta(seconds=1)
    monkeypatch.setattr(publication, "now_utc", lambda: retry)
    result = recorder.record(
        tmp_path, session, clock=lambda: retry, read=lambda: pytest.fail("repeated request")
    )
    assert result["status"] == "published_after_cutoff"
    assert recorder.view(tmp_path, session, cutoff)["status"] == "not_observed"
    assert json.loads(path.read_bytes()) == payload
