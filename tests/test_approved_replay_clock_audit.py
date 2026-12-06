import json
import re
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from buddycore.contracts import Bar, MarketObservation
from buddycore.execution.sim import SubsequentMinuteSimulator
from tradingbuddy.config import read_config
from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.approved_replay import check_historical_bar_clock
from tradingbuddy.data.calendar import expected_minutes, schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.data.snapshots import fetch_snapshot
from tradingbuddy.strategies import replay_sizing, synthetic_runner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_approved_bar_lineage as lineage  # noqa: E402
import audit_approved_replay_clock as audit  # noqa: E402
import audit_approved_sip_adjustments as adjustments  # noqa: E402
import audit_approved_sip_recheck as recheck  # noqa: E402
import audit_phase1_handoff as handoff  # noqa: E402


def test_phase1_screen_handoff_rejects_a_changed_receipt_or_replay_spread(tmp_path):
    repo = Path(__file__).resolve().parents[1]
    config = read_config(repo / "configs/instrument_screen_v0.yaml")
    config_hash = sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    rows = [
        {
            "symbol": symbol,
            "latest_price": 100 if symbol == "XLF" else 400,
            "median_spread_bps": 1.5,
            "median_daily_dollar_volume": 100_000,
            "research_coverage_fraction": 1.0,
            "quality_pass": True,
            "quote_sample_complete": True,
        }
        for symbol in config["candidates"]
    ]

    def save(name, payload):
        raw = json.dumps(payload).encode()
        (tmp_path / name).write_bytes(raw)
        return sha256(raw).hexdigest()

    source_hash = save(
        "collection_report.json",
        {
            "scope": "collection_only",
            "status": "collected_proposals_require_review",
            "screen_config": config,
            "screen_config_hash": config_hash,
        },
    )
    quotes = {
        "screen": {"rows": rows},
        "source_report_sha256": source_hash,
        "screen_config_hash": config_hash,
    }
    proposal = {
        "screen": handoff.rebuild_screen(rows, ["XLF"], config),
        "listing_review": {"approved_symbols": ["XLF"]},
        "source_collection_sha256": source_hash,
        "quote_review_sha256": save("quote-observation-v1-review.json", quotes),
        "screen_config_hash": config_hash,
    }
    experiment = {"universe": ["XLF"]}
    approval = {"exploration_spread_bps": "1.5"}
    _, evidence = handoff.verify_screen(tmp_path, proposal, experiment, approval, config)
    assert evidence["selected_symbol"] == "XLF"

    with pytest.raises(ValueError, match="Winning spread differs"):
        handoff.verify_screen(
            tmp_path, proposal, experiment, {"exploration_spread_bps": "1.6"}, config
        )
    rows[0]["latest_price"] = 101
    save("quote-observation-v1-review.json", quotes)
    with pytest.raises(ValueError, match="source receipts disagree"):
        handoff.verify_screen(tmp_path, proposal, experiment, approval, config)


def test_normalized_fields_preserve_assumed_availability_and_new_york_session():
    start = pd.DatetimeIndex(["2024-11-29T14:30:00Z"])
    end = start + timedelta(minutes=1)
    frame = pd.DataFrame(
        {
            "event_time": start,
            "bar_start": start,
            "bar_end": end,
            "available_at": end,
            "availability_basis": "historical_bar_end_assumption",
            "received_time": None,
            "retrieval_time": end,
            "regular_session": True,
            "session_date": "2024-11-29",
        }
    )
    check_historical_bar_clock(frame)
    with pytest.raises(ValueError, match="historical bar-end availability assumption"):
        check_historical_bar_clock(frame.assign(received_time=end))
    with pytest.raises(ValueError, match="historical bar-end availability assumption"):
        check_historical_bar_clock(frame.assign(available_at=end + timedelta(microseconds=1)))
    with pytest.raises(ValueError, match="session date disagree"):
        check_historical_bar_clock(frame.assign(session_date="2024-11-30"))
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        check_historical_bar_clock(frame.assign(event_time=start.tz_convert("America/New_York")))


