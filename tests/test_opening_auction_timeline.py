import base64
import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_auction_timeline as timeline  # noqa: E402
import observe_opening_auction_receipt as auction  # noqa: E402
import probe_delayed_sip_trades as stream  # noqa: E402

SESSION = date(2026, 12, 4)
OPENED = stream.opening_time(SESSION)
DELAYED_OPEN = OPENED + stream.DELAY
DELAYED_CUTOFF = DELAYED_OPEN + stream.OPENING_LENGTH
DEADLINE = DELAYED_CUTOFF + stream.CAPTURE_GRACE


def archive_poll(root, name, *, status=200, prices=None, received_at=None):
    target, cutoff = auction.receipt_window(OPENED, name)
    payload = (
        {"message": "unavailable"}
        if status != 200
        else {
            "next_page_token": None,
            "auctions": {
                symbol: [
                    {
                        "d": SESSION.isoformat(),
                        "o": [{"x": "P", "c": "O", "t": OPENED.isoformat(), "p": price, "s": 100}],
                    }
                ]
                for symbol, price in prices.items()
            },
        }
    )
    body = json.dumps(payload).encode()
    receiver = root / auction.ARCHIVE / SESSION.isoformat() / f"{name}.json"
    receiver.parent.mkdir(parents=True, exist_ok=True)
    receiver.write_text(
        json.dumps(
            {
                "endpoint": auction.URL,
                "session_date_et": SESSION.isoformat(),
                "poll": name,
                "started_at_utc": target.isoformat(),
                "error": None if status == 200 else "http_error",
                "pages": [
                    {
                        "request": auction.auction_request(OPENED),
                        "received_at_utc": (received_at or cutoff).isoformat(),
                        "http_status": status,
                        "body": base64.b64encode(body).decode(),
                        "sha256": sha256(body).hexdigest(),
                    }
                ],
            }
        )
    )


def archive_stream(root, *, minutes=stream.OPENING_MINUTES):
    directory = stream.opening_archive_parent(root, SESSION, minutes) / "attempt-fixture"
    deadline = OPENED + minutes * stream.MINUTE + stream.DELAY + stream.CAPTURE_GRACE
    directory.mkdir(parents=True)
    opening = {
        "T": "t",
        "S": "SPY",
        "x": "P",
        "z": "B",
        "t": OPENED.isoformat(),
        "i": 1,
        "p": 100,
        "s": 100,
        "c": ["O"],
    }
    revised = {
        "T": "c",
        "S": "SPY",
        "x": "P",
        "z": "B",
        "t": (OPENED + stream.OPENING_LENGTH).isoformat(),
        "oi": 1,
        "op": 100,
        "os": 100,
        "oc": ["O"],
        "ci": 2,
        "cp": 101,
        "cs": 100,
        "cc": ["O"],
    }
    body = "".join(
        json.dumps({"received_at": arrival.isoformat(), "raw": json.dumps(batch)}) + "\n"
        for arrival, batch in (
            (DELAYED_OPEN, [opening, {**opening, "S": "XLF", "p": 48}]),
            (DELAYED_CUTOFF + timedelta(seconds=1), [revised]),
        )
    ).encode()
    (directory / "frames.jsonl").write_bytes(body)
    (directory / "manifest.json").write_text(
        json.dumps(
            {
                "provider": stream.URL,
                "feed": stream.FEED,
                "session_date_et": SESSION.isoformat(),
                "started_at": (DELAYED_OPEN - stream.MINUTE).isoformat(),
                "finished_at": deadline.isoformat(),
                "subscription": {
                    "received_at": (DELAYED_OPEN - timedelta(seconds=40)).isoformat(),
                    "raw": json.dumps([{"T": "subscription", "trades": ["SPY", "XLF"]}]),
                },
                "interruption": None,
                "frames_sha256": sha256(body).hexdigest(),
                **({"opening_minutes": minutes} if minutes != stream.OPENING_MINUTES else {}),
            }
        )
    )


def test_delayed_correction_preserves_the_original_opening_identity(tmp_path):
    archive_poll(tmp_path, "before_decision", status=403)
    archive_poll(tmp_path, "after_first_minute_delay", prices={"SPY": 100, "XLF": 48})
    archive_poll(tmp_path, "after_delayed_cutoff", prices={"SPY": 101})
    archive_stream(tmp_path)

    earlier = timeline.audit(tmp_path, SESSION, DELAYED_CUTOFF)
    assert earlier["stream_capture"]["status"] == "pending"
    assert earlier["checkpoints"]["regular_cutoff"]["auction"]["http_statuses"] == [403]
    assert earlier["checkpoints"]["delayed_cutoff"]["status"] == "identity_unverified"
    assert earlier["checkpoints"]["capture_deadline"]["status"] == "pending"

    report = timeline.audit(tmp_path, SESSION, DEADLINE)
    assert report["trade_feed"] == "delayed_sip" and report["auction_feed"] == "sip"
    views = report["checkpoints"]
    assert views["delayed_cutoff"]["symbols"]["SPY"] == {
        "status": "matched",
        "original_trade_id": 1,
    }
    assert views["capture_deadline"]["symbols"]["SPY"] == views["delayed_cutoff"]["symbols"]["SPY"]
    assert views["capture_deadline"]["symbols"]["XLF"]["status"] == "auction_identity_missing"


def test_late_auction_receipt_does_not_supply_identity_at_the_deadline(tmp_path):
    after = DEADLINE + timedelta(microseconds=1)
    archive_poll(tmp_path, "after_delayed_cutoff", prices={"SPY": 100}, received_at=after)
    archive_stream(tmp_path)
    before = timeline.audit(tmp_path, SESSION, DEADLINE)["checkpoints"]["capture_deadline"]
    assert before["auction"] == {"status": "not_observed"}
    actual = timeline.audit(tmp_path, SESSION, after)["checkpoints"]["capture_deadline"]
    assert actual["auction"]["status"] == "received_after_checkpoint"
    assert "symbols" not in actual


def test_reference_audit_requires_the_ten_minute_capture_and_retains_minute_gaps(tmp_path):
    archive_poll(tmp_path, "after_first_minute_delay", prices={"SPY": 100, "XLF": 48})
    archive_stream(tmp_path)
    deadline = OPENED + 10 * stream.MINUTE + stream.DELAY + stream.CAPTURE_GRACE
    assert timeline.audit_reference_clocks(tmp_path, SESSION, deadline)["stream_capture"] == {
        "status": "not_observed"
    }
    archive_stream(tmp_path, minutes=10)

    report = timeline.audit_reference_clocks(tmp_path, SESSION, deadline)
    assert report["scope"] == "opening_vwap_reference_input_receipts_only"
    assert report["stream_capture"]["status"] == "verified_capture"
    assert (
        report["checkpoints"]["5"]["reference_event_cutoff_utc"]
        == (OPENED + 5 * stream.MINUTE).isoformat()
    )
    for length in (5, 10):
        checkpoint = report["checkpoints"][str(length)]
        evidence = checkpoint["symbols"]["SPY"]
        assert evidence["auction_trade_identity"] == {"status": "matched", "original_trade_id": 1}
        assert evidence["trade_receipt_coverage"] == {
            "trade_messages_received": 1,
            "missing_minute_starts_utc": [
                (OPENED + offset * stream.MINUTE).isoformat() for offset in range(1, length)
            ],
        }
