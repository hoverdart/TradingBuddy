import base64
import json
import sys
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.data.alpaca import FetchError, Page
from tradingbuddy.data.snapshots import normalize
from tradingbuddy.data.validate import validate_quotes

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_overnight_quote_rollout as rollout  # noqa: E402
import compare_overnight_delayed_quotes as compare  # noqa: E402
import observe_overnight_delayed_quotes as delayed  # noqa: E402


def quote(timestamp):
    return {"t": timestamp.isoformat(), "bp": 99, "ap": 101, "bs": 1, "as": 2}


def quote_archive(path, feed, mark, timestamps):
    params = rollout.quote_request(feed, mark)
    payload = {
        "quotes": {"SPY": [quote(timestamp) for timestamp in timestamps]},
        "next_page_token": None,
    }
    body = json.dumps(payload).encode()
    path.write_text(
        json.dumps(
            {
                "kind": "quotes",
                "request": params,
                "pages": [
                    {
                        "request": params,
                        "body": base64.b64encode(body).decode(),
                        "sha256": sha256(body).hexdigest(),
                        "retrieved_at_utc": (mark + timedelta(minutes=17)).isoformat(),
                    }
                ],
            }
        )
    )


def test_overnight_coverage_does_not_fill_another_feed_or_the_regular_grid(tmp_path):
    session = rollout.SESSIONS["launch"]
    periods, opening, _ = rollout.windows(session)
    overnight, _ = periods["overnight_boundary"]
    assert overnight.isoformat() == "2026-12-07T02:00:00+00:00"

    class UnexpectedClient:
        def pages(self, *_):
            pytest.fail("Requested quotes before the historical availability window")

    pending = rollout.audit(
        tmp_path, session, overnight + timedelta(minutes=15), UnexpectedClient()
    )
    assert pending["windows"]["overnight_boundary"]["sip"]["status"] == "pending"

    minute = timedelta(minutes=1)
    tick = timedelta(microseconds=1)
    quote_archive(tmp_path / "overnight_boundary-sip.json", "sip", overnight, ())
    quote_archive(
        tmp_path / "overnight_boundary-boats.json",
        "boats",
        overnight,
        [overnight - tick, overnight, overnight + minute],
    )
    quote_archive(tmp_path / "regular_open-sip.json", "sip", opening, [opening - tick, opening])
    earlier = rollout.audit(tmp_path, session, overnight + timedelta(minutes=17) - tick)
    assert earlier["windows"]["overnight_boundary"]["sip"]["status"] == "not_observed"
    assert "symbols" not in earlier["windows"]["overnight_boundary"]["boats"]
    result = rollout.audit(tmp_path, session, opening + 20 * minute)
    overnight_sources = result["windows"]["overnight_boundary"]
    assert overnight_sources["sip"]["status"] == "verified_archive"
    assert overnight_sources["sip"]["symbols"]["SPY"]["before"]["quote_updates"] == 0
    boats = overnight_sources["boats"]["symbols"]["SPY"]
    assert boats["before"]["quote_updates"] == boats["after"]["quote_updates"] == 1
    assert boats["at_end_excluded"] == 1
    assert boats["events_in_regular_session"] == 0
    assert boats["observed_event_dates_et"] == ["2026-12-06"]
    regular = result["windows"]["regular_open"]["sip"]["symbols"]["SPY"]
    assert regular["events_in_regular_session"] == 1
    assert regular["observed_event_dates_et"] == ["2026-12-07"]


def test_overnight_snapshot_rows_keep_the_event_date_and_unknown_receipt():
    session = rollout.SESSIONS["launch"]
    periods, opening, _ = rollout.windows(session)
    overnight, _ = periods["overnight_boundary"]
    payload = {"quotes": {"SPY": [quote(overnight), quote(opening)]}}
    now = opening + timedelta(minutes=20)
    page = Page(json.dumps(payload).encode(), payload, {}, now.isoformat())
    frame = normalize(page, "quotes", "SPY", "sip", "not_applicable")
    assert frame.session_date.tolist() == ["2026-12-06", "2026-12-07"]
    assert frame.regular_session.tolist() == [False, True]
    assert frame.available_at.isna().all()
    assert (
        validate_quotes(frame, session.isoformat(), session.isoformat())["outside_regular_session"]
        == 1
    )


