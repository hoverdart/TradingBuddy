import json
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data import snapshots
from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.data.snapshots import fetch_snapshot, sha256, verify_snapshot, write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_forward_coverage as coverage  # noqa: E402
import report_forward_results as reporter  # noqa: E402


def test_report_withholds_result_files_before_the_registered_release(tmp_path):
    final_close = schedule(*reporter.WINDOW).close.iloc[-1]
    release = final_close + timedelta(minutes=20)
    result_dir = tmp_path / "data/v1-opening-structure-prospective"
    result_dir.mkdir(parents=True)
    (result_dir / "final-replay.json").write_text("unreadable before release")

    assert reporter.report(tmp_path, now=release - timedelta(microseconds=1)) == (
        "The primary forward replay is pending."
    )
    with pytest.raises(ValueError, match="forward window is still open"):
        reporter.report(tmp_path, now=release - timedelta(microseconds=1), require_complete=True)
    with pytest.raises(json.JSONDecodeError):
        reporter.report(tmp_path, now=release)


def test_report_checks_the_replayed_snapshots_and_preserves_first_publication(
    tmp_path, monkeypatch
):
    day = "2026-11-30"
    monkeypatch.setattr(reporter, "WINDOW", (day, day))
    monkeypatch.setattr(reporter, "FORWARD_SESSION_COUNT", 1)
    session = schedule(day, day).iloc[0]
    release = session.close + timedelta(minutes=20)
    retrieved = session.close + timedelta(minutes=10)

    class SnapshotClock(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return retrieved.astimezone(tz)

    class ReleaseClock(datetime):
        @classmethod
        def now(cls, tz=UTC):
            return release.astimezone(tz)

    class Provider:
        def __init__(self, volume):
            self.volume = volume

        def pages(self, kind, params):
            minutes = pd.date_range(session.open, session.close, freq="min", inclusive="left")
            rows = [
                {"t": stamp.isoformat(), "o": 50, "h": 50, "l": 50, "c": 50, "v": self.volume}
                for stamp in minutes
            ]
            payload = {kind: {params["symbols"]: rows}}
            yield Page(json.dumps(payload).encode(), payload, params, retrieved.isoformat())

    monkeypatch.setattr(snapshots, "datetime", SnapshotClock)
    monkeypatch.setattr(reporter, "datetime", ReleaseClock)

    def collect(symbol, volume):
        folder = tmp_path / reporter.BAR_ARCHIVE / day / symbol
        path = fetch_snapshot(
            Provider(volume), folder, "bars", bar_parameters(symbol, "sip", day, day)
        )
        checksum = verify_snapshot(path)["checksum"]
        return folder / "snapshot.json", {"path": str(path), "checksum": checksum}

    checksums = {}
    for symbol in reporter.SYMBOLS:
        marker, entry = collect(symbol, 1)
        write_json(marker, entry)
        checksums[symbol] = {day: entry["checksum"]}

    def result(name, payload):
        path = tmp_path / "data" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        write_json(path, payload)
        return path

    account = {
        "closed_trades": 0,
        "net": "0",
        "net_per_trade": None,
        "terminal": None,
        "events": [],
    }
    base = {
        "start": day,
        "end": day,
        "snapshot_checksums": checksums,
        "status": "insufficient_trades",
    }
    primary = result(
        "v1-opening-structure-prospective/final-replay.json",
        {
            **base,
            "arms": {"model": account, "cash": account, "always": account},
            "secondary_spy": {"account": account, "status": "insufficient_trades"},
        },
    )
    signed = result(
        "v1-opening-signed-volume-prospective/final-replay.json",
        {
            **base,
            "arms": {"model": account, "cash": account, "always": account},
            "primary_replay_sha256": sha256(primary),
        },
    )
    assert "Entry-cap sensitivity is pending." in reporter.report(tmp_path)
    with pytest.raises(ValueError, match="Entry-cap sensitivity is pending"):
        reporter.report(tmp_path, require_complete=True)

    cap_arm = {"at_mark": account, "net_delta": "0", "trade_count_delta": 0}
    cap = result(
        "v1-forward-entry-cap-sensitivity/result.json",
        {
            "primary_sha256": sha256(primary),
            "signed_sha256": sha256(signed),
            "arms": {"combined": cap_arm, "signed_volume": cap_arm},
        },
    )
    output = tmp_path / "forward-results.md"
    monkeypatch.setattr(
        sys, "argv", ["report_forward_results.py", "--root", str(tmp_path), "--output", str(output)]
    )
    reporter.main()
    original = output.read_bytes()
    published = output.stat()
    assert b"2/2 replay snapshots verified against provider responses (780 rows)" in original
    assert b"The frozen gate evaluates completed-session SIP replay." in original
    for artifact in (primary, signed, cap):
        assert sha256(artifact).encode() in original
    reporter.main()
    assert output.read_bytes() == original
    assert output.stat().st_ino == published.st_ino
    with pytest.raises(ValueError, match="Existing forward replay summary differs"):
        reporter.publish_report(output, "different summary")

    signed_bytes = signed.read_bytes()
    modified = json.loads(signed_bytes)
    modified["snapshot_checksums"]["XLF"][day] = "0" * 64
    signed.write_text(json.dumps(modified))
    with pytest.raises(ValueError, match="different primary result"):
        reporter.report(tmp_path)
    signed.write_bytes(signed_bytes)

    modified = json.loads(signed_bytes)
    modified["arms"]["always"]["net"] = "100"
    signed.write_text(json.dumps(modified))
    with pytest.raises(ValueError, match="different control accounts"):
        reporter.report(tmp_path)
    signed.write_bytes(signed_bytes)

    modified = json.loads(signed_bytes)
    modified["arms"]["model"].update(
        closed_trades=1, events=[{"date": "2000-01-01", "net": "1", "reason": "scheduled"}]
    )
    signed.write_text(json.dumps(modified))
    with pytest.raises(ValueError, match="closed trade falls outside the registered sessions"):
        reporter.report(tmp_path)
    signed.write_bytes(signed_bytes)

    modified = json.loads(signed_bytes)
    modified["arms"]["model"]["events"] = [{"date": day, "reason": "unresolved_exit"}]
    signed.write_text(json.dumps(modified))
    with pytest.raises(ValueError, match="unresolved exit disagrees with the event ledger"):
        reporter.report(tmp_path)
    signed.write_bytes(signed_bytes)

    primary_bytes = primary.read_bytes()
    modified = json.loads(primary_bytes)
    modified["status"] = "passed_frozen_forward_gate"
    primary.write_text(json.dumps(modified))
    with pytest.raises(ValueError, match="Combined opening model verdict.*insufficient_trades"):
        reporter.report(tmp_path, require_complete=True)
    primary.write_bytes(primary_bytes)

    marker, replacement = collect("XLF", 2)
    marker.write_text(json.dumps(replacement))
    assert coverage.check(tmp_path, release) == 0
    signed.write_text("malformed and still withheld")
    diagnostic = reporter.report(tmp_path)
    assert "1/2 replay snapshots verified against provider responses" in diagnostic
    assert f"{day} XLF snapshot checksum differs from the one used by replay" in diagnostic
    assert "Forward replay summary withheld" in diagnostic
    assert "Combined opening model" not in diagnostic
    with pytest.raises(ValueError, match="bar archive could not be verified"):
        reporter.report(tmp_path, require_complete=True)
    blocked_output = tmp_path / "blocked-results.md"
    monkeypatch.setattr(sys, "argv", [*sys.argv[:-1], str(blocked_output)])
    with pytest.raises(SystemExit) as error:
        reporter.main()
    assert error.value.code == 2 and not blocked_output.exists()
    assert output.read_bytes() == original


@pytest.mark.parametrize(
    ("account_changes", "control_per_trade", "combined_net", "status"),
    [
        ({}, "0.5", None, "passed_frozen_forward_gate"),
        ({"terminal": "unresolved_exit", "closed_trades": 1}, None, None, "risk_failed"),
        ({"closed_trades": 19}, "0.5", None, "insufficient_trades"),
        ({}, None, None, "insufficient_trades"),
        ({"net": "0"}, "0.5", None, "failed_profitability_or_control_gate"),
        ({}, "1", None, "failed_profitability_or_control_gate"),
        ({}, "0.5", "19.99", "met_challenger_gate"),
        ({}, "0.5", "20", "failed_incremental_net_gate"),
    ],
)
def test_report_verifies_registered_gate(account_changes, control_per_trade, combined_net, status):
    account = {"terminal": None, "closed_trades": 20, "net": "20", "net_per_trade": "1"}
    account.update(account_changes)
    control = {"net_per_trade": control_per_trade}
    combined = {"net": combined_net} if combined_net is not None else None
    success = "met_challenger_gate" if combined is not None else "passed_frozen_forward_gate"
    reporter.verify_gate("Fixture", status, account, control, success, combined=combined)
    with pytest.raises(ValueError, match=f"expected {status}"):
        reporter.verify_gate("Fixture", "incorrect", account, control, success, combined=combined)
