import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from tradingbuddy.data.snapshots import sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import probe_delayed_sip_trades as probe  # noqa: E402


def opening_fixture(tmp_path, *, interruption=None):
    session = date(2026, 12, 4)
    opened = probe.opening_time(session)
    delayed_open = opened + probe.DELAY
    cutoff = delayed_open + probe.OPENING_LENGTH
    deadline = cutoff + probe.CAPTURE_GRACE
    raw_frames = [
        (
            delayed_open + timedelta(microseconds=200),
            {"T": "t", "S": "SPY", "t": opened.isoformat()},
        ),
        (
            cutoff + timedelta(microseconds=200),
            {"T": "t", "S": "XLF", "t": (opened + probe.MINUTE).isoformat()},
        ),
        (
            cutoff + timedelta(seconds=1),
            {"T": "c", "S": "SPY", "t": (opened + probe.OPENING_LENGTH).isoformat()},
        ),
    ]
    frames = tmp_path / "frames.jsonl"
    frames.write_text(
        "".join(
            json.dumps(
                {"received_at": received.isoformat(), "raw": json.dumps([{**message, "z": "B"}])}
            )
            + "\n"
            for received, message in raw_frames
        )
    )
    manifest = {
        "provider": probe.URL,
        "feed": probe.FEED,
        "session_date_et": session.isoformat(),
        "started_at": (delayed_open - probe.MINUTE).isoformat(),
        "finished_at": deadline.isoformat(),
        "subscription": {
            "received_at": (delayed_open - timedelta(seconds=40)).isoformat(),
            "raw": json.dumps([{"T": "subscription", "trades": ["SPY", "XLF"]}]),
        },
        "interruption": interruption,
        "frames_sha256": sha256(frames),
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return tmp_path


def test_delayed_cutoff_uses_receipt_time_and_reports_revision_arrivals(tmp_path):
    report = probe.verify(opening_fixture(tmp_path))
    assert report["status"] == "verified_capture"
    assert report["opening_trade_messages"] == {"SPY": 1, "XLF": 1}
    assert report["opening_trade_messages_by_delayed_cutoff"] == {"SPY": 1, "XLF": 0}
    assert report["captured_message_counts"] == {"t": 2, "c": 1, "x": 0}
    assert report["tapes_observed"] == ["B"]
    assert report["acknowledged_channels"]["corrections"] is None


def test_capture_interruption_and_frame_damage_have_distinct_outcomes(tmp_path):
    report = probe.verify(opening_fixture(tmp_path, interruption="ConnectionClosedError"))
    assert report["blockers"] == ["capture_incomplete_or_interrupted"]
    frames = tmp_path / "frames.jsonl"
    frames.write_text(frames.read_text() + "\n")
    with pytest.raises(ValueError, match="frame checksum mismatch"):
        probe.verify(tmp_path)


def test_reference_receipt_counts_keep_a_late_fifth_minute_out_of_the_first_cutoff(tmp_path):
    opening_fixture(tmp_path)
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    opened = probe.opening_time(date.fromisoformat(manifest["session_date_et"]))
    first_event, first_cutoff = probe.reference_clocks(opened)[5]
    _, second_cutoff = probe.reference_clocks(opened)[10]
    frames = []
    for offset in range(10):
        stamp = opened + offset * probe.MINUTE + timedelta(seconds=2)
        for symbol in probe.SYMBOLS:
            received = stamp + probe.DELAY
            if offset == 4 and symbol == "XLF":
                received = first_cutoff + timedelta(microseconds=1)
            quote = {"T": "t", "S": symbol, "z": "B", "t": stamp.isoformat()}
            frames.append((received, quote))
    frame_path = tmp_path / "frames.jsonl"
    frame_path.write_text(
        "".join(
            json.dumps({"received_at": received.isoformat(), "raw": json.dumps([trade])}) + "\n"
            for received, trade in sorted(frames, key=lambda pair: pair[0])
        )
    )
    manifest_path.write_text(
        json.dumps(
            {
                **manifest,
                "opening_minutes": 10,
                "finished_at": (second_cutoff + probe.CAPTURE_GRACE).isoformat(),
                "frames_sha256": sha256(frame_path),
            }
        )
    )

    report = probe.verify(tmp_path)
    checkpoints = report["reference_receipt_checkpoints"]
    fifth = checkpoints["5"]["symbols"]["XLF"]
    tenth = checkpoints["10"]["symbols"]["XLF"]

    assert report["status"] == "verified_capture"
    assert fifth["trade_messages_received"] == 4
    assert fifth["missing_minute_starts_utc"] == [(first_event - probe.MINUTE).isoformat()]
    assert tenth == {"trade_messages_received": 10, "missing_minute_starts_utc": []}
    assert (
        probe.opening_archive_parent(tmp_path, date(2026, 12, 4)).parent.name == probe.ARCHIVE.name
    )
    assert (
        probe.opening_archive_parent(tmp_path, date(2026, 12, 4), 10).parent.name == "reference-10m"
    )