def test_failed_feed_request_does_not_become_an_empty_quote_archive(tmp_path, monkeypatch):
    class DeniedClient:
        def pages(self, kind, params):
            assert (kind, params["feed"]) == ("quotes", "boats")
            raise FetchError(403, "entitlement", "Subscription refused", "body")

    session = rollout.SESSIONS["reference"]
    periods, opening, closing = rollout.windows(session)
    overnight, _ = periods["overnight_boundary"]

    class Clock(datetime):
        @classmethod
        def now(cls, _zone):
            return opening + timedelta(seconds=1)

    monkeypatch.setattr(rollout, "datetime", Clock)
    args = (tmp_path, "overnight_boundary", "boats", overnight, opening, closing, opening)
    denied = rollout.inspect_window(*args, DeniedClient())
    assert denied["status"] == "request_failed"
    assert denied["failure"]["entitlement_refusal"]
    assert "symbols" not in denied
    assert rollout.inspect_window(*args, None)["status"] == "not_observed"
    observed_args = (*args[:-1], datetime.fromisoformat(denied["failure"]["received_at_utc"]))
    assert rollout.inspect_window(*observed_args, None) == denied


def test_delayed_stream_replay_uses_local_receipt_and_the_overnight_event_date(tmp_path):
    start, mark, end = delayed.marks()
    lead = timedelta(seconds=50)
    tick = timedelta(microseconds=1)
    started = start + delayed.DELAY - lead
    cutoff = end + delayed.DELAY
    deadline = cutoff + delayed.CAPTURE_GRACE
    frames = [
        (started, [{"T": "success", "msg": "connected"}]),
        (started, [{"T": "success", "msg": "authenticated"}]),
        (started, [{"T": "subscription", "quotes": ["XLF", "SPY"]}]),
        (mark + delayed.DELAY, [{**quote(mark), "T": "q", "S": "SPY"}]),
        (cutoff + tick, [{**quote(end - tick), "T": "q", "S": "XLF"}]),
        (deadline, [{**quote(end), "T": "q", "S": "SPY"}]),
    ]
    raw = "".join(
        json.dumps({"received_at": receipt.isoformat(), "raw": json.dumps(payload)}) + "\n"
        for receipt, payload in frames
    ).encode()
    attempt = tmp_path / delayed.ARCHIVE / str(delayed.SESSION) / "capture"
    attempt.mkdir(parents=True)
    (attempt / "frames.jsonl").write_bytes(raw)
    manifest = {
        "mode": "capture",
        "endpoint": delayed.URL,
        "feed": delayed.FEED,
        "regular_session_date_et": str(delayed.SESSION),
        "requested_quotes": list(delayed.SYMBOLS),
        "started_at_utc": started.isoformat(),
        "finished_at_utc": deadline.isoformat(),
        "frames_sha256": sha256(raw).hexdigest(),
        "interruption": None,
    }
    (attempt / "manifest.json").write_text(json.dumps(manifest))
    report = delayed.verify(attempt)
    assert report["status"] == "verified_capture"
    assert report["overnight_event_date_et"] == "2026-12-06"
    assert report["regular_session_date_et"] == "2026-12-07"
    checkpoints = report["quote_checkpoints"]
    assert checkpoints["undelayed_window_end"]["status"] == "not_observed"
    assert "symbols" not in checkpoints["undelayed_window_end"]
    assert checkpoints["delayed_window_end"]["symbols"]["SPY"]["after"]["quote_updates"] == 1
    assert checkpoints["delayed_window_end"]["symbols"]["XLF"]["after"]["quote_updates"] == 0
    assert checkpoints["capture_deadline"]["symbols"]["XLF"]["after"]["quote_updates"] == 1
    assert checkpoints["capture_deadline"]["symbols"]["SPY"]["after"]["quote_updates"] == 1
    assert report["first_post_boundary_quote_received_at_utc"]["XLF"] == (cutoff + tick).isoformat()

    historical = tmp_path / rollout.ARCHIVE / "launch"
    historical.mkdir(parents=True)
    quote_archive(historical / "overnight_boundary-sip.json", "sip", mark, [mark, end])
    assert compare.compare(tmp_path, deadline)["historical_status"] == "not_observed"
    reconciliation = compare.compare(tmp_path, mark + timedelta(minutes=17))
    assert reconciliation["status"] == "compared"
    compared = reconciliation["checkpoints"]
    assert compared["delayed_window_end"]["symbols"]["SPY"] == {
        "exact_matches": 1,
        "stream_only": 0,
        "historical_only": 0,
        "timestamps_with_unmatched_quotes_in_both_sources": 0,
    }
    assert compared["delayed_window_end"]["symbols"]["XLF"]["stream_only"] == 0
    assert compared["capture_deadline"]["symbols"]["XLF"]["stream_only"] == 1

    (attempt / "manifest.json").write_text(
        json.dumps({**manifest, "interruption": "ConnectionClosedError"})
    )
    assert delayed.verify(attempt)["status"] == "incomplete_capture"
