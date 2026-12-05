import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_opening_auction_receipt as observer  # noqa: E402


def auction_page(request, received, payload, *, status=200):
    body = json.dumps(payload).encode()
    return {
        "request": request,
        "received_at_utc": received.isoformat(),
        "http_status": status,
        "body": base64.b64encode(body).decode(),
        "sha256": sha256(body).hexdigest(),
    }


def fixture():
    session = date(2026, 12, 4)
    opened = observer.opening_time(session)
    first, cutoff = observer.receipt_window(opened, "before_decision")
    request = observer.auction_request(opened)
    mark = {"x": "P", "c": "O", "t": opened.isoformat(), "p": 100, "s": 1000}

    def with_symbol(symbol, token):
        return {
            "auctions": {symbol: [{"d": session.isoformat(), "o": [mark]}]},
            "next_page_token": token,
        }

    return cutoff, {
        "endpoint": observer.URL,
        "session_date_et": session.isoformat(),
        "poll": "before_decision",
        "started_at_utc": first.isoformat(),
        "error": None,
        "pages": [
            auction_page(request, first + timedelta(seconds=1), with_symbol("SPY", "more")),
            auction_page({**request, "page_token": "more"}, cutoff, with_symbol("XLF", None)),
        ],
    }


def test_all_auction_pages_must_be_received_before_the_decision_cutoff():
    cutoff, receipt = fixture()
    report = observer.verify(receipt)
    assert report["complete_response_by_cutoff"]
    assert all(
        symbol["unique_opening_trade_available_by_cutoff"] for symbol in report["symbols"].values()
    )

    receipt["pages"][1]["received_at_utc"] = (cutoff + timedelta(microseconds=1)).isoformat()
    late = observer.verify(receipt, include_trade_terms=True)
    assert not late["complete_response_by_cutoff"]
    assert all(
        not symbol["unique_opening_trade_available_by_cutoff"]
        for symbol in late["symbols"].values()
    )
    assert late["symbols"]["SPY"]["opening_trade_event_times_utc"]
    assert late["symbols"]["SPY"]["opening_trade_terms"] == []


def test_refused_continuation_stays_visible_without_certifying_the_auction():
    cutoff, receipt = fixture()
    later_request = receipt["pages"][1]["request"]
    receipt["pages"][1] = auction_page(
        later_request, cutoff, {"message": "fixture denial"}, status=403
    )
    receipt["error"] = "http_error"
    report = observer.verify(receipt)
    assert report["http_statuses"] == [200, 403]
    assert not report["complete_response_by_cutoff"]
    assert not report["symbols"]["SPY"]["unique_opening_trade_available_by_cutoff"]

    receipt["pages"][1]["sha256"] = "bad-digest"
    with pytest.raises(ValueError, match="checksum"):
        observer.verify(receipt)


def test_delayed_auction_arms_early_and_waits_for_its_request(monkeypatch, tmp_path):
    session = date(2026, 12, 11)
    opened = observer.opening_time(session)
    launched = opened + timedelta(minutes=15)
    target = opened + timedelta(minutes=16, seconds=5)
    requests = []

    class Clock:
        current = launched

        @classmethod
        def now(cls, tz):
            assert tz == UTC
            return cls.current

    def sleep(seconds):
        assert seconds == 65
        Clock.current += timedelta(seconds=seconds)

    def fetch(opened, credentials):
        requests.append(Clock.current)
        return [], "fixture_error"

    monkeypatch.setattr(observer, "datetime", Clock)
    monkeypatch.setattr(observer.time, "sleep", sleep)
    monkeypatch.setattr(observer, "fetch", fetch)
    observer.observe(session, tmp_path, None)
    assert requests == [target]
    receipt = tmp_path / observer.ARCHIVE / session.isoformat() / "after_first_minute_delay.json"
    assert datetime.fromisoformat(json.loads(receipt.read_bytes())["started_at_utc"]) == target


def test_delayed_auction_launch_window_has_no_overlap_with_following_poll():
    opened = observer.opening_time(date(2026, 12, 11))
    poll = "after_first_minute_delay"
    earliest, latest = observer.launch_window(opened, poll)
    assert earliest == opened + timedelta(minutes=14, seconds=50)
    assert latest == opened + timedelta(minutes=16, seconds=10)
    assert observer.receipt_window(opened, poll)[1] == opened + timedelta(minutes=16, seconds=50)
    assert latest < observer.launch_window(opened, "after_delayed_cutoff")[0]
