import importlib
import json
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

READY = datetime(2026, 12, 11, 15, 1, tzinfo=UTC) + timedelta(microseconds=200)
TICK = timedelta(microseconds=1)
DEADLINE = READY.replace(microsecond=0, second=45)
SUBSCRIBED = READY - timedelta(minutes=32)


@pytest.fixture
def handoff(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("opening_quote_handoff")


def frame(event, receipt, *, bid=100, ask=101, symbol="XLF", venue="V"):
    quote = {
        "T": "q",
        "S": symbol,
        "t": event.isoformat(),
        "bp": bid,
        "ap": ask,
        "bs": 2,
        "as": 2,
        "bx": venue,
        "ax": venue,
    }
    return (
        json.dumps({"received_at": receipt.isoformat(), "raw": json.dumps([quote])}) + "\n"
    ).encode()


def test_first_subsequent_quote_excludes_reordered_wrong_venue_and_conflicting_books(handoff):
    qualifying = frame(READY + 7 * TICK, READY + 8 * TICK)
    raw = b"".join(
        [
            frame(READY - TICK, READY),
            frame(READY, READY + TICK),
            frame(READY + TICK, READY + 2 * TICK, symbol="SPY"),
            frame(READY + 2 * TICK, READY + 3 * TICK, venue="T"),
            frame(READY + 4 * TICK, READY + 3 * TICK),
            frame(READY + 4 * TICK, READY + 5 * TICK, bid=98),
            frame(READY + 4 * TICK, READY + 5 * TICK, bid=99),
            frame(READY + 5 * TICK, READY + 6 * TICK, bid=102),
            qualifying,
            qualifying,
            frame(READY + 9 * TICK, READY + 11 * TICK),
        ]
    )
    result = handoff.quote_handoff(raw, READY, DEADLINE, [SUBSCRIBED], [])
    assert result["status"] == "subsequent_quote_received"
    assert result["quote_event_at_utc"] == (READY + 7 * TICK).isoformat()
    assert result["quote_received_at_utc"] == (READY + 8 * TICK).isoformat()
    assert result["wait_after_bar_commit_ns"] == 8_000
    assert result["quote_event_age_at_receipt_ns"] == 1_000
    assert result["quote_frame_sha256s"] == [sha256(qualifying).hexdigest()]


def test_handoff_does_not_cross_the_existing_deadline_or_reconnect(handoff):
    on_deadline = frame(DEADLINE - TICK, DEADLINE)
    late_quote = frame(DEADLINE, DEADLINE + TICK)
    assert handoff.quote_handoff(on_deadline, READY, DEADLINE, [SUBSCRIBED], [])["status"] == (
        "subsequent_quote_received"
    )
    assert handoff.quote_handoff(late_quote, READY, DEADLINE, [SUBSCRIBED], [])["status"] == (
        "subsequent_quote_not_observed"
    )
    assert (
        handoff.quote_handoff(
            on_deadline, READY, DEADLINE, [SUBSCRIBED, READY + 4 * TICK], [READY + 2 * TICK]
        )["status"]
        == "subscription_changed_before_quote"
    )
    assert handoff.quote_handoff(on_deadline, READY, DEADLINE, [SUBSCRIBED], [READY])["status"] == (
        "subscription_unavailable_at_bar_commit"
    )
    assert handoff.quote_handoff(on_deadline, None, DEADLINE, [SUBSCRIBED], [])["status"] == (
        "required_bar_commits_unavailable"
    )
    assert (
        handoff.quote_handoff(late_quote, DEADLINE + TICK, DEADLINE, [SUBSCRIBED], [])["status"]
        == "required_bars_committed_after_deadline"
    )
