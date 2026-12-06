import importlib
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

TICK = timedelta(microseconds=1)
QUOTE = {"bp": 100, "ap": 101, "bs": 5, "as": 5}


@pytest.fixture
def probe(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_wholesale_quote_snapshots")


def test_scheduled_snapshot_runner_never_refetches_and_only_uses_iex(probe, monkeypatch, tmp_path):
    transport = importlib.import_module("probe_sector_quote_clock")
    publication = importlib.import_module("opening_receipt_publication")
    archive = tmp_path.resolve()
    folder = archive / "snapshots"
    requested = []
    clock = probe.LAUNCH

    class Clock(transport.datetime):
        @classmethod
        def now(cls, _timezone):
            return clock

    def advance(seconds):
        nonlocal clock
        clock += timedelta(seconds=seconds)

    def get(url, *, params, allow_redirects, **_kwargs):
        assert url == transport.URL
        assert params == {"symbols": "XLI,SPY", "feed": "iex"}
        assert not allow_redirects
        requested.append(clock)
        body = {"quotes": {symbol: {**QUOTE, "t": clock.isoformat()} for symbol in probe.SYMBOLS}}
        advance(0.1)
        return SimpleNamespace(status_code=200, content=json.dumps(body).encode())

    monkeypatch.setattr(transport, "datetime", Clock)
    monkeypatch.setattr(transport.requests, "get", get)
    monkeypatch.setattr(probe, "now_utc", lambda: clock)
    monkeypatch.setattr(probe, "sleep", advance)
    monkeypatch.setattr(publication, "now_utc", lambda: clock + TICK)
    monkeypatch.setattr(
        probe.Credentials, "from_environment", lambda: SimpleNamespace(key="test", secret="test")
    )
    assert not probe.run_due(folder, clock - TICK)
    assert not folder.exists()
    assert probe.run_due(folder, clock)
    assert requested == list(probe.SLOTS.values())
    assert probe.run_due(folder, clock)
    assert requested == list(probe.SLOTS.values())

    first, second = tuple(probe.SLOTS)[:2]
    cutoff = probe.SLOTS[second]
    before = probe.readout(archive, folder, cutoff)["snapshots"]
    assert before[first]["status"] == "observed"
    assert before[first]["batch"]["all_present"]
    assert before[second] == {"status": "pending"}
    assert before[first]["census_pairs_visible_at_publication"] == []

    def census(*_):
        return {
            "attempts": {
                "plus-1m": {
                    "status": "verified",
                    "available_at_utc": (probe.SLOTS["+60s"] + timedelta(seconds=1)).isoformat(),
                    "revision": {},
                },
                "plus-6m": {"status": "pending"},
            }
        }

    monkeypatch.setattr(probe.publisher, "replay", census)
    after = probe.readout(archive, folder, clock + TICK)["snapshots"]
    assert after["+60s"]["census_pairs_visible_at_publication"] == []
    assert after["+120s"]["census_pairs_visible_at_publication"] == ["plus-1m"]
    assert all(row["batch"]["all_present"] and row["qualified"] for row in after.values())


def test_late_http_receipt_and_invalid_quotes_remain_visible_without_qualification(
    probe, monkeypatch, tmp_path
):
    transport = importlib.import_module("probe_sector_quote_clock")
    publication = importlib.import_module("opening_receipt_publication")
    start = probe.SLOTS["+5s"]
    received = start + probe.WINDOW + TICK
    available = received + TICK
    folder = tmp_path.resolve()
    body = {
        "quotes": {
            "XLI": {**QUOTE, "t": start.isoformat()},
            "SPY": {**QUOTE, "t": (received + TICK).isoformat()},
        }
    }

    class Clock(transport.datetime):
        @classmethod
        def now(cls, _timezone):
            return received

    monkeypatch.setattr(transport, "datetime", Clock)
    monkeypatch.setattr(
        transport.requests,
        "get",
        lambda *_a, **_kw: SimpleNamespace(status_code=200, content=json.dumps(body).encode()),
    )
    record = transport.request_capture(
        probe.SESSION, SimpleNamespace(key="test", secret="test"), start, symbols=probe.SYMBOLS
    )
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(folder / "response.json", record)
    market_open = probe.opening()
    assert probe.read_slot(folder, start, market_open, received) == {"status": "unobserved"}
    observed = probe.read_slot(folder, start, market_open, available)
    assert observed["status"] == "outside_receipt_window"
    assert not observed["qualified"] and not observed["published_by_deadline"]
    assert observed["batch"]["symbols"]["XLI"]["status"] == "stale"
    assert observed["batch"]["symbols"]["SPY"]["status"] == "future"

    path = folder / "response.json"
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="checksum mismatch"):
        probe.read_slot(folder, start, market_open, available)
