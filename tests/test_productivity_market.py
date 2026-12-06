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

    def capture(path, _credentials, name, *, session, started):
        assert session == market.SESSION
        assert json.loads((path.parent / "started.json").read_bytes()) == {
            "started_at_utc": started.isoformat()
        }
        calls.append(name)

    monkeypatch.setattr(market, "capture", capture)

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


def test_snapshot_restart_preserves_an_unpublished_attempt_and_continues_other_samples(
    market, monkeypatch, tmp_path
):
    publication = importlib.import_module("opening_receipt_publication")
    windows = market.calendar_windows()
    _, samples = windows["release"]
    name, sample = next(iter(samples.items()))
    clock = sample.start + TICK
    started = clock
    path = tmp_path / name / "snapshot.json"
    attempts = []
    monkeypatch.setattr(
        market.Credentials, "from_environment", lambda: market.Credentials("fixture", "fixture")
    )
    monkeypatch.setattr(market, "now_utc", lambda: clock)
    monkeypatch.setattr(
        market, "request", lambda *_args, **_: receipt(market, name, clock, clock + TICK, {})
    )
    monkeypatch.setattr(publication, "now_utc", lambda: clock + 2 * TICK)

    def wait(seconds):
        nonlocal clock
        clock += timedelta(seconds=seconds)

    def publish_snapshot(target, record):
        attempts.append(record["sample"])
        if target == path:
            market.publish(target, record)
            raise InterruptedError("before the publication marker")
        publication.publish_timed_report(target, record)

    monkeypatch.setattr(market, "sleep", wait)
    monkeypatch.setattr(market, "publish_timed_report", publish_snapshot)
    with pytest.raises(InterruptedError, match="publication marker"):
        market.run_due(tmp_path, clock, windows)
    assert path.is_file()
    assert market.read_slot(tmp_path, name, sample, started - TICK) == {"status": "pending"}
    unpublished = {"status": "capture_unpublished", "started_at_utc": started.isoformat()}
    assert market.read_slot(tmp_path, name, sample, started) == unpublished
    assert market.run_due(tmp_path, clock, windows)
    assert attempts == list(samples)
    assert market.read_slot(tmp_path, name, sample, clock) == unpublished
    final_name = next(reversed(samples))
    final = market.read_slot(tmp_path, final_name, samples[final_name], clock + 2 * TICK)
    assert final["status"] == "observed"
    assert final["published_by_deadline"] is True

    monkeypatch.setattr(publication, "now_utc", lambda: clock)
    publication.publish_timed_report(path, json.loads(path.read_bytes()))
    assert market.read_slot(tmp_path, name, sample, clock - TICK) == unpublished
    observed = market.read_slot(tmp_path, name, sample, clock)
    assert observed["status"] == "observed"
    assert observed["started_at_utc"] == started.isoformat()
    assert observed["published_by_deadline"] is False
    (path.parent / "started.json").unlink()
    invalid = market.read_slot(tmp_path, name, sample, clock)
    assert invalid["status"] == "invalid_archive"
    assert "attempt ledger" in invalid["reason"]
    assert market.read_slot(tmp_path, final_name, samples[final_name], clock + 2 * TICK) == final


