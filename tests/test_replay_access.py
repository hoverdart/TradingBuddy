from datetime import timedelta

import pandas as pd
import pytest

from tradingbuddy.data.access import RestrictedDataError
from tradingbuddy.data.approved_replay import load_replay_session
from tradingbuddy.data.calendar import expected_minutes


def session_frame():
    starts = expected_minutes("2026-09-25", "2026-09-25")
    return pd.DataFrame(
        {
            "event_time": starts,
            "bar_start": starts,
            "bar_end": starts + pd.Timedelta(minutes=1),
            "available_at": starts + pd.Timedelta(minutes=1),
            "session_date": "2026-09-25",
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


def test_approved_replay_only_exposes_completed_bars(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    snapshot.mkdir(parents=True)
    frame = session_frame()
    monkeypatch.setattr(
        "tradingbuddy.data.replay.verify_snapshot",
        lambda _: {"symbol": "TEST", "feed": "iex", "adjustment": "raw"},
    )
    monkeypatch.setattr("tradingbuddy.data.replay.load_analysis", lambda _: frame)
    clock = load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")
    first = frame.event_time.iloc[0].to_pydatetime()
    assert clock.visible_bars(first) == ()
    assert len(clock.visible_bars(first + timedelta(minutes=1))) == 1

    monkeypatch.setattr("tradingbuddy.data.replay.load_analysis", lambda _: frame.iloc[1:])
    with pytest.raises(ValueError, match="missing or invalid"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


def test_replay_rejects_holdout_before_read(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "holdout" / "bars-TEST"
    snapshot.mkdir(parents=True)

    def unexpected(_):
        pytest.fail("holdout was read")

    monkeypatch.setattr("tradingbuddy.data.replay.verify_snapshot", unexpected)
    with pytest.raises(ValueError, match="Restricted"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


def test_replay_rejects_manifest_symlink_into_holdout(tmp_path, monkeypatch):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    snapshot.mkdir(parents=True)
    (snapshot / "manifest.json").symlink_to(tmp_path / "holdout" / "manifest.json")

    def unexpected(*args, **kwargs):
        pytest.fail("holdout manifest was opened")

    monkeypatch.setattr(type(snapshot), "read_text", unexpected)
    with pytest.raises(RestrictedDataError, match="Restricted dataset path"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


@pytest.mark.parametrize("change", ["late_assumption", "explicit_receipt", "mismatched_bar_start"])
def test_replay_rejects_inconsistent_historical_clock_before_exposing_bars(
    tmp_path, monkeypatch, change
):
    snapshot = tmp_path / "approved" / "exploration" / "bars-TEST"
    snapshot.mkdir(parents=True)
    frame = session_frame()
    if change == "late_assumption":
        frame.loc[0, "available_at"] += pd.Timedelta(microseconds=1)
    elif change == "explicit_receipt":
        frame.loc[0, "received_time"] = frame.loc[0, "available_at"]
    else:
        fields = ["bar_start", "bar_end", "available_at"]
        frame.loc[[0, 1], fields] = frame.loc[[1, 0], fields].set_axis([0, 1])

    monkeypatch.setattr(
        "tradingbuddy.data.replay.verify_snapshot",
        lambda _: {"symbol": "TEST", "feed": "iex", "adjustment": "raw"},
    )
    monkeypatch.setattr("tradingbuddy.data.replay.load_analysis", lambda _: frame)
    with pytest.raises(ValueError, match="historical bar-end|aligned one-minute"):
        load_replay_session(snapshot, symbol="TEST", feed="iex", session_date="2026-09-25")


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


def test_evaluator_dispatches_full_matrix_from_bound_snapshot(tmp_path):
    import json
    from decimal import Decimal

    import yaml

    from tradingbuddy.data.snapshots import sha256
    from tradingbuddy.evaluation import (
        evaluate_approved,
        infrastructure_sensitivity,
        load_approved_replay_inputs,
    )
    from tradingbuddy.reports import replay_markdown

    config = tmp_path / "configs"
    config.mkdir()
    snapshot = tmp_path / "approved" / "exploration" / "XLF-sip-raw"
    page = snapshot / "normalized" / "bars.parquet"
    page.parent.mkdir(parents=True)
    frame = session_frame().assign(symbol="XLF", feed="sip")
    frame.to_parquet(page, index=False)
    from hashlib import sha256 as digest

    day = "2026-09-25"
    checksums = {"normalized/bars.parquet": sha256(page)}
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
                "checksums": checksums,
                "checksum": digest(json.dumps(checksums, sort_keys=True).encode()).hexdigest(),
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
        "experiment_sha256": sha256(config / "experiment_v0.yaml"),
        "risk_sha256": sha256(config / "risk_v0.yaml"),
        "snapshot_manifests": {"exploration": sha256(manifest)},
    }
    (config / "replay_approval_v1.yaml").write_text(yaml.safe_dump(approval))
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
