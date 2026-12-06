import base64
import importlib
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

TICK = timedelta(microseconds=1)
QUOTE = {"bp": 100, "ap": 101, "bs": 5, "as": 5}
BAR = {"o": 100, "h": 101, "l": 100, "c": 100, "v": 5}


@pytest.fixture
def market(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_productivity_market")


def receipt(market, name, requested, received, body):
    source = json.dumps(body).encode()
    return {
        "url": market.URL,
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": 200,
        "error": None,
        "body": base64.b64encode(source).decode(),
        "body_sha256": sha256(source).hexdigest(),
        "sample": name,
        "planned_session_date_et": market.SESSION.isoformat(),
        "adjustment": "raw",
    }


def test_opening_snapshots_keep_two_versions_and_gate_bls_on_the_publication_clock(
    market, monkeypatch, tmp_path
):
    publication = importlib.import_module("opening_receipt_publication")
    windows = market.calendar_windows()
    folder = tmp_path.resolve()
    first_name, second_name = "m01_first", "m01_second"
    first = windows["opening"][1][first_name]
    second = windows["opening"][1][second_name]
    prior = first.bar_start - market.MINUTE
    assert first.start.isoformat() == "2026-12-08T14:31:02+00:00"
    assert second.start.isoformat() == "2026-12-08T14:31:32+00:00"
    assert len(windows["opening"][1]) == 62
    assert sum(len(slots) for _, slots in windows.values()) == 66

    for name, slot in ((first_name, first), (second_name, second)):
        row = {
            "IWM": {
                "minuteBar": {
                    **BAR,
                    "t": slot.bar_start.isoformat(),
                    "v": 7 if slot == second else 5,
                },
                "latestQuote": {**QUOTE, "t": slot.start.isoformat()},
            },
            "SPY": {
                "minuteBar": {
                    **BAR,
                    "t": (slot.bar_start if slot == second else prior).isoformat(),
                },
            },
        }
        received = slot.start + TICK
        monkeypatch.setattr(publication, "now_utc", lambda received=received: received + TICK)
        report = receipt(market, name, slot.start, received, row)
        (folder / name).mkdir()
        publication.publish_timed_report(folder / name / "snapshot.json", report)

    def load_bls(*_):
        return {
            "attempts": {
                "plus-1m": {
                    "status": "verified",
                    "available_at_utc": second.start.isoformat(),
                    "revision_percentage_points": {},
                },
                "plus-6m": {
                    "status": "verified",
                    "available_at_utc": first.start.isoformat(),
                    "comparison_error": "mismatched preliminary values",
                },
            }
        }

    monkeypatch.setattr(market.publisher, "replay", load_bls)
    monkeypatch.setattr(
        market.nfib,
        "replay",
        lambda *_: {
            "earlier_jobs": {"available_at_utc": first.start.isoformat()},
            "attempts": {
                "plus-1m": {"status": "verified", "available_at_utc": second.start.isoformat()}
            },
        },
    )
    assert market.read_slot(folder, first_name, first, first.start + TICK) == {"status": "pending"}
    report = market.readout(folder, folder, second.start + 2 * TICK, windows)
    samples = report["snapshots"]
    assert samples[first_name]["bls_pairs_visible_at_publication"] == []
    assert samples[second_name]["bls_pairs_visible_at_publication"] == ["plus-1m"]
    assert samples[first_name]["nfib_jobs_visible_at_publication"]
    assert samples[first_name]["nfib_full_polls_visible_at_publication"] == []
    assert samples[second_name]["nfib_full_polls_visible_at_publication"] == ["plus-1m"]
    assert samples[first_name]["symbols"]["IWM"]["quote"]["status"] == "present"
    assert samples[first_name]["symbols"]["SPY"]["minute_bar"]["status"] == "different_minute"
    summary = report["opening_minute_bars"]
    assert summary["IWM"] == {
        "expected": 30,
        "first_observed": 1,
        "second_observed": 1,
        "observed_in_either": 1,
        "changed_between_samples": 1,
    }
    assert summary["SPY"]["observed_in_either"] == 1


def test_snapshot_rejects_incomplete_bar_and_retains_late_receipt(market):
    windows = market.calendar_windows()
    name = "m01_first"
    sample = windows["opening"][1][name]
    current = sample.bar_start + market.MINUTE
    row = {
        "IWM": {
            "minuteBar": {**BAR, "t": current.isoformat()},
            "latestQuote": {**QUOTE, "t": (sample.deadline + TICK).isoformat()},
        }
    }
    raw = json.dumps(receipt(market, name, sample.start, sample.deadline, row)).encode()
    result = market.inspect(raw, sample.deadline + TICK, name, sample)
    assert result["symbols"]["IWM"]["minute_bar"]["status"] == "incomplete_at_receipt"
    assert result["symbols"]["IWM"]["quote"]["status"] == "future"
    assert not result["published_by_deadline"]
    assert result["symbols"]["SPY"]["status"] == "missing"
    with pytest.raises(ValueError, match="precedes the receipt"):
        market.inspect(raw, sample.start - TICK, name, sample)

    late = sample.deadline + TICK
    raw_late = json.dumps(receipt(market, name, sample.start, late, row)).encode()
    assert market.inspect(raw_late, late + TICK, name, sample)["status"] == "outside_receipt_window"


def test_sampler_claims_each_due_rest_request_once(market, monkeypatch, tmp_path):
    folder = tmp_path.resolve()
    windows = market.calendar_windows()
    launch, samples = windows["release"]
    clock = launch
    calls = []
    monkeypatch.setattr(market.Credentials, "from_environment", object)
    monkeypatch.setattr(market, "now_utc", lambda: clock)
    monkeypatch.setattr(market, "capture", lambda _path, _credentials, name: calls.append(name))

    def wait(seconds):
        nonlocal clock
        clock += timedelta(seconds=seconds)

    monkeypatch.setattr(market, "sleep", wait)
    assert not market.run_due(folder, launch - TICK, windows)
    assert market.run_due(folder, launch, windows)
    assert calls == list(samples)
    clock = launch
    assert market.run_due(folder, launch, windows)
    assert calls == list(samples)
