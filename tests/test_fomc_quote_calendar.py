import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_fomc_quote_calendar as fed  # noqa: E402

SESSION = date(2026, 12, 9)
RECEIVED = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)


def monthly_row(title, at, day):
    return (
        '<div class="row">'
        f'<div class="col-xs-2"><p>{at}</p></div>'
        f'<div class="col-xs-7"><p>{title}</p></div>'
        f'<div class="col-xs-3"><p>{day}</p></div></div>'
    )


def monthly_page():
    return (
        "<title>Federal Reserve Board - Calendar: December 2026</title>"
        + monthly_row("FOMC Minutes", "2:00 p.m.", 30)
        + monthly_row("FOMC Meeting", "2:00 p.m.", 9)
        + monthly_row('<a href="/live-broadcast.htm">FOMC Press Conference</a>', "2:30 p.m.", 9)
    )


def archived_page(url, content):
    body = content.encode()
    return {
        "url": url,
        "requested_at_utc": (RECEIVED - timedelta(seconds=1)).isoformat(),
        "received_at_utc": RECEIVED.isoformat(),
        "http_status": 200,
        "error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }


def test_fed_public_schedule_distinguishes_slots_from_a_stale_broadcast_and_receipt_time():
    annual = (
        '<div class="panel"><div class="panel-heading"><h4>2026 FOMC Meetings</h4></div>'
        '<div class="fomc-meeting"><div class="fomc-meeting__month">December</div>'
        '<div class="fomc-meeting__date">8-9*</div></div></div>'
    )
    pages = {
        "monthly": monthly_page(),
        "annual": annual,
        "broadcast": "<h3>FOMC Press Conference</h3><p>October 28, 2026</p>",
    }
    raw = json.dumps(
        {name: archived_page(url, pages[name]) for name, url in fed.urls(SESSION).items()}
    ).encode()
    prior = fed.replay(raw, SESSION, RECEIVED - timedelta(microseconds=1))
    assert prior["status"] == "calendar_unverified"
    assert prior["sources"] == {name: {"status": "not_observed"} for name in pages}
    report = fed.replay(raw, SESSION, RECEIVED)
    assert report["status"] == "calendar_verified"
    assert report["sources"]["monthly"]["meeting_slot"] == "2026-12-09T19:00:00+00:00"
    assert report["sources"]["monthly"]["press_conference_slot"] == "2026-12-09T19:30:00+00:00"
    assert report["sources"]["annual"]["economic_projections_planned"] is True
    assert report["sources"]["broadcast"]["page_matches_target"] is False
    assert report["actual_statement_receipt"] == "unmeasured"
    assert report["actual_press_conference_start"] == "unmeasured"


def test_duplicate_conference_slot_and_wrong_calendar_month_are_rejected():
    duplicate = monthly_page() + monthly_row("FOMC Press Conference", "3:00 p.m.", 9)
    with pytest.raises(ValueError, match="ambiguous"):
        fed.monthly_slots(duplicate, SESSION)
    with pytest.raises(ValueError, match="wrong month"):
        fed.monthly_slots(monthly_page().replace("December 2026", "November 2026"), SESSION)
