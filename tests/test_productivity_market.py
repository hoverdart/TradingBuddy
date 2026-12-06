import base64
import importlib
import json
from datetime import date, timedelta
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


def receipt(market, name, requested, received, body, *, session=None):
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
        "planned_session_date_et": (session or market.SESSION).isoformat(),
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
    monkeypatch.setattr(
        market, "capture", lambda _path, _credentials, name, **_: calls.append(name)
    )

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


def test_claims_snapshots_keep_publisher_visibility_and_the_1000_cutoff(
    market, monkeypatch, tmp_path
):
    claims_market = importlib.import_module("observe_ui_claims_market")
    publication = importlib.import_module("opening_receipt_publication")
    day = date(2026, 12, 24)
    windows = market.calendar_windows(day, claims_market.claims.scheduled_at(day))
    folder = tmp_path / "market"
    release = windows["release"][1]["first_poll"]
    first = windows["opening"][1]["m29_first"]
    last = windows["opening"][1]["m30_first"]
    assert first.start < last.bar_start + market.MINUTE < last.start
    assert claims_market.plan(day, windows)["calendar_context"] == "shortened_holiday_session"

    prior = {
        "status": "verified",
        "available_at_utc": (release.start - timedelta(days=7)).isoformat(),
        "receipt_sha256": {"dated-pdf": "previous"},
        "initial_claims": {"week_ending": "2026-12-12", "advance": 190000},
        "continuing_claims": {"week_ending": "2026-12-05", "advance": 1740000},
    }
    current = {
        "status": "verified",
        "release_date_et": str(day),
        "available_at_utc": (release.start + 3 * TICK).isoformat(),
        "receipt_sha256": {"dated-pdf": "current"},
        "initial_claims": {
            "week_ending": "2026-12-19",
            "previous_advance": 190000,
            "previous_revised": 191000,
        },
        "continuing_claims": {
            "week_ending": "2026-12-12",
            "previous_advance": 1740000,
            "previous_revised": 1741000,
        },
    }
    mismatch = {
        **current,
        "initial_claims": {**current["initial_claims"], "previous_advance": 189000},
    }
    monkeypatch.setattr(
        claims_market.claims,
        "scheduled_attempts",
        lambda _archive, session, _cutoff: (
            {"plus-1m": prior} if session < day else {"plus-1m": current, "plus-6m": mismatch}
        ),
    )

    for name, sample in (("first_poll", release), ("m29_first", first), ("m30_first", last)):
        payload = {
            symbol: {"latestQuote": {**QUOTE, "t": sample.start.isoformat()}}
            for symbol in market.SYMBOLS
        }
        if sample.bar_start is not None:
            for row in payload.values():
                row["minuteBar"] = {**BAR, "t": sample.bar_start.isoformat()}
        available = sample.start + 2 * TICK
        monkeypatch.setattr(publication, "now_utc", lambda available=available: available)
        record = receipt(market, name, sample.start, sample.start + TICK, payload, session=day)
        publication.publish_timed_report(folder / name / "snapshot.json", record)

    report = claims_market.readout(tmp_path, folder, day, last.deadline, windows)
    assert report["claims"]["pairs"]["plus-6m"]["status"] == "unmatched_revision"
    assert report["snapshots"]["first_poll"]["claims_pairs_visible_at_publication"] == []
    assert report["snapshots"]["m29_first"]["claims_pairs_visible_at_publication"] == ["plus-1m"]
    assert report["opening_minute_bars_at_cutoff"]["IWM"]["observed_in_either"] == 1
    assert report["opening_minute_bars"]["IWM"]["observed_in_either"] == 2
