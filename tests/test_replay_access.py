import json
import runpy
import sys
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
import pytest

from buddycore.contracts import Bar, Fill, MarketObservation, OrderIntent
from tradingbuddy.data.access import RestrictedDataError
from tradingbuddy.data.approved_replay import load_approved_bars, load_replay_session
from tradingbuddy.data.calendar import expected_minutes


def session_frame(day="2026-09-25"):
    starts = expected_minutes(day, day)
    return pd.DataFrame(
        {
            "event_time": starts,
            "bar_start": starts,
            "bar_end": starts + pd.Timedelta(minutes=1),
            "available_at": starts + pd.Timedelta(minutes=1),
            "session_date": day,
            "symbol": "TEST",
            "feed": "iex",
            "adjustment": "raw",
            "regular_session": True,
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 100,
            "retrieval_time": starts[-1] + pd.Timedelta(days=1),
            "received_time": None,
            "availability_basis": "historical_bar_end_assumption",
            "vendor_response_hash": "fixture",
        }
    )


def write_approved_snapshot(snapshot, frame):
    page = snapshot / "normalized" / "bars.parquet"
    page.parent.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(page, index=False)
    checksums = {"normalized/bars.parquet": sha256(page.read_bytes()).hexdigest()}
    manifest = snapshot / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "status": "complete",
                "symbol": "TEST",
                "feed": "iex",
                "adjustment": "raw",
                "checksums": checksums,
                "checksum": sha256(json.dumps(checksums, sort_keys=True).encode()).hexdigest(),
            }
        )
    )
    return page, manifest


