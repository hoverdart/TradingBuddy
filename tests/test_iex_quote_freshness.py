import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import probe_iex_quote_freshness as probe  # noqa: E402


def test_quote_receipt_checks_both_symbols_and_source_timestamps():
    tick = {"t": "2026-11-30T21:00:00.123456789Z", "bp": 50, "ap": 51, "bs": 1, "as": 1}
    payload = {"quotes": {"XLF": tick.copy(), "SPY": tick.copy()}}
    stamps = probe.quote_times(json.dumps(payload).encode())
    assert stamps["XLF"].isoformat() == "2026-11-30T21:00:00.123456789+00:00"

    payload["quotes"]["SPY"]["t"] = "2026-11-30T21:00:00"
    with pytest.raises(ValueError, match="Invalid exchange quote timestamp"):
        probe.quote_times(json.dumps(payload).encode())
    del payload["quotes"]["SPY"]
    with pytest.raises(ValueError, match="both requested symbols"):
        probe.quote_times(json.dumps(payload).encode())


@pytest.mark.parametrize("age", [1, 3])
def test_regular_session_receipt_rechecks_raw_quotes(tmp_path, monkeypatch, age):
    session = date(2026, 12, 1)
    start, end = probe.regular_bounds(session)
    assert start == datetime(2026, 12, 1, 14, 36, tzinfo=UTC)
    stamp = start + timedelta(seconds=10)
    tick = {
        "t": (stamp - timedelta(seconds=age)).isoformat(),
        "bp": 50,
        "ap": 51,
        "bs": 1,
        "as": 1,
    }
    raw = json.dumps({"quotes": {"XLF": tick, "SPY": tick}}).encode()

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return stamp

    def get(url, *, params, **kwargs):
        assert url == probe.URL and params == probe.PARAMS and not kwargs["allow_redirects"]
        return SimpleNamespace(status_code=200, content=raw)

    monkeypatch.setattr(probe, "datetime", Clock)
    monkeypatch.setenv("ALPACA_API_KEY", "test-key")
    monkeypatch.setenv("ALPACA_SECRET_KEY", "test-secret")
    monkeypatch.setenv("ALPACA_PAPER", "true")
    monkeypatch.setattr(probe.requests, "get", get)
    probe.fetch(tmp_path, timedelta(seconds=2), timedelta(seconds=5), session=session)
    assert probe.regular_status(tmp_path, session, stamp)["status"] == "pending"
    status = probe.regular_status(tmp_path, session, end)
    assert status["status"] == "verified"
    expected = "fresh_under_drill_limit" if age == 1 else "blocked"
    assert status["result"] == expected
    receipt_path = tmp_path / status["receipt"]
    saved = json.loads(receipt_path.read_text())
    saved["first_check"]["allowed"] = not saved["first_check"]["allowed"]
    receipt_path.write_text(json.dumps(saved))
    assert probe.regular_status(tmp_path, session, end) == {
        "status": "unverified",
        "reason": "Recorded quote gate disagrees with the raw response",
    }


def test_regular_session_probe_requires_the_declared_opening_window(tmp_path, monkeypatch):
    monkeypatch.setattr(
        probe.requests, "get", lambda *_a, **_kw: pytest.fail("made an out-of-window request")
    )
    with pytest.raises(ValueError, match="outside its opening window"):
        probe.fetch(tmp_path, timedelta(seconds=2), timedelta(seconds=5), session=date(2025, 1, 2))
