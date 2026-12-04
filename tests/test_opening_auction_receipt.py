import base64
import json
import sys
from datetime import date, timedelta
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