def test_approved_replay_only_exposes_completed_bars(tmp_path):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    frame = session_frame()
    write_approved_snapshot(snapshot, frame)
    clock = load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")
    first = frame.event_time.iloc[0].to_pydatetime()
    assert clock.visible_bars(first) == ()
    assert len(clock.visible_bars(first + timedelta(minutes=1))) == 1

    write_approved_snapshot(snapshot, frame.iloc[1:])
    with pytest.raises(ValueError, match="missing or invalid"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


def test_approved_replay_rejects_nullable_volume_before_constructing_observations(tmp_path):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    frame = session_frame().astype({"volume": "Int64"})
    frame.loc[0, "volume"] = pd.NA
    write_approved_snapshot(snapshot, frame)
    with pytest.raises(ValueError, match="Session has missing or invalid decision data"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


@pytest.mark.parametrize(
    ("retrieval", "diagnostic"),
    [
        (None, "must contain explicit UTC timestamps"),
        ("2026-09-25T20:00:00", "must contain explicit UTC timestamps"),
        ("2026-09-25T20:00:00-04:00", "must contain explicit UTC timestamps"),
        ("2026-09-25T13:30:59.999999999Z", "outside bar completion and verification"),
        ("2200-01-01T00:00:00+00:00", "outside bar completion and verification"),
    ],
)
def test_approved_replay_rejects_invalid_retrieval_evidence(tmp_path, retrieval, diagnostic):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    frame = session_frame()
    frame["retrieval_time"] = frame.retrieval_time.map(lambda stamp: stamp.isoformat())
    frame.loc[0, "retrieval_time"] = retrieval
    write_approved_snapshot(snapshot, frame)
    with pytest.raises(ValueError, match=diagnostic):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


def test_replay_rejects_holdout_before_read(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "holdout" / "bars-TEST"
    snapshot.mkdir(parents=True)

    def unexpected(*args, **kwargs):
        pytest.fail("holdout was read")

    monkeypatch.setattr(Path, "read_bytes", unexpected)
    with pytest.raises(ValueError, match="Restricted"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


def test_replay_rejects_manifest_symlink_into_holdout(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    snapshot.mkdir(parents=True)
    (snapshot / "manifest.json").symlink_to(tmp_path / "holdout" / "manifest.json")

    def unexpected(*args, **kwargs):
        pytest.fail("holdout manifest was opened")

    monkeypatch.setattr(type(snapshot), "read_bytes", unexpected)
    with pytest.raises(RestrictedDataError, match="Restricted dataset path"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


@pytest.mark.parametrize("change", ["late_assumption", "explicit_receipt", "mismatched_bar_start"])
def test_replay_rejects_inconsistent_historical_clock_before_exposing_bars(tmp_path, change):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    frame = session_frame()
    if change == "late_assumption":
        frame.loc[0, "available_at"] += pd.Timedelta(microseconds=1)
    elif change == "explicit_receipt":
        frame.loc[0, "received_time"] = frame.loc[0, "available_at"]
    else:
        fields = ["bar_start", "bar_end", "available_at"]
        frame.loc[[0, 1], fields] = frame.loc[[1, 0], fields].set_axis([0, 1])

    write_approved_snapshot(snapshot, frame)
    with pytest.raises(ValueError, match="historical bar-end|aligned one-minute"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


def test_approved_frame_loader_rejects_an_off_grid_bar_with_consistent_internal_clocks(tmp_path):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    frame = session_frame()
    columns = ["event_time", "bar_start", "bar_end", "available_at"]
    frame.loc[0, columns] += pd.Timedelta(nanoseconds=1)
    _, manifest = write_approved_snapshot(snapshot, frame)
    with pytest.raises(ValueError, match="aligned one-minute"):
        load_approved_bars(
            snapshot,
            symbol="TEST",
            feed="iex",
            manifest_sha256=sha256(manifest.read_bytes()).hexdigest(),
        )


def test_replay_rejects_page_replaced_after_the_manifest_was_created(tmp_path):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    original = session_frame()
    page, manifest = write_approved_snapshot(snapshot, original)
    digest = sha256(manifest.read_bytes()).hexdigest()

    original.assign(volume=200).to_parquet(page, index=False)
    with pytest.raises(ValueError, match="Normalized replay page checksum"):
        load_approved_bars(snapshot, symbol="TEST", feed="iex", manifest_sha256=digest)


def test_replay_reads_manifest_and_page_only_once(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    frame = session_frame()
    page, manifest = write_approved_snapshot(snapshot, frame)
    digest = sha256(manifest.read_bytes()).hexdigest()
    original = Path.open
    opened = []

    def record_read(path, *args, **kwargs):
        opened.append(path)
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", record_read)
    loaded, _ = load_approved_bars(snapshot, symbol="TEST", feed="iex", manifest_sha256=digest)
    pd.testing.assert_frame_equal(loaded, frame)
    assert opened == [manifest, page]


def test_replay_rejects_a_different_manifest_before_verifying_pages(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "validation" / "bars-TEST"
    _, manifest = write_approved_snapshot(snapshot, session_frame())
    digest = sha256(manifest.read_bytes()).hexdigest()
    manifest.write_bytes(manifest.read_bytes() + b"\n")

    original = Path.open

    def open_manifest_only(path, *args, **kwargs):
        if path != manifest:
            pytest.fail("snapshot pages were opened before the manifest was bound")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_manifest_only)
    with pytest.raises(ValueError, match="manifest does not match the frozen approval"):
        load_approved_bars(snapshot, symbol="TEST", feed="iex", manifest_sha256=digest)


def test_replay_rejects_two_directory_entries_for_one_normalized_page(tmp_path):
    snapshot = tmp_path / "approved" / "validation" / "bars-TEST"
    page, manifest = write_approved_snapshot(snapshot, session_frame())
    page.with_name("alias.parquet").symlink_to(page)
    with pytest.raises(ValueError, match="Unregistered or missing normalized page"):
        load_approved_bars(
            snapshot,
            symbol="TEST",
            feed="iex",
            manifest_sha256=sha256(manifest.read_bytes()).hexdigest(),
        )


def test_replay_checks_all_companion_paths_before_opening_pages(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "validation" / "bars-TEST"
    _, manifest = write_approved_snapshot(snapshot, session_frame())
    (snapshot / "linked-response.json").symlink_to(tmp_path / "holdout" / "response.json")
    raw = json.loads(manifest.read_bytes())
    raw["checksums"]["linked-response.json"] = "unused"
    raw["checksum"] = sha256(json.dumps(raw["checksums"], sort_keys=True).encode()).hexdigest()
    manifest.write_text(json.dumps(raw))
    original = Path.open

    def open_manifest_only(path, *args, **kwargs):
        if path != manifest:
            pytest.fail("a registered companion or normalized page was opened before path checks")
        return original(path, *args, **kwargs)

    monkeypatch.setattr(Path, "open", open_manifest_only)
    with pytest.raises(RestrictedDataError, match="Restricted dataset path"):
        load_approved_bars(snapshot, symbol="TEST", feed="iex")


def test_replay_still_verifies_registered_companion_bytes(tmp_path):
    snapshot = tmp_path / "approved" / "validation" / "bars-TEST"
    frame = session_frame()
    _, manifest = write_approved_snapshot(snapshot, frame)
    response = snapshot / "response.json"
    response.write_bytes(b'{"volume": 100}')
    raw = json.loads(manifest.read_bytes())
    raw["checksums"][response.name] = sha256(response.read_bytes()).hexdigest()
    raw["checksum"] = sha256(json.dumps(raw["checksums"], sort_keys=True).encode()).hexdigest()
    manifest.write_text(json.dumps(raw))

    loaded, _ = load_approved_bars(snapshot, symbol="TEST", feed="iex")
    pd.testing.assert_frame_equal(loaded, frame)

    response.write_bytes(b'{"volume": 200}')
    with pytest.raises(ValueError, match="Snapshot companion checksum"):
        load_approved_bars(snapshot, symbol="TEST", feed="iex")


def test_evaluator_rejects_unfrozen_config_before_loading_data(tmp_path, monkeypatch):
    from tradingbuddy.evaluation import evaluate_approved

    def unexpected(*args, **kwargs):
        pytest.fail("evaluator read data before checking the protocol")

    monkeypatch.setattr("tradingbuddy.evaluation.load_approved_bars", unexpected)
    (tmp_path / "experiment_v0.yaml").write_text("frozen: false\n")
    (tmp_path / "risk_v0.yaml").write_text("frozen: false\n")
    with pytest.raises(RuntimeError, match="frozen offline protocol"):
        evaluate_approved("exploration", config_dir=tmp_path, data_dir=tmp_path)
    with pytest.raises(ValueError, match="only exploration and validation"):
        evaluate_approved("holdout", data_dir=tmp_path)


def test_replay_approval_checks_the_configuration_bytes_that_were_parsed(tmp_path, monkeypatch):
    from tradingbuddy.evaluation import load_approved_replay_inputs

    experiment = tmp_path / "experiment_v0.yaml"
    risk = tmp_path / "risk_v0.yaml"
    approved = (
        b"phase: offline_evaluation\nuniverse: [XLF]\nresearch_feed: sip\n"
        b"mode: replay\nlive_enabled: false\nfrozen: true\n"
    )
    experiment.write_bytes(approved + b"unapproved_fixture_field: true\n")
    risk.write_text("mode: replay\nlive_enabled: false\nfrozen: true\n")
    approval_path = tmp_path / "replay_approval_v1.yaml"
    approval_path.write_text(
        json.dumps(
            {
                "implementation": "minute-mandate-v1",
                "approved_splits": ["exploration"],
                "experiment_sha256": sha256(approved).hexdigest(),
                "risk_sha256": sha256(risk.read_bytes()).hexdigest(),
            }
        )
    )

    read_bytes = Path.read_bytes

    def read_with_replacement(path):
        if path == approval_path:
            replacement = experiment.with_suffix(".replacement")
            replacement.write_bytes(approved)
            replacement.replace(experiment)
        return read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", read_with_replacement)
    with pytest.raises(RuntimeError, match="historical approval does not match"):
        load_approved_replay_inputs("exploration", config_dir=tmp_path, data_dir=tmp_path)


@pytest.mark.parametrize("name", ["experiment_v0.yaml", "risk_v0.yaml", "replay_approval_v1.yaml"])
def test_replay_rejects_restricted_configuration_paths_before_reading_any_file(
    tmp_path, monkeypatch, name
):
    from tradingbuddy.evaluation import load_approved_replay_inputs

    config = tmp_path / "configs"
    config.mkdir()
    (config / name).symlink_to(tmp_path / "data" / "holdout" / name)

    def unexpected(*args, **kwargs):
        pytest.fail("replay read a file before validating configuration paths")

    monkeypatch.setattr(Path, "read_bytes", unexpected)
    monkeypatch.setattr(Path, "read_text", unexpected)
    with pytest.raises(RestrictedDataError, match="Restricted dataset path"):
        load_approved_replay_inputs("exploration", config_dir=config, data_dir=tmp_path)


def write_bound_exploration(root, frame, day, *, record_count=None):
    import yaml

    config = root / "configs"
    config.mkdir()
    snapshot = root / "approved" / "exploration" / "XLF-sip-raw"
    page = snapshot / "normalized" / "bars.parquet"
    page.parent.mkdir(parents=True)
    frame.assign(symbol="XLF", feed="sip").to_parquet(page, index=False)
    checksums = {"normalized/bars.parquet": sha256(page.read_bytes()).hexdigest()}
    manifest = snapshot / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "status": "complete",
                "symbol": "XLF",
                "feed": "sip",
                "adjustment": "raw",
                "split": "exploration",
                "date_bounds": {"start": day, "end": day},
                "record_count": len(frame) if record_count is None else record_count,
                "checksums": checksums,
                "checksum": sha256(json.dumps(checksums, sort_keys=True).encode()).hexdigest(),
            }
        )
    )
    risk = {"mode": "replay", "live_enabled": False, "frozen": True}
    experiment = {
        **risk,
        "phase": "offline_evaluation",
        "universe": ["XLF"],
        "research_feed": "sip",
        "date_splits": {"exploration": {"start": day, "end": day}},
    }
    for name, value in (("experiment", experiment), ("risk", risk)):
        (config / f"{name}_v0.yaml").write_text(yaml.safe_dump(value))
    approval = {
        "implementation": "minute-mandate-v1",
        "approved_splits": ["exploration"],
        "exploration_spread_bps": "2",
        "experiment_sha256": sha256((config / "experiment_v0.yaml").read_bytes()).hexdigest(),
        "risk_sha256": sha256((config / "risk_v0.yaml").read_bytes()).hexdigest(),
        "snapshot_manifests": {"exploration": sha256(manifest.read_bytes()).hexdigest()},
    }
    (config / "replay_approval_v1.yaml").write_text(yaml.safe_dump(approval))
    return config, manifest


@pytest.mark.parametrize("problem", ["missing_close", "duplicate", "zero_volume", "count_mismatch"])
def test_approved_split_validates_the_grid_before_returning_market_data(tmp_path, problem):
    from tradingbuddy.evaluation import load_approved_replay_inputs

    day = "2026-11-27"
    original = session_frame(day)
    assert len(original) == 210
    frame = original.copy()
    if problem == "missing_close":
        frame = frame.iloc[:-1]
    elif problem == "duplicate":
        frame = pd.concat([frame.iloc[:-1], frame.iloc[[-2]]])
    elif problem == "zero_volume":
        frame.loc[12, "volume"] = 0
    count = len(frame) + 1 if problem == "count_mismatch" else len(frame)
    config, _ = write_bound_exploration(tmp_path, frame, day, record_count=count)
    expected = (
        "manifest count disagrees" if problem == "count_mismatch" else "invalid decision data"
    )
    with pytest.raises(ValueError, match=expected):
        load_approved_replay_inputs("exploration", config_dir=config, data_dir=tmp_path)


def test_approved_split_accepts_the_shortened_exchange_grid(tmp_path):
    from tradingbuddy.evaluation import load_approved_replay_inputs

    day = "2026-11-27"
    config, _ = write_bound_exploration(tmp_path, session_frame(day), day)
    approved = load_approved_replay_inputs("exploration", config_dir=config, data_dir=tmp_path)
    assert len(approved.frame) == 210
    assert approved.frame.bar_end.iloc[-1] == pd.Timestamp("2026-11-27T18:00:00Z")


def test_evaluator_cli_verifies_approved_inputs_without_running_scenarios(
    tmp_path, monkeypatch, capsys
):
    from tradingbuddy import evaluation

    def unexpected(*args, **kwargs):
        pytest.fail("Input verification must not reach the replay scenario matrix")

    day = "2026-11-27"
    _, original_manifest = write_bound_exploration(tmp_path, session_frame(day), day)
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "approved").rename(data / "approved")
    manifest = data / original_manifest.relative_to(tmp_path)
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(sys, "argv", [str(command), "exploration", "--verify-inputs"])
    monkeypatch.setattr(evaluation, "_scenario_matrix", unexpected)

    runpy.run_path(str(command), run_name="__main__")
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["snapshot_manifest_sha256"] == sha256(manifest.read_bytes()).hexdigest()
    assert receipt["availability_basis"] == "historical_bar_end_assumption"
    assert receipt["sessions_by_minute_count"] == {"210": 1}
    assert receipt["sessions"] == 1
    assert receipt["bars"] == 210

    monkeypatch.setattr(sys, "argv", [*sys.argv, "--include-execution-evidence"])
    with pytest.raises(SystemExit) as failure:
        runpy.run_path(str(command), run_name="__main__")
    assert failure.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "--include-execution-evidence requires --output" in captured.err

    reserved_output = tmp_path / "reserved-output"
    reserved_output.symlink_to(data / "holdout", target_is_directory=True)
    monkeypatch.setattr(
        sys,
        "argv",
        [str(command), "exploration", "--output", str(reserved_output / "report")],
    )
    with pytest.raises(SystemExit) as failure:
        runpy.run_path(str(command), run_name="__main__")
    assert failure.value.code == 2
    assert "Restricted dataset path" in capsys.readouterr().err

    monkeypatch.setattr(sys, "argv", [str(command), "exploration", "--verify-inputs"])
    manifest.write_text(manifest.read_text() + "\n")
    with pytest.raises(SystemExit) as failure:
        runpy.run_path(str(command), run_name="__main__")
    assert failure.value.code == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "manifest does not match the frozen approval" in captured.err


@pytest.fixture
def saved_execution_reports(tmp_path, monkeypatch):
    day = "2026-09-25"
    frame = session_frame(day).assign(high=100, low=99.9)
    frame.loc[[30, 35], ["high", "close"]] = 101
    frame.loc[[30, 35], "low"] = 99.8
    frame.loc[32, ["high", "vendor_response_hash"]] = [105, "capped-entry-page"]
    frame.loc[[40, 41], ["low", "vendor_response_hash"]] = [97.0, "stop-page"]
    frame.loc[47, "low"] = 99.0
    frame.loc[52, ["high", "close"]] = 110
    _, manifest = write_bound_exploration(tmp_path, frame, day)
    manifest_hash = sha256(manifest.read_bytes()).hexdigest()
    data = tmp_path / "data"
    data.mkdir()
    (tmp_path / "approved").rename(data / "approved")
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"
    monkeypatch.chdir(tmp_path)

    def run_report(directory, *flags):
        args = [str(command), "exploration", "--output", str(tmp_path / directory), *flags]
        monkeypatch.setattr(sys, "argv", args)
        runpy.run_path(str(command), run_name="__main__")
        return tmp_path / directory / "replay.json"

    return (
        run_report("basic"),
        run_report("enriched", "--include-execution-evidence"),
        manifest_hash,
    )


def test_evaluator_cli_exports_execution_evidence_from_the_bound_fixture(saved_execution_reports):
    basic_path, enriched_path, manifest_hash = saved_execution_reports
    basic = json.loads(basic_path.read_bytes())
    enriched = json.loads(enriched_path.read_bytes())
    assert enriched.pop("execution_evidence") == {
        "schema": "minute_replay_execution_evidence_v3",
        "implementation": "minute-mandate-v1",
        "snapshot_manifest_sha256": manifest_hash,
    }
    cash = next(row for row in enriched["scenarios"] if row["arm"] == "cash")
    assert cash["execution_evidence"] == {
        "entries": [],
        "rejections": [],
        "attempts": [],
        "exits": [],
        "fills": [],
    }
    primary = next(
        row
        for row in enriched["scenarios"]
        if row["hypothesis"] == "H1" and row["arm"] == "strategy" and row["primary"]
    )
    trace = primary["execution_evidence"]
    capped, entered, exited = trace["attempts"]
    assert capped["status"] == "price_constraint" and capped["fill_id"] is None
    assert capped["observation"]["vendor_response_hash"] == "capped-entry-page"
    buy, sell = trace["fills"]
    assert entered["fill_id"] == buy["fill_id"]
    assert exited["fill_id"] == sell["fill_id"]
    assert sell["broker_order_id"] == exited["intent"]["client_order_id"]
    (exit_event,) = trace["exits"]
    assert exit_event["reason"] == "stop"
    assert exit_event["entry_fill_id"] == buy["fill_id"]
    assert exit_event["exit_order_id"] == sell["broker_order_id"]
    assert exit_event["stop_price"] == "99.8"
    assert exit_event["stop_observation"]["vendor_response_hash"] == "stop-page"
    assert pd.Timestamp(exit_event["stop_observation"]["available_at"]) == pd.Timestamp(
        exit_event["at"]
    )
    assert pd.Timestamp(exited["execution_start"]) > pd.Timestamp(exit_event["at"])
    failed_entry, successful_entry = trace["entries"]
    assert failed_entry["order_id"] == capped["intent"]["client_order_id"]
    assert successful_entry["order_id"] == entered["intent"]["client_order_id"]
    assert successful_entry["stop_price"] == "99.8"
    catalog = enriched.pop("entry_observations")
    (rejection,) = trace["rejections"]
    assert rejection["reason"] == "budget"
    assert len(rejection["observation_ids"]) == 32
    assert catalog[rejection["observation_ids"][-1]]["bar"]["close"] == "110"
    assert len(failed_entry["observation_ids"]) == 31
    assert len(successful_entry["observation_ids"]) == 32
    assert failed_entry["observation_ids"][:30] == successful_entry["observation_ids"][:30]
    assert all(
        pd.Timestamp(catalog[key]["available_at"])
        <= pd.Timestamp(entered["intent"]["available_at"])
        for key in successful_entry["observation_ids"]
    )
    wick = next(
        row
        for row in enriched["scenarios"]
        if row["hypothesis"] == "H2" and row["arm"] == "strategy" and row["primary"]
    )
    wick_entry = wick["execution_evidence"]["entries"][0]
    assert len(wick_entry["observation_ids"]) == 50
    assert wick_entry["stop_price"] == "98.99"
    for row in enriched["scenarios"]:
        row.pop("execution_evidence")
    assert basic == enriched
    assert (
        basic_path.with_suffix(".md").read_bytes() == enriched_path.with_suffix(".md").read_bytes()
    )


def test_saved_execution_evidence_verifies_without_replaying_or_reading_a_dataset(
    saved_execution_reports, tmp_path, monkeypatch, capsys
):
    from tradingbuddy import evaluation
    from tradingbuddy.research import replay_evidence

    def unexpected(*args, **kwargs):
        pytest.fail("Saved evidence verification opened a dataset or ran the scenario matrix")

    monkeypatch.setattr(evaluation, "load_approved_replay_inputs", unexpected)
    monkeypatch.setattr(evaluation, "_scenario_matrix", unexpected)
    monkeypatch.setattr(replay_evidence, "load_approved_replay_inputs", unexpected)
    basic_path, enriched_path, manifest_hash = saved_execution_reports
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"

    def verify(path, split="exploration"):
        monkeypatch.setattr(sys, "argv", [str(command), split, "--verify-evidence", str(path)])
        runpy.run_path(str(command), run_name="__main__")

    verify(enriched_path)
    receipt = json.loads(capsys.readouterr().out)
    raw = enriched_path.read_bytes()
    report = json.loads(raw)
    traces = [row["execution_evidence"] for row in report["scenarios"]]
    assert receipt == {
        "scope": "saved_execution_evidence",
        "split": "exploration",
        "report_sha256": sha256(raw).hexdigest(),
        "snapshot_manifest_sha256": manifest_hash,
        "scenarios_verified": 32,
        "accounting_scenarios_verified": 32,
        "attempts_verified": sum(len(trace["attempts"]) for trace in traces),
        "order_attempt_sequence_verified": True,
        "exits_verified": sum(len(trace["exits"]) for trace in traces),
        "fills_verified": sum(len(trace["fills"]) for trace in traces),
        "entries_verified": sum(len(trace["entries"]) for trace in traces),
        "entry_sizing_checks_verified": sum(
            len(trace["entries"]) + len(trace["rejections"]) for trace in traces
        ),
        "rejected_entries_verified": sum(len(trace["rejections"]) for trace in traces),
    }

    def assert_rejected(path, message, *, split="exploration"):
        with pytest.raises(SystemExit) as failure:
            verify(path, split)
        assert failure.value.code == 2
        captured = capsys.readouterr()
        assert captured.out == ""
        assert message in captured.err

    assert_rejected(basic_path, "execution_evidence")
    assert_rejected(enriched_path, "split or schema", split="validation")

    saved_row = next(
        index
        for index, trace in enumerate(traces)
        if trace["exits"] and trace["exits"][0]["reason"] == "stop"
    )
    tampered = tmp_path / "tampered.json"
    modified = deepcopy(report)
    modified["infrastructure_baseline_usd"] = "1.00"
    tampered.write_text(json.dumps(modified))
    assert_rejected(tampered, "saved replay baseline data cost must be zero")

    for field in ("sessions_processed", "halted", "unresolved_position"):
        for remove in (True, False):
            modified = deepcopy(report)
            if remove:
                modified["scenarios"][saved_row].pop(field)
            else:
                modified["scenarios"][saved_row][field] = None
            tampered.write_text(json.dumps(modified))
            assert_rejected(tampered, f"current evidence requires saved scenario {field}")

    for field, value in (
        ("sessions_processed", True),
        ("halted", "false"),
        ("unresolved_position", 0),
    ):
        modified = deepcopy(report)
        modified["scenarios"][saved_row][field] = value
        tampered.write_text(json.dumps(modified))
        assert_rejected(tampered, f"scenarios.{saved_row}.{field}")

    for field, value in (
        ("buy_fills", 999),
        ("sell_fills", 999),
        ("closed_position_seconds", 999),
        ("regulatory_fees", "999"),
        ("net_change_usd", "999"),
        ("net_change_after_fixed_window_data_cost_usd", "999"),
    ):
        modified = deepcopy(report)
        modified["scenarios"][saved_row][field] = value
        tampered.write_text(json.dumps(modified))
        assert_rejected(tampered, f"saved scenario {field} disagrees with the fill ledger")

    modified = deepcopy(report)
    row = modified["scenarios"][saved_row]
    row["net_change_usd"] = str(Decimal(row["net_change_usd"]).next_plus())
    tampered.write_text(json.dumps(modified))
    assert_rejected(tampered, "saved scenario net_change_usd disagrees with the fill ledger")

    for field, value, message in (
        ("entry_fill_id", "f" * 64, "missing or non-buy entry fill"),
        ("stop_observation.available_at", "2026-09-25T23:59:59Z", "source observation"),
        ("stop_price", "0.01", "post-entry breach"),
    ):
        modified = deepcopy(report)
        decision = modified["scenarios"][saved_row]["execution_evidence"]["exits"][0]
        if "." in field:
            source, key = field.split(".")
            decision[source][key] = value
        else:
            decision[field] = value
        tampered.write_text(json.dumps(modified))
        assert_rejected(tampered, message)

    modified = deepcopy(report)
    modified["scenarios"][saved_row]["execution_evidence"]["fills"][0]["price"] = "0.01"
    tampered.write_text(json.dumps(modified))
    assert_rejected(tampered, "fill differs from its execution evidence")

    report["scenarios"].pop()
    tampered.write_text(json.dumps(report))
    assert_rejected(tampered, "scenario matrix does not match")

    legacy = json.loads(raw)
    legacy["execution_evidence"]["schema"] = "minute_replay_execution_evidence_v1"
    legacy.pop("entry_observations")
    for row in legacy["scenarios"]:
        row["execution_evidence"].pop("entries")
        row["execution_evidence"].pop("rejections")
        row.pop("sessions_processed")
        row.pop("halted")
        row.pop("unresolved_position")
    tampered.write_text(json.dumps(legacy))
    verify(tampered)
    assert "entries_verified" not in json.loads(capsys.readouterr().out)

    prior = json.loads(raw)
    prior["execution_evidence"]["schema"] = "minute_replay_execution_evidence_v2"
    used = set()
    for row in prior["scenarios"]:
        evidence = row["execution_evidence"]
        evidence.pop("rejections")
        used.update(digest for entry in evidence["entries"] for digest in entry["observation_ids"])
    prior["entry_observations"] = {key: prior["entry_observations"][key] for key in used}
    tampered.write_text(json.dumps(prior))
    verify(tampered)
    assert "entry_sizing_checks_verified" not in json.loads(capsys.readouterr().out)

    modified = json.loads(raw)
    sizing_row = next(
        row
        for row in modified["scenarios"]
        if row["arm"] == "strategy" and row["hypothesis"] == "H1" and row["primary"]
    )
    evidence = sizing_row["execution_evidence"]
    (rejection,) = evidence["rejections"]
    event = next(
        event
        for event in sizing_row["events"]
        if event["at"] == rejection["at"] and event["reason"] == rejection["reason"]
    )
    evidence["rejections"] = []
    tampered.write_text(json.dumps(modified))
    assert_rejected(tampered, "report sizing rejections do not match")
    evidence["rejections"] = [rejection]
    rejection["reason"] = event["reason"] = "invalid_stop"
    tampered.write_text(json.dumps(modified))
    assert_rejected(tampered, "differs from its settled-cash sizing")
    rejection["reason"] = event["reason"] = "budget"
    capped = next(
        attempt for attempt in evidence["attempts"] if attempt["status"] == "price_constraint"
    )
    capped["intent"]["quantity"] = "9"
    tampered.write_text(json.dumps(modified))
    assert_rejected(tampered, "differs from its settled-cash sizing")

    modified = json.loads(raw)
    modified["scenarios"][saved_row]["execution_evidence"]["entries"][0]["stop_price"] = "0.01"
    tampered.write_text(json.dumps(modified))
    assert_rejected(tampered, "does not reproduce the stop")

    modified = json.loads(raw)
    next(iter(modified["entry_observations"].values()))["vendor_response_hash"] = "replacement"
    tampered.write_text(json.dumps(modified))
    assert_rejected(tampered, "invalid observation hash")

    modified = json.loads(raw)
    entry = modified["scenarios"][saved_row]["execution_evidence"]["entries"][0]
    source = deepcopy(modified["entry_observations"][entry["observation_ids"][-1]])
    source["available_at"] = "2026-09-25T23:59:59Z"
    digest = evaluation.observation_digest(source)
    modified["entry_observations"][digest] = source
    entry["observation_ids"][-1] = digest
    entry["inputs_sha256"] = evaluation.entry_inputs_digest(entry["observation_ids"])
    tampered.write_text(json.dumps(modified))
    assert_rejected(tampered, "source observation is incompatible with the intent or cutoff")


def test_saved_opening_explanation_follows_the_same_verified_entry_policy(
    saved_execution_reports, monkeypatch, capsys
):
    from tradingbuddy.evaluation import entry_inputs_digest, observation_digest

    _, saved, _ = saved_execution_reports
    raw = json.loads(saved.read_bytes())
    report_row = next(
        row
        for row in raw["scenarios"]
        if row["arm"] == "strategy"
        and row["hypothesis"] == "H1"
        and row["primary"]
        and not row["profit_stop"]
    )
    order = report_row["execution_evidence"]["attempts"][0]["intent"]
    cutoff = datetime.fromisoformat(order["available_at"])
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"
    base = [str(command), "exploration", "--verify-evidence", str(saved)]

    def run(when):
        monkeypatch.setattr(
            sys, "argv", [*base, "--verify-sources", "--explain-entry-at", when.isoformat()]
        )
        runpy.run_path(str(command), run_name="__main__")
        explanation = json.loads(capsys.readouterr().out)["source_verification"][
            "entry_explanations"
        ]
        assert explanation["cutoff_at_utc"] == when.isoformat()
        assert explanation["session_date_et"] == order["session_date"]
        assert len(explanation["scenarios"]) == 32
        assert {row["reason"] for row in explanation["scenarios"] if row["arm"] == "cash"} == {
            "cash_control"
        }
        observations = explanation["observations"]
        assert all(digest == observation_digest(value) for digest, value in observations.items())
        assert all(
            datetime.fromisoformat(value["available_at"]) <= when for value in observations.values()
        )
        for row in explanation["scenarios"]:
            if "current_observation_id" in row:
                assert row["current_observation_id"] in observations
            if "entry_rule" in row:
                rule = row["entry_rule"]
                assert rule["inputs_sha256"] == entry_inputs_digest(rule["observation_ids"])
                assert set(rule["observation_ids"]) <= observations.keys()
        return next(
            row
            for row in explanation["scenarios"]
            if row["arm"] == "strategy"
            and row["hypothesis"] == "H1"
            and row["slippage_bps_per_side"] == 5
            and not row["profit_stop"]
        )

    first = run(cutoff - timedelta(minutes=1))
    assert first["reason"] == "entry_rule_not_satisfied"
    assert first["entry_rule"]["reason"] == "opening_range_cross_not_yet_eligible"
    assert first["current_minute_available_at_utc"] == (cutoff - timedelta(minutes=1)).isoformat()
    proposed = run(cutoff)
    assert (proposed["reason"], proposed["order_id"]) == ("buy_proposed", order["client_order_id"])
    assert proposed["entry_rule"]["reason"] == "opening_range_crossed"
    assert proposed["entry_rule"]["values"] == {
        "opening_range_high": "100",
        "previous_close": "100",
        "signal_close": "101",
    }
    assert len(proposed["entry_rule"]["observation_ids"]) == 31
    pending = run(cutoff + timedelta(minutes=1))
    assert (pending["reason"], pending["order_id"]) == ("order_pending", order["client_order_id"])
    assert "entry_rule" not in pending

    monkeypatch.setattr(sys, "argv", [*base, "--explain-entry-at", cutoff.isoformat()])
    with pytest.raises(SystemExit) as missing:
        runpy.run_path(str(command), run_name="__main__")
    assert missing.value.code == 2
    assert "requires --verify-sources" in capsys.readouterr().err
    with pytest.raises(SystemExit) as invalid:
        run(cutoff + timedelta(microseconds=1))
    assert invalid.value.code == 2
    assert "requires a completed regular-session minute cutoff" in capsys.readouterr().err


def test_wick_explanation_distinguishes_unavailable_history_from_failed_geometry():
    from tradingbuddy.features import MINUTE, TracedMinutes
    from tradingbuddy.strategies.entry_rule_trace import EntryRuleTrace
    from tradingbuddy.strategies.wick_rejection import wick_rejection_stop

    opening = datetime(2026, 1, 30, 14, 30, tzinfo=UTC)
    cutoff = opening + 35 * MINUTE
    bars = {
        start: Bar(start=start, end=start + MINUTE, open=100, high=101, low=99, close=100, volume=1)
        for start in (opening + offset * MINUTE for offset in range(36))
    }
    traced = TracedMinutes(bars, track_missing=True)
    request = EntryRuleTrace()
    assert wick_rejection_stop(traced, session_open=opening, as_of=cutoff, trace=request) is None
    assert request.reason == "wick_geometry_not_met"
    assert request.values["candle_low"] == Decimal(99)
    assert cutoff not in traced.accessed
    assert len(traced.accessed) == 35

    missing = opening + 4 * MINUTE
    del bars[missing]
    traced = TracedMinutes(bars, track_missing=True)
    assert wick_rejection_stop(traced, session_open=opening, as_of=cutoff, trace=request) is None
    assert request.reason == "wick_history_missing_minute"
    assert traced.missing == {missing}
    assert traced.accessed == {opening + offset * MINUTE for offset in range(4)}


def test_saved_execution_checks_intent_metadata_and_unfilled_attempt_order(saved_execution_reports):
    from tradingbuddy.research.replay_evidence import verify_execution_evidence

    _, enriched, _ = saved_execution_reports
    raw = enriched.read_bytes()
    assert verify_execution_evidence(raw, split="exploration")["order_attempt_sequence_verified"]
    reference = json.loads(raw)
    row_index = next(
        index
        for index, row in enumerate(reference["scenarios"])
        if len(row["execution_evidence"]["attempts"]) > 1
        and any(attempt["fill_id"] is None for attempt in row["execution_evidence"]["attempts"])
    )
    attempts = reference["scenarios"][row_index]["execution_evidence"]["attempts"]
    unfilled = next(index for index, attempt in enumerate(attempts) if attempt["fill_id"] is None)
    neighbor = unfilled - 1 if unfilled else 1
    attempts[neighbor], attempts[unfilled] = attempts[unfilled], attempts[neighbor]
    with pytest.raises(ValueError, match="out of decision and receipt order"):
        verify_execution_evidence(json.dumps(reference).encode(), split="exploration")

    for field, value in (
        ("decision_id", "different-decision"),
        ("risk_id", "different-risk-check"),
        ("status", "accepted"),
        ("event_time", "2026-09-01T00:00:00Z"),
        ("notional", "250"),
        ("price_constraint", "0.01"),
    ):
        modified = json.loads(raw)
        sale = next(
            row["intent"]
            for scenario in modified["scenarios"]
            for row in scenario["execution_evidence"]["attempts"]
            if row["intent"]["side"] == "sell"
        )
        if field == "event_time":
            value = (pd.Timestamp(sale["available_at"]) - pd.Timedelta(microseconds=1)).isoformat()
        sale[field] = value
        with pytest.raises(ValueError, match="intent metadata disagrees with its replay decision"):
            verify_execution_evidence(json.dumps(modified).encode(), split="exploration")


def rewrite_entry_observation(report, old_digest, **changes):
    from tradingbuddy.evaluation import entry_inputs_digest, observation_digest

    observation = report["entry_observations"].pop(old_digest)
    observation.update(changes)
    observation = MarketObservation.model_validate(observation).model_dump(mode="json")
    new_digest = observation_digest(observation)
    report["entry_observations"][new_digest] = observation
    for row in report["scenarios"]:
        evidence = row["execution_evidence"]
        for check in (*evidence["entries"], *evidence["rejections"]):
            identifiers = [
                new_digest if digest == old_digest else digest
                for digest in check["observation_ids"]
            ]
            check["observation_ids"] = identifiers
            check["inputs_sha256"] = entry_inputs_digest(identifiers)


def test_saved_evidence_enforces_historical_bar_clocks_without_a_dataset(saved_execution_reports):
    from tradingbuddy.research.replay_evidence import verify_execution_evidence

    _, enriched_path, _ = saved_execution_reports
    raw = enriched_path.read_bytes()
    report = json.loads(raw)
    digest, observation = min(
        report["entry_observations"].items(), key=lambda row: row[1]["bar"]["start"]
    )
    start = datetime.fromisoformat(observation["bar"]["start"])
    end = datetime.fromisoformat(observation["bar"]["end"])
    step = timedelta(microseconds=1)
    changes = (
        {"event_time": (start + step).isoformat()},
        {"exchange_timestamp": (start + step).isoformat()},
        {"available_at": (end + step).isoformat()},
        {"received_time": end.isoformat()},
        {"availability_basis": "observed_receipt", "received_time": end.isoformat()},
        {"retrieval_time": (end - step).isoformat()},
        {"retrieval_time": (datetime.now(UTC) + timedelta(days=1)).isoformat()},
    )
    verify_execution_evidence(raw, split="exploration")
    for change in changes:
        rewritten = deepcopy(report)
        rewrite_entry_observation(rewritten, digest, **change)
        with pytest.raises(
            ValueError, match="source observation violates the historical bar clock"
        ):
            verify_execution_evidence(json.dumps(rewritten).encode(), split="exploration")


def test_saved_evidence_matches_approved_sources_and_rejects_rewritten_provenance(
    saved_execution_reports, tmp_path, monkeypatch, capsys
):
    from tradingbuddy import evaluation

    def unexpected(*args, **kwargs):
        pytest.fail("Source verification ran the scenario matrix")

    monkeypatch.setattr(evaluation, "_scenario_matrix", unexpected)
    _, enriched_path, _ = saved_execution_reports
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"

    def verify(path, *flags):
        monkeypatch.setattr(
            sys, "argv", [str(command), "exploration", "--verify-evidence", str(path), *flags]
        )
        runpy.run_path(str(command), run_name="__main__")

    raw = enriched_path.read_bytes()
    report = json.loads(raw)
    verify(enriched_path, "--verify-sources")
    receipt = json.loads(capsys.readouterr().out)
    sources = receipt["source_verification"]
    starts = {pd.Timestamp(row["bar"]["start"]) for row in report["entry_observations"].values()}
    for row in report["scenarios"]:
        evidence = row["execution_evidence"]
        starts.update(
            pd.Timestamp(attempt["execution_start"])
            for attempt in evidence["attempts"]
            if attempt["status"] != "session_ended_before_execution"
        )
        starts.update(
            pd.Timestamp(exit_["stop_observation"]["bar"]["start"])
            for exit_ in evidence["exits"]
            if exit_["stop_observation"] is not None
        )
    entry_cutoffs = sources.pop("entry_cutoffs_checked_for_omissions")
    assert receipt["entries_verified"] < entry_cutoffs <= 28 * 330
    assert sources == {
        "approval_sha256": sha256(Path("configs/replay_approval_v1.yaml").read_bytes()).hexdigest(),
        "snapshot_checksum": report["snapshot_checksum"],
        "availability_basis": "historical_bar_end_assumption",
        "sessions_with_source_checks": 1,
        "distinct_source_minutes_verified": len(starts),
        "attempts_checked_against_snapshot": receipt["attempts_verified"],
        "fixed_window_data_cost_verified": True,
        "first_exit_cutoffs_verified": receipt["exits_verified"],
        "scenario_events_verified": sum(len(row["events"]) for row in report["scenarios"]),
        "unresolved_position_flags_verified": len(report["scenarios"]),
        "risk_halt_transitions_verified": sum(
            event["reason"] in {"daily_halt", "weekly_halt", "drawdown_halt"}
            for row in report["scenarios"]
            for event in row["events"]
        ),
    }

    changed_path = tmp_path / "rewritten.json"

    legacy = json.loads(raw)
    legacy["execution_evidence"]["schema"] = "minute_replay_execution_evidence_v1"
    legacy.pop("entry_observations")
    for row in legacy["scenarios"]:
        row["execution_evidence"].pop("entries")
        row["execution_evidence"].pop("rejections")
    changed_path.write_text(json.dumps(legacy))
    verify(changed_path, "--verify-sources")
    legacy_checks = json.loads(capsys.readouterr().out)["source_verification"]
    assert "first_exit_cutoffs_verified" not in legacy_checks
    assert legacy_checks["attempts_checked_against_snapshot"] == receipt["attempts_verified"]

    def rejects_rewritten(modified, message):
        changed_path.write_text(json.dumps(modified))
        verify(changed_path)
        assert "source_verification" not in json.loads(capsys.readouterr().out)
        with pytest.raises(SystemExit) as failure:
            verify(changed_path, "--verify-sources")
        assert failure.value.code == 2
        result = capsys.readouterr()
        assert result.out == ""
        assert message in result.err

    modified = json.loads(raw)
    row = next(
        row
        for row in modified["scenarios"]
        if any(e["reason"] == "entry_expired" for e in row["events"])
    )
    expired = next(event for event in row["events"] if event["reason"] == "entry_expired")
    row["events"].remove(expired)
    rejects_rewritten(modified, "saved event stream disagrees with the reconstructed lifecycle")

    modified = json.loads(raw)
    modified["scenarios"][0]["unresolved_position"] = True
    changed_path.write_text(json.dumps(modified))
    for flags in ((), ("--verify-sources",)):
        with pytest.raises(SystemExit) as failure:
            verify(changed_path, *flags)
        assert failure.value.code == 2
        assert "unresolved position flag disagrees with the fill ledger" in capsys.readouterr().err

    modified = json.loads(raw)
    modified["scenarios"][0]["sessions_processed"] += 1
    rejects_rewritten(modified, "saved session count disagrees with the reconstructed exit policy")

    modified = json.loads(raw)
    modified["infrastructure_sensitivity_usd"] = "0.00"
    for row in modified["scenarios"]:
        row["net_change_after_fixed_window_data_cost_usd"] = row["net_change_usd"]
    rejects_rewritten(modified, "fixed-window data cost disagrees with the approved dates")

    for omission in ("unfilled_buy", "rejection", "all_decisions"):
        modified = json.loads(raw)
        row = next(
            scenario
            for scenario in modified["scenarios"]
            if scenario["primary"]
            and scenario["hypothesis"] == "H1"
            and scenario["arm"] == "strategy"
        )
        evidence = row["execution_evidence"]
        if omission == "rejection":
            rejection = evidence["rejections"].pop()
            marker = (rejection["at"], rejection["reason"])
        elif omission == "unfilled_buy":
            expired = next(
                attempt
                for attempt in evidence["attempts"]
                if attempt["status"] == "price_constraint"
            )
            evidence["attempts"].remove(expired)
            identity = expired["intent"]["client_order_id"]
            evidence["entries"] = [
                entry for entry in evidence["entries"] if entry["order_id"] != identity
            ]
            marker = (expired["checked_at"], "entry_expired")
        else:
            for key in evidence:
                evidence[key] = []
            row["events"] = row["fills"] = []
            row.update(
                buy_fills=0,
                sell_fills=0,
                closed_position_seconds=0,
                regulatory_fees="0",
                net_change_usd="0",
                net_change_after_fixed_window_data_cost_usd=str(
                    -Decimal(modified["infrastructure_sensitivity_usd"])
                ),
            )
            marker = None
        row["events"] = [
            event for event in row["events"] if (event["at"], event["reason"]) != marker
        ]
        used = {
            digest
            for scenario in modified["scenarios"]
            for group in ("entries", "rejections")
            for entry in scenario["execution_evidence"][group]
            for digest in entry["observation_ids"]
        }
        modified["entry_observations"] = {
            digest: source
            for digest, source in modified["entry_observations"].items()
            if digest in used
        }
        reason = (
            "missing or incorrect sizing rejection"
            if omission == "rejection"
            else "missing or incorrect buy decision"
        )
        rejects_rewritten(modified, reason)

    for field in ("snapshot_checksum", "experiment_sha256", "risk_sha256"):
        modified = json.loads(raw)
        modified[field] = "0" * 64
        rejects_rewritten(modified, "disagrees with the approved split")
    modified = json.loads(raw)
    modified["execution_evidence"]["snapshot_manifest_sha256"] = "0" * 64
    rejects_rewritten(modified, "snapshot manifest disagrees with the approved split")

    modified = json.loads(raw)
    old = next(reversed(modified["entry_observations"]))
    rewrite_entry_observation(modified, old, vendor_response_hash="rewritten entry source")
    rejects_rewritten(modified, "disagrees with the approved minute")

    for change in ("rewrite", "omit", "pretend_closed"):
        modified = json.loads(raw)
        rejected = next(
            attempt
            for row in modified["scenarios"]
            for attempt in row["execution_evidence"]["attempts"]
            if attempt["status"] == "price_constraint" and attempt["intent"]["side"] == "buy"
        )
        if change == "omit":
            rejected["status"] = "execution_bar_unavailable"
            rejected["observation"] = None
        elif change == "pretend_closed":
            rejected["status"] = "session_ended_before_execution"
            rejected["observation"] = None
            rejected["checked_at"] = rejected["execution_start"]
        else:
            rejected["observation"]["vendor_response_hash"] = "rewritten execution source"
        reason = (
            "disagrees with the approved close"
            if change == "pretend_closed"
            else "saved execution source"
        )
        rejects_rewritten(modified, reason)

    modified = json.loads(raw)
    stop = next(
        exit_["stop_observation"]
        for row in modified["scenarios"]
        for exit_ in row["execution_evidence"]["exits"]
        if exit_["reason"] == "stop"
    )
    stop["vendor_response_hash"] = "rewritten stop source"
    rejects_rewritten(modified, "disagrees with the approved minute")

    for reason in ("horizon", "protective_exit"):
        modified = json.loads(raw)
        row = next(
            scenario
            for scenario in modified["scenarios"]
            if any(event["reason"] == "stop" for event in scenario["execution_evidence"]["exits"])
        )
        exit_ = next(
            event for event in row["execution_evidence"]["exits"] if event["reason"] == "stop"
        )
        event = next(
            event
            for event in row["events"]
            if event["at"] == exit_["at"] and event["reason"] == "stop"
        )
        event["reason"] = exit_["reason"] = reason
        exit_["stop_price"] = exit_["stop_observation"] = None
        rejects_rewritten(modified, "disagrees with the first policy trigger")

    modified = json.loads(raw)
    modified["scenarios"][0]["halted"] = not modified["scenarios"][0]["halted"]
    rejects_rewritten(modified, "halt flag disagrees with the reconstructed exit policy")

    approval = Path("configs/replay_approval_v1.yaml")
    approved = approval.read_bytes()
    alternate = approved.replace(b"exploration_spread_bps: '2'", b"exploration_spread_bps: '3'")
    assert alternate != approved
    approval.write_bytes(alternate)
    rejects_rewritten(report, "exploration spread disagrees with the approved split")
    approval.write_bytes(approved)

    # Fall through the existing approved-path guard before following the manifest link.
    manifest = Path("data/approved/exploration/XLF-sip-raw/manifest.json")
    manifest.unlink()
    manifest.symlink_to(tmp_path / "data" / "holdout" / "manifest.json")
    with pytest.raises(SystemExit) as failure:
        verify(enriched_path, "--verify-sources")
    assert failure.value.code == 2
    assert "Restricted dataset path" in capsys.readouterr().err


def test_policy_rejects_a_later_stop_even_if_its_approved_bar_breaches(saved_execution_reports):
    from tradingbuddy.evaluation import load_approved_replay_inputs
    from tradingbuddy.research.replay_decision_evidence import verify_decision_policy
    from tradingbuddy.research.replay_evidence import SavedReport, _session_times

    _, enriched_path, _ = saved_execution_reports
    report = SavedReport.model_validate_json(enriched_path.read_bytes())
    scenario = next(
        row
        for row in report.scenarios
        if row.primary and row.hypothesis == "H1" and row.arm == "strategy"
    )
    (recorded,) = scenario.execution_evidence.exits
    assert recorded.stop_observation is not None
    day = recorded.stop_observation.session_date
    bars = {
        row.bar.end: row
        for row in load_approved_replay_inputs("exploration").session_bars(day)
        if row.bar is not None
    }
    assert verify_decision_policy(scenario, {day: _session_times(day)}, {day: bars})[0] == 1
    later = recorded.at + timedelta(minutes=1)
    assert bars[later].bar.low <= recorded.stop_price
    scenario.execution_evidence.exits[0] = recorded.model_copy(
        update={"at": later, "stop_observation": bars[later]}
    )
    with pytest.raises(ValueError, match="disagrees with the first policy trigger"):
        verify_decision_policy(scenario, {day: _session_times(day)}, {day: bars})


def test_policy_requires_both_events_for_a_failed_exit(saved_execution_reports):
    from tradingbuddy.evaluation import EntrySources, load_approved_replay_inputs, replay_fill_row
    from tradingbuddy.research.replay_decision_evidence import (
        EntryExplanation,
        verify_decision_policy,
    )
    from tradingbuddy.research.replay_evidence import (
        SavedEvent,
        SavedReport,
        _session_times,
        _verify_scenario,
    )
    from tradingbuddy.research.replay_fill_trace import FillTraceRequest, project_verified_fill

    _, enriched_path, _ = saved_execution_reports
    report = SavedReport.model_validate_json(enriched_path.read_bytes())
    scenario = next(
        row
        for row in report.scenarios
        if row.primary and row.hypothesis == "H1" and row.arm == "strategy"
    )
    evidence = scenario.execution_evidence
    (exit_,) = evidence.exits
    sale = next(a for a in evidence.attempts if a.intent.client_order_id == exit_.exit_order_id)
    assert sale.fill_id is not None
    evidence.attempts = [a for a in evidence.attempts if a.intent.available_at < exit_.at]
    evidence.attempts.append(
        sale.model_copy(
            update={"observation": None, "fill_id": None, "status": "execution_bar_unavailable"}
        )
    )
    evidence.fills = [fill for fill in evidence.fills if fill.available_at < sale.checked_at]
    scenario.events = [event for event in scenario.events if event.at <= exit_.at]
    failed = SavedEvent(at=sale.checked_at, reason="exit_unfilled")
    unresolved = SavedEvent(at=sale.checked_at, reason="unresolved_position")
    scenario.halted = scenario.unresolved_position = True
    day = sale.intent.session_date
    hours = {day: _session_times(day)}
    bars = {
        day: {
            row.bar.end: row
            for row in load_approved_replay_inputs("exploration").session_bars(day)
            if row.bar is not None and row.bar.end != sale.checked_at
        }
    }

    prior = scenario.events[:]
    scenario.events = [*prior, failed, unresolved]
    sources = EntrySources()
    frames = {
        cutoff: EntryExplanation(sources)
        for cutoff in (exit_.at, sale.checked_at, sale.checked_at + timedelta(minutes=1))
    }
    exits, _, _, events = verify_decision_policy(scenario, hours, bars, explanations=frames)
    assert (exits, events) == (1, len(scenario.events))
    first, failure, after = (frame.result for frame in frames.values())
    assert first["reason"] == "order_pending" and "terminal_reason" not in first
    assert failure["reason"] == "exit_unfilled"
    assert after == {
        "reason": "replay_ended_before_cutoff",
        "stopped_at_utc": sale.checked_at.isoformat(),
        "terminal_reason": "exit_unfilled",
    }

    evidence.rejections = [check for check in evidence.rejections if check.at < exit_.at]
    (buy,) = evidence.fills
    intent = next(a.intent for a in evidence.attempts if a.fill_id == buy.fill_id)
    scenario.fills = [replay_fill_row(intent, buy)]
    scenario.buy_fills, scenario.sell_fills = 1, 0
    scenario.closed_position_seconds = 0
    scenario.regulatory_fees = buy.fees
    scenario.net_change_usd = scenario.net_change_after_fixed_window_data_cost_usd = None
    args = (
        scenario,
        report.spread_bps,
        report.infrastructure_sensitivity_usd,
        report.entry_observations,
    )
    _verify_scenario(*args, verify_sizing=True)
    scenario.halted = False
    with pytest.raises(ValueError, match="unresolved exposure must be halted"):
        _verify_scenario(*args, verify_sizing=True)
    scenario.halted = True
    query = FillTraceRequest(fill_id=buy.fill_id, as_of=sale.checked_at)
    traces = project_verified_fill(report, report.entry_observations, query)["scenarios"]
    projected = next(row for row in traces if row["scenario"] == list(scenario.identity()))
    assert projected["exit"]["execution"]["result"]["status"] == "execution_bar_unavailable"
    assert projected["exit"]["execution"]["fill"] is None
    scenario.net_change_usd = Decimal(0)
    with pytest.raises(ValueError, match="net_change_usd disagrees with the fill ledger"):
        _verify_scenario(*args, verify_sizing=True)

    for suffix in ([failed], [unresolved], [unresolved, failed]):
        scenario.events = [*prior, *suffix]
        with pytest.raises(ValueError, match="saved event stream disagrees"):
            verify_decision_policy(scenario, hours, bars)


def test_saved_wash_sale_flags_use_approved_fills_and_observation_cutoffs(
    saved_execution_reports, monkeypatch, capsys
):
    _, enriched_path, _ = saved_execution_reports
    report = json.loads(enriched_path.read_bytes())
    row = next(
        row
        for row in report["scenarios"]
        if row["primary"]
        and row["hypothesis"] == "H1"
        and row["arm"] == "strategy"
        and not row["profit_stop"]
    )
    buy, sale = row["execution_evidence"]["fills"]
    available = datetime.fromisoformat(sale["available_at"])
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"

    def verify(as_of, *flags):
        monkeypatch.setattr(
            sys,
            "argv",
            [
                str(command),
                "exploration",
                "--verify-evidence",
                str(enriched_path),
                "--wash-sale-as-of",
                as_of.isoformat(),
                *flags,
            ],
        )
        runpy.run_path(str(command), run_name="__main__")
        receipt = json.loads(capsys.readouterr().out)
        screen = receipt["source_verification"]["wash_sale_flags"]
        return next(s for s in screen["scenarios"] if s["scenario"] == ["H1", "strategy", False, 5])

    with pytest.raises(SystemExit) as failure:
        verify(available)
    assert failure.value.code == 2
    assert "--wash-sale-as-of requires --verify-sources" in capsys.readouterr().err
    with pytest.raises(SystemExit) as failure:
        verify(available.replace(tzinfo=None), "--verify-sources")
    assert failure.value.code == 2
    assert "timezone-aware timestamp required" in capsys.readouterr().err

    previous = verify(available - timedelta(microseconds=1), "--verify-sources")
    assert previous["simulated_loss_sales"] == []
    result = verify(available, "--verify-sources")
    (loss,) = result["simulated_loss_sales"]
    assert loss["sale_fill_id"] == sale["fill_id"]
    assert loss["sold_purchase_fill_id"] == buy["fill_id"]
    assert loss["simulated_history_status"] == "window_open"
    assert loss["purchases_to_review"] == []
    closed = verify(available + timedelta(days=31), "--verify-sources")
    assert closed["completed_simulated_history_through_et"] == sale["session_date"]
    assert closed["simulated_loss_sales"][0]["simulated_history_status"] == "history_unverified"


def test_fill_trace_projects_both_legs_only_after_their_clocks(
    saved_execution_reports, monkeypatch, capsys
):
    _, enriched_path, _ = saved_execution_reports
    report = json.loads(enriched_path.read_bytes())
    evidence = next(
        row["execution_evidence"]
        for row in report["scenarios"]
        if row["hypothesis"] == "H1"
        and row["arm"] == "strategy"
        and not row["profit_stop"]
        and row["primary"]
    )
    buy, sell = evidence["fills"]
    (stop,) = evidence["exits"]
    buy_at = datetime.fromisoformat(buy["available_at"])
    stop_at = datetime.fromisoformat(stop["at"])
    sell_at = datetime.fromisoformat(sell["available_at"])
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"

    def verify(fill_id, as_of, *, verify_sources=True, output_format="json"):
        args = [str(command), "exploration", "--verify-evidence", str(enriched_path)]
        if verify_sources:
            args.append("--verify-sources")
        args.extend(
            [
                "--trace-fill-id",
                fill_id,
                "--trace-fill-as-of",
                as_of.isoformat(),
                "--format",
                output_format,
            ]
        )
        monkeypatch.setattr(sys, "argv", args)
        runpy.run_path(str(command), run_name="__main__")
        output = capsys.readouterr().out
        if output_format == "html":
            return output
        return json.loads(output)["source_verification"]["fill_trace"]

    def primary(trace):
        return next(
            row for row in trace["scenarios"] if row["scenario"] == ["H1", "strategy", False, 5]
        )

    with pytest.raises(SystemExit) as failure:
        verify(buy["fill_id"], buy_at, verify_sources=False)
    assert failure.value.code == 2
    assert "fill trace requires --verify-sources" in capsys.readouterr().err

    before_buy = verify(buy["fill_id"], buy_at - timedelta(microseconds=1))
    assert before_buy["status"] == "fill_unavailable" and before_buy["scenarios"] == []
    assert before_buy["entry_observations"] == {}
    entry = verify(buy["fill_id"], buy_at)
    assert len(entry["scenarios"]) > 1
    assert primary(entry)["entry"]["execution"]["fill"]["fill_id"] == buy["fill_id"]
    assert primary(entry)["exit"] is None
    refs = primary(entry)["entry"]["inputs"]["observation_ids"]
    assert all(
        entry["entry_observations"][ref] == report["entry_observations"][ref] for ref in refs
    )

    pending = primary(verify(buy["fill_id"], stop_at))["exit"]
    assert datetime.fromisoformat(pending["decision"]["at"]) == stop_at
    assert pending["decision"] == {**stop, "at": pending["decision"]["at"]}
    assert pending["execution"]["intent"]["client_order_id"] == stop["exit_order_id"]
    assert pending["execution"]["result"] is None
    assert pending["execution"]["fill"] is None

    before_sale = verify(sell["fill_id"], sell_at - timedelta(microseconds=1))
    assert before_sale["status"] == "fill_unavailable"
    sale = primary(verify(sell["fill_id"], sell_at))
    assert sale["entry"]["execution"]["fill"]["fill_id"] == buy["fill_id"]
    assert sale["exit"]["execution"]["result"]["status"] == "filled"
    assert sale["exit"]["execution"]["fill"]["fill_id"] == sell["fill_id"]

    html = verify(buy["fill_id"], stop_at, output_format="html")
    payload = json.loads(html.split('id="trace-data">', 1)[1].split("</script>", 1)[0])
    assert payload["trace"]["fill_id"] == buy["fill_id"]
    assert primary(payload["trace"])["exit"] == pending
    assert sell["fill_id"] not in html
    assert set(payload) == {
        "split",
        "report_sha256",
        "snapshot_manifest_sha256",
        "approval_sha256",
        "availability_basis",
        "primary_slippage_bps",
        "trace",
    }

    renderer = runpy.run_path(str(command))["fill_trace_html"]
    payload["trace"]["scenarios"][0]["entry"]["execution"]["intent"]["symbol"] = "</script>"
    rendered = renderer(
        {
            **payload,
            "source_verification": {
                "approval_sha256": payload["approval_sha256"],
                "availability_basis": payload["availability_basis"],
                "fill_trace": payload["trace"],
            },
        }
    )
    encoded = rendered.split('id="trace-data">', 1)[1].split("</script>", 1)[0]
    assert json.loads(encoded) == payload


def test_entry_html_shows_only_the_requested_verified_explanation(
    saved_execution_reports, monkeypatch, capsys
):
    _, saved, _ = saved_execution_reports
    raw = json.loads(saved.read_bytes())
    evidence = next(
        row["execution_evidence"]
        for row in raw["scenarios"]
        if row["hypothesis"] == "H1" and row["arm"] == "strategy" and row["primary"]
    )
    intent = evidence["attempts"][0]["intent"]
    decision_at = datetime.fromisoformat(intent["available_at"])
    cutoff = decision_at - timedelta(minutes=1)
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"
    query = [
        str(command),
        "exploration",
        "--verify-evidence",
        str(saved),
        "--verify-sources",
        "--explain-entry-at",
        cutoff.isoformat(),
    ]

    def run(args):
        monkeypatch.setattr(sys, "argv", args)
        runpy.run_path(str(command), run_name="__main__")
        return capsys.readouterr().out

    def payload_from(html):
        return json.loads(html.split('id="trace-data">', 1)[1].split("</script>", 1)[0])

    receipt = json.loads(run(query))
    html = run([*query, "--format", "html"])
    payload = payload_from(html)
    verification = receipt["source_verification"]
    assert payload["trace"] == verification["entry_explanations"]
    assert payload["report_sha256"] == receipt["report_sha256"]
    assert set(payload) == {
        "split",
        "report_sha256",
        "snapshot_manifest_sha256",
        "approval_sha256",
        "availability_basis",
        "primary_slippage_bps",
        "trace",
    }
    assert intent["client_order_id"] not in html
    assert {scenario["arm"] for scenario in payload["trace"]["scenarios"]} == {
        "cash",
        "strategy",
        "random",
        "buy_and_hold",
    }

    # A source string containing HTML must survive only as inert embedded JSON.
    observations = verification["entry_explanations"]["observations"]
    next(iter(observations.values()))["vendor_response_hash"] = "</script><b>source</b>"
    renderer = runpy.run_path(str(command))["entry_trace_html"]
    escaped = renderer(receipt)
    assert "<b>source</b>" not in escaped
    assert payload_from(escaped)["trace"] == verification["entry_explanations"]

    trace_args = [
        "--trace-fill-id",
        evidence["fills"][0]["fill_id"],
        "--trace-fill-as-of",
        decision_at.isoformat(),
    ]
    with pytest.raises(SystemExit) as failure:
        run([*query, *trace_args, "--format", "html"])
    assert failure.value.code == 2
    assert "requires exactly one fill trace or entry explanation" in capsys.readouterr().err


def test_entry_range_verifies_once_and_keeps_each_cutoff_independent(
    saved_execution_reports, monkeypatch, capsys
):
    from tradingbuddy.evaluation import observation_digest
    from tradingbuddy.research import replay_evidence

    _, saved, _ = saved_execution_reports
    raw = saved.read_bytes()
    report = replay_evidence.SavedReport.model_validate_json(raw)
    scenario = next(
        row for row in report.scenarios if row.identity() == ("H1", "strategy", False, 5)
    )
    intent = scenario.execution_evidence.attempts[0].intent
    cutoff = intent.available_at
    start, end = cutoff - timedelta(minutes=1), cutoff + timedelta(minutes=1)
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"
    args = [str(command), "exploration", "--verify-evidence", str(saved)]
    query = ["--explain-entry-between", start.isoformat(), end.isoformat()]

    monkeypatch.setattr(sys, "argv", [*args, *query])
    with pytest.raises(SystemExit) as failure:
        runpy.run_path(str(command), run_name="__main__")
    assert failure.value.code == 2
    assert "--explain-entry-between requires --verify-sources" in capsys.readouterr().err

    verified = []
    original = replay_evidence.verify_decision_policy

    def count(scenario, *args, **kwargs):
        verified.append(scenario.identity())
        return original(scenario, *args, **kwargs)

    monkeypatch.setattr(replay_evidence, "verify_decision_policy", count)
    monkeypatch.setattr(sys, "argv", [*args, *query, "--verify-sources", "--format", "html"])
    runpy.run_path(str(command), run_name="__main__")
    html = capsys.readouterr().out
    payload = json.loads(html.split('id="trace-data">', 1)[1].split("</script>", 1)[0])["trace"]
    assert verified == [row.identity() for row in report.scenarios]
    assert [frame["cutoff_at_utc"] for frame in payload["cutoffs"]] == [
        stamp.isoformat() for stamp in (start, cutoff, end)
    ]
    index = verified.index(scenario.identity())
    first, proposed, pending = (frame["decisions"][index] for frame in payload["cutoffs"])
    assert first["reason"] == "entry_rule_not_satisfied" and "order_id" not in first
    assert proposed["reason"] == "buy_proposed" and proposed["order_id"] == intent.client_order_id
    assert pending["reason"] == "order_pending" and pending["order_id"] == intent.client_order_id

    sources = payload["observations"]
    rules = payload["entry_rules"]
    references = []
    for frame in payload["cutoffs"]:
        when = datetime.fromisoformat(frame["cutoff_at_utc"])
        for row in frame["decisions"]:
            rule_id = row.get("entry_rule_id")
            ids = list(rules[rule_id]["observation_ids"]) if rule_id else []
            if rule_id:
                references.append(rule_id)
                assert rule_id == observation_digest(rules[rule_id])
            if row.get("current_observation_id"):
                ids.append(row["current_observation_id"])
            assert all(datetime.fromisoformat(sources[key]["available_at"]) <= when for key in ids)
    assert set(references) == rules.keys() and len(references) > len(rules)

    single = replay_evidence.verify_execution_evidence(
        raw, split="exploration", verify_sources=True, explain_entry_at=cutoff
    )["source_verification"]["entry_explanations"]
    rule_id = proposed["entry_rule_id"]
    reconstructed = {**payload["scenarios"][index], **proposed, "entry_rule": rules[rule_id]}
    del reconstructed["entry_rule_id"]
    assert reconstructed == single["scenarios"][index]

    for bounds, message in (
        ((end, start), "within one New York session date"),
        ((start, end + timedelta(days=1)), "within one New York session date"),
        ((start, end + timedelta(seconds=1)), "completed regular-session minute cutoffs"),
        ((start, start + timedelta(hours=10)), "completed regular-session minute cutoff"),
    ):
        with pytest.raises(ValueError, match=message):
            replay_evidence.verify_execution_evidence(
                raw, split="exploration", verify_sources=True, explain_entry_between=bounds
            )


def test_wash_sale_screen_waits_for_replacement_and_full_simulated_window(saved_execution_reports):
    from tradingbuddy.data.calendar import schedule
    from tradingbuddy.research.replay_evidence import SavedReport
    from tradingbuddy.research.replay_wash_sale_evidence import replay_wash_sale_flags

    _, enriched_path, _ = saved_execution_reports
    report = SavedReport.model_validate_json(enriched_path.read_bytes())
    scenario = next(
        row for row in report.scenarios if row.identity() == ("H1", "strategy", False, 5)
    )
    evidence = scenario.execution_evidence
    original, sale = evidence.fills
    replacement = original.model_copy(
        update={
            "fill_id": "a" * 64,
            "broker_order_id": "replacement",
            "session_date": original.session_date + timedelta(days=3),
            "event_time": original.event_time + timedelta(days=3),
            "available_at": original.available_at + timedelta(days=3),
        }
    )
    attempt = next(row for row in evidence.attempts if row.fill_id == original.fill_id)
    intent = attempt.intent.model_copy(update={"client_order_id": replacement.broker_order_id})
    evidence.attempts.append(
        attempt.model_copy(update={"intent": intent, "fill_id": replacement.fill_id})
    )
    evidence.fills.append(replacement)
    calendar = schedule("2026-08-26", "2026-10-26")
    days = tuple(day.date() for day in calendar.index)
    scenario.sessions_processed = len(days)

    def loss_at(cutoff):
        (result,) = replay_wash_sale_flags([scenario], days, cutoff)["scenarios"]
        (loss,) = result["simulated_loss_sales"]
        return loss

    assert (
        loss_at(replacement.available_at - timedelta(microseconds=1))["purchases_to_review"] == []
    )
    at_replacement = loss_at(replacement.available_at)
    assert at_replacement["purchases_to_review"] == [
        {
            "purchase_fill_id": replacement.fill_id,
            "trade_date_et": "2026-09-28",
            "shares_to_review": int(original.quantity),
            "available_at_utc": replacement.available_at.isoformat(),
        }
    ]
    midnight = datetime(2026, 10, 26, 4, tzinfo=UTC)
    assert (
        loss_at(midnight - timedelta(microseconds=1))["simulated_history_status"] == "window_open"
    )
    assert loss_at(midnight)["simulated_history_status"] == "covered"


def test_saved_sizing_releases_sale_credits_at_the_next_exchange_session():
    from tradingbuddy.research.replay_evidence import SavedAttempt, SizingCheck, _check_sizing
    from tradingbuddy.strategies.mandate import sell_fee

    first = datetime(2026, 9, 25, 14, tzinfo=UTC)
    price = Decimal(250)
    attempts, fills, checks = {}, [], []

    def post(at, side):
        identity = f"{side}-{at.isoformat()}"
        start = at + timedelta(minutes=1)
        visible = start + timedelta(minutes=1)
        intent = OrderIntent(
            event_time=at,
            available_at=at,
            session_date=first.date(),
            client_order_id=identity,
            decision_id=identity,
            risk_id=identity,
            mode="replay",
            symbol="XLF",
            side=side,
            notional=None,
            quantity=1,
            order_type="market",
            price_constraint=price if side == "buy" else None,
            status="proposed",
            submission_deadline=start + timedelta(minutes=2),
        )
        fill = Fill(
            fill_id=sha256(identity.encode()).hexdigest(),
            broker_order_id=identity,
            symbol="XLF",
            event_time=start,
            available_at=visible,
            session_date=first.date(),
            quantity=1,
            price=price,
            fees=sell_fee(price, 1) if side == "sell" else 0,
            quote_at_decision=None,
            quote_at_submission=None,
            quote_at_fill=None,
            slippage=None,
            remaining_quantity=0,
        )
        attempts[identity] = SavedAttempt(
            intent=intent,
            execution_start=start,
            checked_at=visible,
            status="filled",
            observation=None,
            fill_id=fill.fill_id,
        )
        fills.append(fill)
        return visible

    for index in range(3):
        at = first + timedelta(minutes=5 * index)
        checks.append(SizingCheck(at, price, Decimal(249), 1))
        sale_available = post(post(at, "buy"), "sell")
    cap, stop = Decimal(260), Decimal(259)
    blocked = SizingCheck(sale_available, cap, stop, 0, "budget")
    monday = SizingCheck(first + timedelta(days=3), cap, stop, 1)
    _check_sizing([*checks, blocked, monday], fills, attempts)
    premature = SizingCheck(sale_available + timedelta(minutes=1), cap, stop, 1)
    with pytest.raises(ValueError, match="differs from its settled-cash sizing"):
        _check_sizing([*checks, blocked, premature], fills, attempts)


def test_challenger_export_reconstructs_the_first_hour_inputs(
    saved_execution_reports, tmp_path, monkeypatch, capsys
):
    command = Path(__file__).resolve().parents[1] / "scripts/evaluate_replay.py"
    directory = tmp_path / "trend"
    monkeypatch.setattr(
        sys,
        "argv",
        [
            str(command),
            "exploration",
            "--output",
            str(directory),
            "--trend-challenger",
            "--include-execution-evidence",
        ],
    )
    runpy.run_path(str(command), run_name="__main__")
    saved = directory / "replay.json"
    report = json.loads(saved.read_bytes())
    row = next(row for row in report["scenarios"] if row["arm"] == "strategy" and row["primary"])
    (entry,) = row["execution_evidence"]["entries"]
    assert len(entry["observation_ids"]) == 60
    monkeypatch.setattr(sys, "argv", [str(command), "exploration", "--verify-evidence", str(saved)])
    runpy.run_path(str(command), run_name="__main__")
    receipt = json.loads(capsys.readouterr().out)
    assert receipt["scenarios_verified"] == 12 and receipt["entries_verified"] >= 4


def test_evaluator_dispatches_full_matrix_from_bound_snapshot(tmp_path):
    from decimal import Decimal

    from tradingbuddy.evaluation import (
        evaluate_approved,
        infrastructure_sensitivity,
        load_approved_replay_inputs,
    )
    from tradingbuddy.reports import replay_markdown

    day = "2026-09-25"
    config, manifest = write_bound_exploration(tmp_path, session_frame(day), day)
    report = evaluate_approved("exploration", config_dir=config, data_dir=tmp_path)
    assert len(report["scenarios"]) == 32
    assert sum(row["primary"] for row in report["scenarios"]) == 8
    assert report["infrastructure_sensitivity_usd"] == "3.30"
    cash = next(row for row in report["scenarios"] if row["arm"] == "cash")
    assert Decimal(cash["net_change_after_fixed_window_data_cost_usd"]) == Decimal("-3.30")
    assert "5 (primary)" in replay_markdown(report)
    from datetime import date

    assert infrastructure_sensitivity(date(2024, 2, 1), date(2024, 3, 1)) == Decimal("102.19")
    manifest.write_text(manifest.read_text() + "\n")
    with pytest.raises(ValueError, match="manifest does not match"):
        evaluate_approved("exploration", config_dir=config, data_dir=tmp_path)
    manifest.unlink()
    manifest.symlink_to(tmp_path / "holdout" / "manifest.json")
    with pytest.raises(RestrictedDataError, match="Restricted dataset path"):
        load_approved_replay_inputs("exploration", config_dir=config, data_dir=tmp_path)
