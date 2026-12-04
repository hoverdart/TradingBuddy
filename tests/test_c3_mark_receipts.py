import base64
import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_c3_mark_receipts as c3  # noqa: E402


def test_prior_close_selects_previous_exchange_session_and_only_visible_versions():
    previous, current = c3.market_sessions(date(2026, 12, 7))
    assert previous.Index.date() == date(2026, 12, 4)
    cutoff = current.open + c3.HALF_HOUR
    entries = [
        {"available_at_utc": at.isoformat(), "source_sha256": label}
        for at, label in (
            (previous.close - timedelta(seconds=1), "before_scheduled_close"),
            (previous.close + timedelta(hours=2), "first_visible_close"),
            (cutoff + timedelta(microseconds=1), "later_revision"),
        )
    ]
    versions = {"2026-12-04": {"SPY": entries}}
    assert c3.current_close(versions, previous, previous.close)["status"] == "not_observed"
    assert c3.current_close(versions, previous, cutoff)["source_sha256"] == "first_visible_close"
    assert (
        c3.current_close(versions, previous, cutoff + timedelta(microseconds=1))["source_sha256"]
        == "later_revision"
    )
    assert c3.current_close(versions, current, cutoff)["status"] == "pending"


def test_late_window_quote_has_its_own_cutoff_and_retains_a_late_response(tmp_path):
    session = date(2026, 12, 4)
    _, market = c3.market_sessions(session)
    cutoff = market.close - c3.HALF_HOUR
    path = tmp_path / "quote.json"
    event = cutoff - timedelta(seconds=1)
    body = json.dumps(
        {"quotes": {"SPY": {"t": event.isoformat(), "bp": 100, "ap": 101, "bs": 1, "as": 1}}}
    ).encode()
    raw = {
        "endpoint": c3.entry_quote.URL,
        "parameters": c3.entry_quote.PARAMETERS,
        "session_date_et": session.isoformat(),
        "request_started_at_utc": (cutoff - timedelta(seconds=2)).isoformat(),
        "response_received_at_utc": cutoff.isoformat(),
        "http_status": 200,
        "transport_error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }
    path.write_text(json.dumps(raw))
    assert (
        c3.quote_mark(path, session, cutoff, cutoff - timedelta(microseconds=1), "c3_late_mark")[
            "status"
        ]
        == "pending"
    )
    assert c3.quote_mark(path, session, cutoff, cutoff, "c3_late_mark")["status"] == "two_sided"
    late = cutoff + timedelta(microseconds=1)
    raw["response_received_at_utc"] = late.isoformat()
    path.write_text(json.dumps(raw))
    assert c3.quote_mark(path, session, cutoff, cutoff, "c3_late_mark")["status"] == "not_observed"
    assert (
        c3.quote_mark(path, session, cutoff, late, "c3_late_mark")["status"]
        == "response_after_cutoff"
    )
