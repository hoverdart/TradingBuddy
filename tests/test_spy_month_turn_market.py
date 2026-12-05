import base64
import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_month_turn_forward as forward  # noqa: E402
import observe_spy_month_turn_market as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402

SESSION = date(2026, 12, 30)


def response(url, payload, requested, received):
    raw = json.dumps(payload).encode()
    return {
        "url": url,
        "body": base64.b64encode(raw).decode(),
        "body_sha256": sha256(raw).hexdigest(),
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": 200,
        "error": None,
    }


def quote_fixture(timing):
    started = observer.stamp(timing["request_not_before_utc"])
    return response(
        observer.QUOTE_URL,
        {
            "symbol": "SPY",
            "quote": {"bp": 500, "ap": 500.01, "bs": 2, "as": 4, "t": started.isoformat()},
        },
        started,
        started + timedelta(milliseconds=500),
    )


def test_preclose_quote_requires_publication_strictly_before_broker_boundary():
    timing = observer.plan(SESSION, "preclose_iex")
    boundary = observer.stamp(timing["broker_reference_utc"])
    assert timing["launch_at_utc"] == "2026-12-30T20:49:00+00:00"
    assert timing["request_not_before_utc"] == "2026-12-30T20:49:45+00:00"
    assert observer.due_slot(observer.stamp(timing["launch_at_utc"])) == (SESSION, "preclose_iex")
    assert observer.due_slot(observer.stamp(timing["initial_request_end_exclusive_utc"])) is None
    record = {"timing": timing, "responses": [quote_fixture(timing)]}
    usable = observer.inspect(record, timing, boundary - timedelta(microseconds=1))
    assert usable["status"] == "two_sided_before_reference"
    assert usable["event_age_at_reference_ns"] == 15_000_000_000
    assert (
        observer.inspect(record, timing, boundary)["status"] == "publication_at_or_after_reference"
    )


def test_delayed_sip_auction_requires_complete_pagination_and_distinct_mark_types():
    timing = observer.plan(SESSION, "closing_sip")
    first = observer.stamp(timing["request_not_before_utc"])
    close = observer.stamp(timing["scheduled_close_utc"])
    assert first.isoformat() == "2026-12-30T21:20:00+00:00"
    assert observer.due_slot(first) == (SESSION, "closing_sip")
    params = observer.auction_parameters(close)
    base_url = f"{observer.AUCTION_URL}?{urlencode(params)}"
    official = {"x": "P", "c": "M", "p": 500, "s": 145, "t": close.isoformat()}
    first_page = response(
        base_url,
        {
            "auctions": {"SPY": [{"d": SESSION.isoformat(), "c": [official]}]},
            "next_page_token": "next",
        },
        first,
        first + timedelta(seconds=1),
    )
    next_page = response(
        f"{observer.AUCTION_URL}?{urlencode({**params, 'page_token': 'next'})}",
        {"auctions": {}, "next_page_token": None},
        first + timedelta(seconds=2),
        first + timedelta(seconds=3),
    )
    record = {"timing": timing, "responses": [first_page, next_page]}
    result = observer.inspect(record, timing, first + timedelta(seconds=4))
    assert result["status"] == "complete_response"
    assert result["arca_official_close_events_utc"] == [close.isoformat()]
    assert result["arca_closing_trade_events_utc"] == []
    assert (
        observer.inspect(
            {**record, "responses": [first_page]}, timing, first + timedelta(seconds=4)
        )["status"]
        == "unverified_pagination"
    )
    next_page["url"] = base_url
    with pytest.raises(ValueError, match="provenance disagrees"):
        observer.inspect(record, timing, first + timedelta(seconds=4))


def test_market_audit_withholds_a_later_publication_and_isolates_corruption(tmp_path, monkeypatch):
    timing = observer.plan(SESSION, "preclose_iex")
    boundary = observer.stamp(timing["broker_reference_utc"])
    published = boundary + timedelta(microseconds=1)
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    path = observer.path_for(tmp_path, SESSION, "preclose_iex")
    publication.publish_timed_report(path, {"timing": timing, "responses": [quote_fixture(timing)]})
    key = f"{SESSION}:preclose_iex"
    assert observer.audit(tmp_path, boundary)["slots"][key]["status"] == "no_published_receipt"
    after = observer.audit(tmp_path, published)
    assert after["slots"][key]["status"] == "publication_at_or_after_reference"
    assert after["slots"][f"{SESSION}:closing_sip"]["status"] == "pending"
    path.write_bytes(path.read_bytes() + b"\n")
    assert observer.audit(tmp_path, published)["slots"][key]["status"] == "unverifiable"


def test_auction_replay_waits_for_pagination_and_publication_after_the_start_window(tmp_path):
    timing = observer.plan(SESSION, "closing_sip")
    request_end = observer.stamp(timing["initial_request_end_exclusive_utc"])
    collection_end = observer.stamp(timing["collection_end_utc"])
    receipt_due = observer.stamp(timing["receipt_due_utc"])
    key = f"{SESSION}:closing_sip"
    assert observer.due_slot(request_end) is None
    assert collection_end - request_end == timedelta(minutes=2)
    assert receipt_due - collection_end == timedelta(minutes=1)
    assert observer.audit(tmp_path, collection_end)["slots"][key]["status"] == "pending"
    assert observer.audit(tmp_path, receipt_due)["slots"][key]["status"] == "no_published_receipt"


def test_forward_audit_preserves_official_close_and_isolates_sponsor_failure(tmp_path, monkeypatch):
    timing = observer.plan(SESSION, "closing_sip")
    first = observer.stamp(timing["request_not_before_utc"])
    close = observer.stamp(timing["scheduled_close_utc"])
    published = first + timedelta(seconds=2)
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    mark = {"x": "P", "c": "M", "p": 500, "s": 145, "t": close.isoformat()}
    page = response(
        f"{observer.AUCTION_URL}?{urlencode(observer.auction_parameters(close))}",
        {
            "auctions": {"SPY": [{"d": SESSION.isoformat(), "c": [mark]}]},
            "next_page_token": None,
        },
        first,
        first + timedelta(seconds=1),
    )
    path = observer.path_for(tmp_path, SESSION, "closing_sip")
    publication.publish_timed_report(path, {"timing": timing, "responses": [page]})
    _, sponsor_result = forward.sponsor.paths_for(tmp_path, "preclose-45")
    sponsor_result.parent.mkdir(parents=True)
    publication.marker_for(sponsor_result).write_text("invalid json")

    before = forward.audit(tmp_path, published - timedelta(microseconds=1))
    assert before["windows"]["turn"]["endpoints"][0]["closing_sip"]["status"] == "pending"
    result = forward.audit(tmp_path, published)
    assert result["turn_entry_sponsor"]["status_at_reference"] == "unverifiable"
    turn = result["windows"]["turn"]
    assert turn["endpoints"][0]["closing_sip"]["arca_official_close_events_utc"] == [
        close.isoformat()
    ]
    assert turn["unavailable_market_checks"] == ["turn_entry:preclose_iex"]
    assert turn["complete_auction_checks_without_unique_arca_trade"] == ["turn_entry"]
    assert len(result["windows"]["control"]["pending_market_checks"]) == 4