def test_claims_snapshots_keep_publisher_visibility_and_the_1000_cutoff(
    market, monkeypatch, tmp_path
):
    claims_market = importlib.import_module("observe_ui_claims_market")
    publication = importlib.import_module("opening_receipt_publication")
    day = date(2026, 12, 24)
    windows = market.calendar_windows(day, claims_market.claims.scheduled_at(day))
    folder = tmp_path / "market"
    release = windows["release"][1]["first_poll"]
    opening = windows["opening"][1]
    first = opening["m29_first"]
    last = opening["m30_first"]
    cutoff = last.bar_start + market.MINUTE
    assert first.start < cutoff < last.start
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
            "advance": 192000,
            "previous_advance": 190000,
            "previous_revised": 191000,
            "published_weekly_change": 1000,
        },
        "continuing_claims": {
            "week_ending": "2026-12-12",
            "advance": 1742000,
            "previous_advance": 1740000,
            "previous_revised": 1741000,
            "published_weekly_change": 1000,
        },
    }
    mismatch = {
        **current,
        "available_at_utc": (cutoff + 2 * TICK).isoformat(),
        "initial_claims": {**current["initial_claims"], "previous_advance": 189000},
    }
    late_pair = {**current, "available_at_utc": (cutoff + TICK).isoformat()}
    monkeypatch.setattr(
        claims_market.claims,
        "scheduled_attempts",
        lambda _archive, session, _cutoff: (
            {"plus-1m": prior} if session < day else {"plus-1m": current, "plus-6m": mismatch}
        ),
    )

    samples = {
        "first_poll": (release, market.SYMBOLS, 5, release.start + 2 * TICK),
        "m01_first": (
            opening["m01_first"],
            market.SYMBOLS,
            5,
            opening["m01_first"].start + 2 * TICK,
        ),
        "m02_first": (opening["m02_first"], ("IWM",), 5, opening["m02_first"].start + 2 * TICK),
        "m03_second": (opening["m03_second"], ("SPY",), 5, opening["m03_second"].start + 2 * TICK),
        "m29_first": (first, market.SYMBOLS, 5, first.start + 2 * TICK),
        "m29_second": (opening["m29_second"], ("IWM",), 7, cutoff + TICK),
        "m30_first": (last, market.SYMBOLS, 5, last.start + 2 * TICK),
    }
    for name, (sample, symbols, volume, available) in samples.items():
        payload = {
            symbol: {"latestQuote": {**QUOTE, "t": sample.start.isoformat()}} for symbol in symbols
        }
        if sample.bar_start is not None:
            for row in payload.values():
                row["minuteBar"] = {**BAR, "t": sample.bar_start.isoformat(), "v": volume}
        monkeypatch.setattr(publication, "now_utc", lambda available=available: available)
        record = receipt(market, name, sample.start, sample.start + TICK, payload, session=day)
        publication.publish_timed_report(folder / name / "snapshot.json", record)

    before = claims_market.readout(tmp_path, folder, day, cutoff - TICK, windows)
    assert before["opening_inputs_at_cutoff"] is None
    report = claims_market.readout(tmp_path, folder, day, last.deadline, windows)
    assert report["claims"]["pairs"]["plus-6m"]["status"] == "unmatched_revision"
    assert report["claims"]["status"] == "conflicting_editions"
    assert report["snapshots"]["first_poll"]["claims_pairs_visible_at_publication"] == []
    assert report["snapshots"]["m29_first"]["claims_pairs_visible_at_publication"] == ["plus-1m"]
    assert report["snapshots"]["m30_first"]["claims_pairs_visible_at_publication"] == []
    assert report["opening_minute_bars_at_cutoff"]["IWM"]["observed_in_either"] == 3
    assert report["opening_minute_bars"]["IWM"]["observed_in_either"] == 4

    assert report["opening_inputs_at_cutoff"]["verified_claims_pairs"] == ["plus-1m"]
    assert report["opening_inputs_at_cutoff"]["claims_conflicts"] == []
    evidence = report["opening_inputs_at_cutoff"]["claims_evidence"]["plus-1m"]
    assert evidence["initial_claims"]["previous_revised"] == 191000
    assert evidence["initial_claims"]["citations"]["previous_revised"] == (
        "2026-12-24/plus-1m#initial_claims/previous_revised"
    )
    assert evidence["initial_claims"]["citations"]["previous_advance"] == (
        "2026-12-17/plus-1m#initial_claims/advance"
    )
    before_late = report["opening_inputs_at_cutoff"]["paired_minute_bars"]
    assert before_late["expected_minutes"] == 30
    assert (
        before_late["paired_minutes"] == before_late["paired_minutes_without_observed_changes"] == 2
    )
    assert before_late["consecutive_paired_minutes_from_open_without_observed_changes"] == 1
    assert before_late["missing_minute_numbers_by_symbol"]["IWM"][:2] == [3, 4]
    assert before_late["missing_minute_numbers_by_symbol"]["SPY"][:2] == [2, 4]
    assert before_late["changed_minute_numbers_by_symbol"] == {"IWM": [], "SPY": []}
    final = report["paired_opening_minute_bars"]
    assert final["paired_minutes"] == 3
    assert final["paired_minutes_without_observed_changes"] == 2
    assert final["changed_minute_numbers_by_symbol"] == {"IWM": [29], "SPY": []}

    monkeypatch.setattr(
        claims_market.claims,
        "scheduled_attempts",
        lambda _archive, session, _cutoff: (
            {"plus-1m": prior} if session < day else {"plus-1m": current, "plus-6m": late_pair}
        ),
    )
    late_report = claims_market.readout(tmp_path, folder, day, last.deadline, windows)
    assert late_report["claims"]["pairs"]["plus-6m"]["status"] == "verified_pair"
    assert late_report["snapshots"]["m30_first"]["claims_pairs_visible_at_publication"] == [
        "plus-1m",
        "plus-6m",
    ]
    assert late_report["opening_inputs_at_cutoff"] == report["opening_inputs_at_cutoff"]

    def damaged_late_attempt(_archive, session, as_of):
        if session < day:
            return {"plus-1m": prior}
        if as_of > cutoff:
            raise ValueError("The later publisher receipt changed")
        return {"plus-1m": current}

    monkeypatch.setattr(claims_market.claims, "scheduled_attempts", damaged_late_attempt)
    damaged = claims_market.readout(tmp_path, folder, day, last.deadline, windows)
    assert damaged["claims"]["status"] == "invalid_archive"
    assert damaged["opening_inputs_at_cutoff"] == report["opening_inputs_at_cutoff"]
    assert damaged["snapshots"]["m29_first"]["claims_pairs_visible_at_publication"] == ["plus-1m"]
    assert damaged["snapshots"]["m30_first"]["claims_pairs_visible_at_publication"] == []
