import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import probe_sector_quote_clock as probe  # noqa: E402

VALID = {"bp": 30, "ap": 31, "bs": 1, "as": 1}


def test_event_time_vector_uses_latest_visible_quote_without_fallback():
    at = pd.Timestamp("2019-01-02T14:32:05Z")
    older = at - timedelta(seconds=2)
    after = at + pd.Timedelta(nanoseconds=1)
    rows = {symbol: [(older, VALID)] for symbol in probe.SYMBOLS}
    rows["XLB"] += [(at, {**VALID, "bs": 0}), (after, VALID)]
    rows["XLC"] += [(at, VALID), (at, {**VALID, "ap": 32})]
    rows["XLE"] = [(after, VALID)]
    rows["XLF"] = [(older - pd.Timedelta(nanoseconds=1), VALID)]
    rows["XLI"] += [(older, VALID)]
    result = probe.cohort_status(probe.joint_event_time(rows, at))
    assert not result["all_present"]
    assert result["present"] == 7
    assert {symbol: result["symbols"][symbol]["status"] for symbol in probe.SYMBOLS[:5]} == {
        "XLB": "unusable",
        "XLC": "ambiguous",
        "XLE": "missing",
        "XLF": "stale",
        "XLI": "present",
    }


@pytest.mark.parametrize("late", [False, True])
def test_scheduled_capture_uses_observed_receipt_and_never_refetches(tmp_path, monkeypatch, late):
    session = date(2026, 12, 4)
    opening, mark, deadline = probe.session_bounds(session)
    assert opening == datetime(2026, 12, 4, 14, 30, tzinfo=UTC)
    assert mark == datetime(2026, 12, 4, 14, 32, 1, tzinfo=UTC)
    assert deadline == datetime(2026, 12, 4, 14, 32, 5, tzinfo=UTC)
    start = deadline - timedelta(seconds=1)
    receipt = deadline + timedelta(microseconds=1 if late else 0)
    body = json.dumps(
        {"quotes": {symbol: {**VALID, "t": start.isoformat()} for symbol in probe.SYMBOLS}}
    ).encode()
    calls = []

    class Clock(datetime):
        current = start

        @classmethod
        def now(cls, _timezone):
            return cls.current

    def get(url, *, params, allow_redirects, **_kwargs):
        assert url == probe.URL and params == probe.PARAMETERS
        assert not allow_redirects
        calls.append(url)
        Clock.current = receipt
        return SimpleNamespace(status_code=200, content=body)

    monkeypatch.setattr(probe, "datetime", Clock)
    monkeypatch.setattr(probe.requests, "get", get)
    monkeypatch.setenv("ALPACA_API_KEY", "test-key")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test-secret")
    monkeypatch.setenv("ALPACA_PAPER", "true")
    report = probe.capture(tmp_path, session)
    assert report["qualified"] is not late
    assert report["batch"]["present"] == 11
    assert report["received_at_utc"] == receipt.isoformat()
    assert probe.capture(tmp_path, session) == report and len(calls) == 1

    path = probe.scheduled_folder(tmp_path, session) / "capture.json"
    source = json.loads(path.read_bytes())
    source["sha256"] = "0" * 64
    path.write_text(json.dumps(source))
    with pytest.raises(ValueError, match="provenance mismatch"):
        probe.verify_capture(path, session)


def test_live_batch_reports_missing_bad_and_preopen_quotes():
    session = date(2026, 12, 4)
    opening, mark, _ = probe.session_bounds(session)
    body = {
        "XLB": {**VALID, "t": (opening - timedelta(microseconds=1)).isoformat()},
        "XLC": {**VALID, "t": (mark + timedelta(microseconds=1)).isoformat()},
        "XLE": {**VALID, "t": mark.replace(tzinfo=None).isoformat()},
        "XLF": {**VALID, "t": mark.isoformat()},
        "XLI": {**VALID, "t": (mark - timedelta(seconds=3)).isoformat()},
    }
    report = probe.quote_batch(json.dumps({"quotes": body}).encode(), mark, opening)
    assert report["present"] == 1
    assert not report["all_present"]
    assert {symbol: report["symbols"][symbol]["status"] for symbol in probe.SYMBOLS[:6]} == {
        "XLB": "before_regular_open",
        "XLC": "future",
        "XLE": "invalid",
        "XLF": "present",
        "XLI": "stale",
        "XLK": "missing",
    }


def test_out_of_window_capture_does_not_request_or_publish(tmp_path, monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, _timezone):
            return datetime(2026, 12, 4, 14, 31, tzinfo=UTC)

    monkeypatch.setattr(probe, "datetime", Clock)
    monkeypatch.setattr(probe.requests, "get", lambda *_a, **_kw: pytest.fail("Requested quotes"))
    with pytest.raises(ValueError, match="Outside the declared"):
        probe.capture(tmp_path, date(2026, 12, 4))
    assert not list(tmp_path.iterdir())