def fixture_session(day):
    session = schedule(day, day).iloc[0]
    opening, closing = session.open.to_pydatetime(), session.close.to_pydatetime()
    bars = []
    for offset in range((closing - opening) // audit.MINUTE):
        start = opening + offset * audit.MINUTE
        end = start + audit.MINUTE
        bars.append(
            MarketObservation(
                event_time=start,
                available_at=end,
                session_date=start.date(),
                instrument_id="XLF",
                symbol="XLF",
                feed="synthetic",
                exchange_timestamp=start,
                received_time=None,
                retrieval_time=closing,
                availability_basis="historical_bar_end_assumption",
                vendor_response_hash="fixture",
                adjustment="raw",
                bar=Bar(start=start, end=end, open=10, high=11, low=9, close=10, volume=1),
            )
        )
    return opening, closing, bars


def test_visibility_audit_covers_exact_cutoffs_without_accepting_late_data():
    opening, closing, bars = fixture_session("2024-11-29")
    assert audit.check_session(bars, opening, closing) == (211, 10)
    bars[-1] = bars[-1].model_copy(update={"available_at": closing + timedelta(microseconds=1)})
    with pytest.raises(ValueError, match="Wrong replay clock prefix at 2024-11-29T18:00:00"):
        audit.check_session(bars, opening, closing)


@pytest.mark.parametrize(("day", "minutes"), [("2024-11-29", 210), ("2024-12-02", 390)])
def test_input_boundary_audit_covers_every_window_and_detects_a_late_interior_minute(day, minutes):
    opening, _, bars = fixture_session(day)
    assert audit.check_input_boundaries(bars, opening, opening_range_minutes=30) == {
        "pre_close_clock_cutoffs_checked": minutes,
        "minute_input_cutoffs_checked": 2 * minutes,
        "five_minute_input_cutoffs_checked": 2 * (minutes // 5),
        "opening_range_input_cutoffs_checked": 2,
    }

    end = bars[11].bar.end
    receipt = pd.Timestamp(end) + audit.NANOSECOND
    bars[11] = bars[11].model_copy(
        update={
            "availability_basis": "observed_receipt",
            "received_time": receipt,
            "available_at": receipt,
        }
    )
    with pytest.raises(ValueError, match=re.escape(f"Wrong 1-minute input at {end.isoformat()}")):
        audit.check_input_boundaries(bars, opening, opening_range_minutes=30)


@pytest.mark.parametrize(
    ("adjustment", "roles"), [("raw", recheck.ROLES), ("dividend", adjustments.ROLES)]
)
def test_sip_recheck_rebuilds_paginated_bars_and_checks_the_retained_copy(
    tmp_path, adjustment, roles
):
    day = "2024-11-29"
    request = bar_parameters("XLF", "sip", day, day, adjustment)
    opening = pd.Timestamp(request["start"])
    root = tmp_path / "quarantine"
    root.mkdir()

    def pages(kind, received_request):
        assert kind == "bars" and received_request == request
        for offset, token in enumerate(("next", None)):
            event = (opening + offset * audit.MINUTE).isoformat()
            bar = {"t": event, "o": 10, "h": 11, "l": 9, "c": 10, "v": offset + 1}
            payload = {"bars": {"XLF": [bar]}, "next_page_token": token}
            parameters = request if offset == 0 else {**request, "page_token": "next"}
            received = datetime.now(UTC).isoformat()
            yield Page(json.dumps(payload).encode(), payload, parameters, received)

    snapshot = fetch_snapshot(SimpleNamespace(pages=pages), root, "bars", request, roles=roles)
    frame, proof = recheck.replay_snapshot(snapshot, request, roles=roles)
    assert frame.volume.tolist() == [1, 2]
    assert frame.adjustment.tolist() == [adjustment, adjustment]
    assert proof["page_count"] == 2
    with pytest.raises(ValueError, match="approved range request"):
        recheck.replay_snapshot(snapshot, {**request, "feed": "iex"}, roles=roles)

    page = snapshot / "normalized/000001.parquet"
    pd.read_parquet(page).assign(volume=99).to_parquet(page, index=False)
    manifest_path = snapshot / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    manifest["checksums"]["normalized/000001.parquet"] = sha256(page.read_bytes()).hexdigest()
    manifest["checksum"] = sha256(
        json.dumps(manifest["checksums"], sort_keys=True).encode()
    ).hexdigest()
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="normalized page disagrees"):
        recheck.replay_snapshot(snapshot, request, roles=roles)


def test_sip_adjustment_audit_compares_equal_minute_prices_and_preserves_ex_date_context():
    start, end = "2024-11-27", "2024-12-02"
    minutes = expected_minutes(start, end)
    bar_ends = minutes + audit.MINUTE
    days = minutes.tz_convert("America/New_York").strftime("%Y-%m-%d")
    raw = pd.DataFrame(
        {
            "event_time": minutes,
            "bar_start": minutes,
            "bar_end": bar_ends,
            "available_at": bar_ends,
            "session_date": days,
            "regular_session": True,
            "availability_basis": "historical_bar_end_assumption",
            "received_time": None,
            "retrieval_time": bar_ends[-1],
            "symbol": "XLF",
            "feed": "sip",
            "adjustment": "raw",
            "open": 10.0,
            "high": 11.0,
            "low": 9.0,
            "close": 10.0,
            "volume": 5,
        }
    )
    adjusted = raw.assign(adjustment="dividend")
    adjusted.loc[days < end, adjustments.PRICE_FIELDS] *= 0.98
    adjusted.loc[days == end, adjustments.PRICE_FIELDS] *= 0.99
    summary = adjustments.compare_adjustment(raw, adjusted, start, end, {end})
    assert summary["regular_minutes_with_any_price_difference"] == len(minutes)
    assert summary["different_minutes_by_field"]["volume"] == 0
    assert summary["adjustment_consistency"]["unmatched_timestamps"] == 0
    factors = summary["session_close_factors"]
    assert factors["first_session_median_close_factor"] == pytest.approx(0.98)
    assert factors["last_session_median_close_factor"] == pytest.approx(0.99)
    before, after = factors["periods_bounded_by_reconciled_ex_dates"]
    assert before["distribution_ex_date_at_start"] is None
    assert before["max_session_median_close_factor"] == pytest.approx(0.98)
    assert after["distribution_ex_date_at_start"] == end
    assert after["min_session_median_close_factor"] == pytest.approx(0.99)


def test_sip_recheck_keeps_missing_minutes_and_field_changes_separate():
    day = "2024-11-29"
    opening, _, _ = fixture_session(day)
    starts = pd.date_range(opening, periods=210, freq="min")
    frozen = pd.DataFrame(
        {
            "event_time": starts,
            "bar_start": starts,
            "bar_end": starts + audit.MINUTE,
            "available_at": starts + audit.MINUTE,
            "session_date": day,
            "regular_session": True,
            "availability_basis": "historical_bar_end_assumption",
            "received_time": None,
            "retrieval_time": starts[-1] + audit.MINUTE,
            "open": 10,
            "high": 11,
            "low": 9,
            "close": 10,
            "volume": 1,
        }
    )
    returned = frozen.drop(index=0).copy()
    returned.loc[1, ["close", "volume"]] = [11, 2]
    returned.loc[2, "volume"] = 0
    result = recheck.compare_bars(frozen, returned, day, day)
    assert result["missing_regular_minutes_in_recheck"] == 1
    assert result["identical_ohlcv_minutes"] == 207
    assert result["changed_ohlcv_minutes"] == 2
    assert result["changed_ohlcv_sessions"] == 1
    assert result["changed_minutes_by_field"] == {
        "open": 0,
        "high": 0,
        "low": 0,
        "close": 1,
        "volume": 2,
    }
    assert result["recheck_zero_volume_minutes"] == 1
    with pytest.raises(ValueError, match="unambiguous new bars"):
        recheck.compare_bars(frozen, pd.concat([returned, returned.tail(1)]), day, day)


def test_original_page_lineage_leaves_the_last_approved_response_unopened(tmp_path):
    day = "2024-11-29"
    request = bar_parameters("XLF", "sip", day, day)
    start = pd.Timestamp(request["start"])
    boundary_event = start + audit.MINUTE
    root = tmp_path / "quarantine"
    root.mkdir()

    def pages(kind, received_request):
        assert kind == "bars" and received_request == request
        for event, token in ((start, "next"), (boundary_event, None)):
            bar = {"t": event.isoformat(), "o": 10, "h": 11, "l": 9, "c": 10, "v": 1}
            payload = {"bars": {"XLF": [bar]}, "next_page_token": token}
            ask = request if token else {**request, "page_token": "next"}
            yield Page(json.dumps(payload).encode(), payload, ask, datetime.now(UTC).isoformat())

    path = fetch_snapshot(SimpleNamespace(pages=pages), root, "bars", request)
    snapshot = pd.concat(
        [pd.read_parquet(page) for page in sorted((path / "normalized").glob("*.parquet"))],
        ignore_index=True,
    )
    checksum = json.loads((path / "manifest.json").read_bytes())["checksum"]
    manifest, _ = lineage.read_manifest(path, "XLF", checksum)
    with pytest.raises(ValueError, match="approved source"):
        lineage.read_manifest(path, "XLF", "other")
    groups = lineage.approved_pages(snapshot, manifest)
    (path / "raw/000001.json").unlink()
    end = start + 2 * audit.MINUTE
    report = lineage.verify_original_pages(path, manifest, snapshot, groups, start, end)
    assert report["original_pages_rebuilt"] == 1
    assert report["approved_bars_linked_to_page_receipts"] == 2
    assert report["approved_bars_rebuilt_from_original_pages"] == 1
    assert report["boundary_page_approved_bars"] == 1

    boundary = groups[max(groups)]
    rechecked = snapshot.copy()
    rechecked["vendor_response_hash"] = "independent-response"
    rechecked["retrieval_time"] = (
        pd.to_datetime(rechecked.retrieval_time, utc=True) + pd.Timedelta(seconds=1)
    ).map(pd.Timestamp.isoformat)
    crosswalk = lineage.verify_boundary_rows(boundary, rechecked)
    assert crosswalk["verified_approved_minutes"] == 1
    (link,) = crosswalk["response_links"]
    assert link["original_response_sha256"] == boundary.vendor_response_hash.iloc[0]
    assert link["recheck_response_sha256"] == "independent-response"
    assert link["first_approved_minute_utc"] == boundary_event.isoformat()
    assert link["last_approved_minute_utc"] == boundary_event.isoformat()
    with pytest.raises(ValueError, match="missing or ambiguous"):
        lineage.verify_boundary_rows(boundary, rechecked.iloc[:1])
    with pytest.raises(ValueError, match="must follow"):
        lineage.verify_boundary_rows(boundary, snapshot)
    wrong_tick = rechecked.copy()
    wrong_tick.loc[1, "close"] += 1
    with pytest.raises(ValueError, match="differ from the independent SIP retrieval"):
        lineage.verify_boundary_rows(boundary, wrong_tick)

    invalid_clock = snapshot.copy()
    invalid_clock.loc[1, "retrieval_time"] = start.isoformat()
    with pytest.raises(ValueError, match="original page receipt clock"):
        lineage.approved_pages(invalid_clock, manifest)
    with pytest.raises(ValueError, match="do not bound"):
        lineage.verify_original_pages(path, manifest, snapshot, groups, start, boundary_event)
    modified = snapshot.copy()
    modified.loc[0, "volume"] = 2
    changed_groups = lineage.approved_pages(modified, manifest)
    with pytest.raises(ValueError, match="differ from original SIP page 0"):
        lineage.verify_original_pages(path, manifest, modified, changed_groups, start, end)


def test_market_context_must_match_availability_grid():
    starts = pd.DatetimeIndex(["2024-11-29T14:30:00Z", "2024-11-29T14:31:00Z"])
    frame = pd.DataFrame(
        {
            "session_date": "2024-11-29",
            "event_time": starts,
            "bar_end": starts + audit.MINUTE,
            "available_at": starts + audit.MINUTE,
        }
    )
    assert audit.check_context_grid(frame, frame.set_axis([10, 11])) == 2
    with pytest.raises(ValueError, match="different minute or availability grids"):
        audit.check_context_grid(
            frame, frame.assign(available_at=frame.available_at + audit.BEFORE)
        )
    with pytest.raises(ValueError, match="different minute or availability grids"):
        audit.check_context_grid(frame, frame.iloc[:1])


def test_context_manifest_is_checked_against_preparation_before_loading(tmp_path, monkeypatch):
    root = tmp_path / "approved"
    snapshot = root / "exploration" / "SPY-sip-raw"
    snapshot.mkdir(parents=True)
    prepared = {"source_snapshot": "bars-SPY-fixture", "rows": 390, "checksum": "fixture-page"}
    preparation_path = root / "dataset-preparation-v1.json"
    preparation_path.write_text(json.dumps({"symbols": {"SPY": {"exploration": prepared}}}))
    bounds = {"start": "2024-12-02", "end": "2024-12-02"}
    manifest = {
        "split": "exploration",
        "date_bounds": bounds,
        "record_count": 390,
        "checksums": {"normalized/000000.parquet": prepared["checksum"]},
        "source_snapshot": "quarantine/bars-SPY-fixture",
    }
    manifest_path = snapshot / "manifest.json"
    frame = pd.DataFrame()
    calls = []

    def verify_load(path, *, symbol, feed, manifest_sha256):
        calls.append((path, symbol, feed, manifest_sha256))
        return frame, manifest

    monkeypatch.setattr(audit, "load_approved_bars", verify_load)
    manifest_path.write_text(json.dumps(manifest))
    loaded, metadata, evidence = audit.context_snapshot(tmp_path, "exploration", bounds)
    assert loaded is frame and metadata == manifest
    assert evidence["snapshot_manifest_sha256"] == sha256(manifest_path.read_bytes()).hexdigest()
    assert evidence["normalized_page_sha256"] == prepared["checksum"]

    manifest_path.write_text(json.dumps({**manifest, "source_snapshot": "wrong"}))
    with pytest.raises(ValueError, match="prepared split"):
        audit.context_snapshot(tmp_path, "exploration", bounds)
    with pytest.raises(ValueError, match="exploration or validation"):
        audit.context_snapshot(tmp_path, "holdout", bounds)
    assert calls == [(snapshot, "SPY", "sip", evidence["snapshot_manifest_sha256"])]


def test_decision_loop_only_passes_observations_available_at_the_cutoff(monkeypatch):
    opening, _, bars = fixture_session("2024-12-02")
    first_decision = opening + 30 * audit.MINUTE
    received = first_decision + audit.BEFORE
    bars[28] = MarketObservation.model_validate(
        {
            **bars[28].model_dump(),
            "available_at": received,
            "received_time": received,
            "availability_basis": "observed_receipt",
        }
    )
    delayed = bars[28].bar
    seen = {}

    def observe_inputs(hypothesis, minutes, *, opening, cutoff, trace=None):
        seen[cutoff] = dict(minutes)

    monkeypatch.setattr(replay_sizing, "strategy_stop", observe_inputs)
    (result,) = synthetic_runner.run_synthetic_mandate(
        [(opening.date(), bars)],
        hypothesis="H1",
        simulator=SubsequentMinuteSimulator(spread_bps=Decimal(0), slippage_bps=Decimal(0)),
    )
    assert delayed.start not in seen[first_decision]
    assert seen[first_decision + audit.MINUTE][delayed.start] is delayed
    assert all(bar.end <= cutoff for cutoff, minutes in seen.items() for bar in minutes.values())
    assert not result.postings
