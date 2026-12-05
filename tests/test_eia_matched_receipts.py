import importlib
import json
from datetime import date
from pathlib import Path

import pandas as pd
import pytest


@pytest.fixture
def matched(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_eia_matched_receipts")


def test_market_reader_leaves_unfinished_capture_bytes_out_of_audit(matched, tmp_path):
    plan = matched.market.plan()
    day = date(2026, 12, 9)
    slot = plan[day]
    end = pd.Timestamp(slot["end_utc"])
    manifest = tmp_path / "manifest.json"
    manifest.write_text(
        json.dumps(
            {
                "started_at": slot["launch_utc"],
                "finished_at": (end + pd.Timedelta(seconds=47)).isoformat(),
            }
        )
    )
    report, evidence = matched.market.verify(
        tmp_path.resolve(), slot, captured_by=end + pd.Timedelta(seconds=46)
    )
    assert report["status"] == "capture_pending"
    assert evidence is None
    result = matched.audit(tmp_path.resolve(), end - pd.Timedelta(minutes=1), release_date=day)
    assert result["pair_status_counts"] == {"pending": 1}
    assert result["pairs"][0]["market_archives"]["release"]["status"] == "pending"


def test_matching_uses_the_exact_publisher_offset_on_the_comparison_day(matched):
    plan = matched.market.plan()
    slots = {"comparison": plan[date(2026, 12, 8)], "release": plan[date(2026, 12, 9)]}
    offset = pd.Timedelta(seconds=64, microseconds=3)
    span = pd.Timedelta(minutes=1)
    captures = {}
    for role, slot in slots.items():
        start, end, mark = (
            pd.Timestamp(slot[f"{field}_utc"]) for field in ("start", "end", "mark")
        )
        cutoff = mark + offset
        frames = []
        for symbol in ("XLE", "SPY"):
            for minute in (start, mark):
                receipt = minute + span
                if (role, symbol, minute) == ("comparison", "SPY", mark):
                    receipt = cutoff + pd.Timedelta(microseconds=1)
                bar = {
                    "T": "b",
                    "S": symbol,
                    "t": minute.isoformat(),
                    "o": 50,
                    "h": 51,
                    "l": 49,
                    "c": 50,
                    "v": 50,
                }
                frames.append((receipt, json.dumps([bar])))
            quote = {
                "T": "q",
                "S": symbol,
                "bx": "V",
                "ax": "V",
                "bp": 50,
                "ap": 50.01,
                "bs": 100,
                "as": 100,
                "t": (cutoff - pd.Timedelta(seconds=1)).isoformat(),
            }
            frames.append((cutoff, json.dumps([quote])))
        frames.sort(key=lambda frame: frame[0])
        captures[role] = matched.market.market_from_frames(
            frames, date.fromisoformat(slot["session_date_et"]), start, end, include_bars=True
        )
    release_cutoff = pd.Timestamp(slots["release"]["mark_utc"]) + offset
    report = matched.paired_checkpoint(captures, slots, release_cutoff)
    assert report["receipt_offset_ns"] == offset.value
    comparison = report["observations"]["comparison"]
    assert comparison["cutoff_utc"] == "2026-12-08T15:31:04.000003+00:00"
    assert comparison["quotes"]["SPY"]["first_receipt_at_utc"] == comparison["cutoff_utc"]
    assert report["status"] == "incomplete_observed_inputs"
    assert report["gaps"] == [
        {
            "role": "comparison",
            "symbol": "SPY",
            "input": "bar",
            "minute_start_utc": "2026-12-08T15:30:00+00:00",
            "status": "missing_initial",
        }
    ]
