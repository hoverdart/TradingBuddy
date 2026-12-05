import base64
import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_russell_reconstitution_close as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402

DECEMBER_11 = date(2026, 12, 11)


def encoded(payload):
    raw = json.dumps(payload).encode()
    return base64.b64encode(raw).decode(), sha256(raw).hexdigest()


def test_russell_checks_three_distinct_clocks_on_both_sessions(tmp_path):
    for day in observer.DATES:
        timings = [observer.plan(day, name) for name in observer.CHECKPOINTS]
        assert [row["launch_at_utc"][11:19] for row in timings] == [
            "20:49:00",
            "20:59:00",
            "21:20:00",
        ]
        for checkpoint, timing in zip(observer.CHECKPOINTS, timings, strict=True):
            assert observer.due_slot(observer.stamp(timing["launch_at_utc"])) == (day, checkpoint)
            assert observer.due_slot(observer.stamp(timing["request_end_exclusive_utc"])) is None
    before = observer.stamp("2026-12-10T20:40:00Z")
    assert all(
        row["status"] == "pending" for row in observer.audit(tmp_path, before)["slots"].values()
    )


def test_russell_quote_batch_respects_cutoff_and_keeps_symbol_states_separate(
    tmp_path, monkeypatch
):
    checkpoint = "before_broker_reference"
    timing = observer.plan(DECEMBER_11, checkpoint)
    started = observer.stamp(timing["request_not_before_utc"])
    cutoff = observer.stamp(timing["receipt_due_utc"])
    published = cutoff - timedelta(microseconds=1)
    quotes = {
        "IWM": {"t": started.isoformat(), "bp": 100, "ap": 100.01, "bs": 1, "as": 1},
        "SPY": {"t": started.isoformat(), "bp": 100, "ap": 0, "bs": 1, "as": 0},
    }
    body, digest = encoded({"quotes": quotes})
    packet = {
        "timing": timing,
        "started_at_utc": started.isoformat(),
        "source": {
            "url": observer.QUOTE_URL,
            "body": body,
            "body_sha256": digest,
            "requested_at_utc": started.isoformat(),
            "received_at_utc": (started + timedelta(seconds=1)).isoformat(),
            "http_status": 200,
            "error": None,
        },
    }
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    publication.publish_timed_report(observer.path_for(tmp_path, DECEMBER_11, checkpoint), packet)
    key = f"{DECEMBER_11}:{checkpoint}"
    before = observer.audit(tmp_path, published - timedelta(microseconds=1))["slots"][key]
    assert before["status"] == "pending"
    available = observer.audit(tmp_path, published)["slots"][key]
    assert available["symbols"]["IWM"]["status"] == "two_sided"
    assert available["symbols"]["IWM"]["age_at_cutoff_ns"] == 15_000_000_000
    assert available["symbols"]["SPY"]["status"] == "unusable_quote"
    assert observer.inspect(packet, timing, cutoff)["status"] == "publication_at_or_after_cutoff"


def test_russell_sip_auction_does_not_substitute_the_official_close_for_a_trade():
    _, close = observer.session_clocks(DECEMBER_11)
    started = close + timedelta(minutes=20)
    parameters = observer.auction_cohort(close)
    official = {"x": "P", "c": "M", "p": 100.01, "s": 100, "t": close.isoformat()}
    body, digest = encoded(
        {
            "next_page_token": None,
            "auctions": {
                "IWM": [{"d": str(DECEMBER_11), "c": [official]}],
                "SPY": [{"d": str(DECEMBER_11), "c": [{**official, "c": "6"}]}],
            },
        }
    )
    page = {
        "url": f"{observer.AUCTION_URL}?{urlencode(parameters)}",
        "body": body,
        "body_sha256": digest,
        "http_status": 200,
        "error": None,
        "requested_at_utc": started.isoformat(),
        "received_at_utc": (started + timedelta(seconds=1)).isoformat(),
    }
    published = started + timedelta(seconds=2)
    result = observer.auction_evidence([page], DECEMBER_11, close, started, published)
    assert result["symbols"]["IWM"] == {"closing_trade": [], "official_close": [close.isoformat()]}
    assert result["symbols"]["SPY"] == {"closing_trade": [close.isoformat()], "official_close": []}
    page["body"], page["body_sha256"] = encoded({"next_page_token": "more", "auctions": {}})
    with pytest.raises(ValueError, match="Incomplete closing-auction pagination"):
        observer.auction_evidence([page], DECEMBER_11, close, started, published)
