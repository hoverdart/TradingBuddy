import importlib
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pandas as pd

from tradingbuddy.research.registration import publish


def test_natural_gas_market_archives_match_the_publisher_receipt_offset(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    observer = importlib.import_module("observe_eia_natural_gas_quotes")
    slots = observer.plan()
    assert slots["comparison"]["session_date_et"] == "2026-12-07"
    assert slots["release"]["end_utc"] == "2026-12-10T15:40:00+00:00"
    offset = timedelta(minutes=6, seconds=4)
    tick = timedelta(microseconds=1)
    publisher = {
        "archive_sha256": "eia-edition-proof",
        "available_at_utc": (observer.gas.MARK + offset).isoformat(),
    }
    monkeypatch.setattr(
        observer.gas, "replay", lambda *_: {"first_verified_within_slot": publisher}
    )

    for role, slot in slots.items():
        folder = tmp_path / observer.ARCHIVE / slot["session_date_et"]
        folder.mkdir(parents=True)
        started = pd.Timestamp(slot["launch_utc"])
        finished = pd.Timestamp(slot["end_utc"]) + observer.stream.GRACE
        anchor = pd.Timestamp(slot["mark_utc"]) + offset
        quote = {
            "T": "q",
            "S": "FCG",
            "bx": "V",
            "ax": "V",
            "bp": 30,
            "ap": 30.01,
            "bs": 100,
            "as": 100,
            "t": (anchor - 2 * tick).isoformat(),
        }
        handshake = [
            {"T": "success", "msg": "connected"},
            {"T": "success", "msg": "authenticated"},
            {"T": "subscription", "quotes": observer.SYMBOLS},
        ]
        frames = [
            *((started, frame) for frame in handshake),
            (anchor, quote),
            (anchor + tick, {**quote, "t": (anchor - tick).isoformat(), "ap": 30.02}),
        ]
        raw = "".join(
            json.dumps({"received_at": instant.isoformat(), "raw": json.dumps([frame])}) + "\n"
            for instant, frame in frames
        ).encode()
        (folder / "frames.jsonl").write_bytes(raw)
        publish(
            folder / "manifest.json",
            {
                "endpoint": observer.market.URL,
                "feed": "iex",
                "mode": "capture",
                "requested_quotes": observer.SYMBOLS,
                "session_date_et": slot["session_date_et"],
                "window_start_at": slot["start_utc"],
                "window_end_at": slot["end_utc"],
                "started_at": started.isoformat(),
                "finished_at": finished.isoformat(),
                "frames_sha256": sha256(raw).hexdigest(),
                "frame_count": len(frames),
                "websockets_version": "synthetic",
                "interruption": None,
            },
        )
        if role == "comparison":
            comparison_frames = folder / "frames.jsonl"

    cutoff = observer.gas.MARK + timedelta(minutes=11)
    report = observer.audit(tmp_path, slots, cutoff)
    match = report["publisher_matched"]
    assert match["status"] == "projected"
    assert match["publisher_archive_sha256"] == "eia-edition-proof"
    assert set(report["sessions"]["release"]["checkpoints"]) == {str(i) for i in range(11)}
    for role, windows in match["windows"].items():
        anchor = pd.Timestamp(slots[role]["mark_utc"]) + offset
        assert windows["0"]["cutoff_utc"] == anchor.isoformat()
        at_receipt = windows["0"]["quotes"]["FCG"]
        assert at_receipt["status"] == "two_sided_quote"
        assert at_receipt["first_receipt_at_utc"] == anchor.isoformat()
        assert at_receipt["receipt_visible_updates_in_preceding_minute"] == 1
        assert windows["0"]["quotes"]["SPY"]["status"] == "no_visible_quote"
        assert windows["1"]["quotes"]["FCG"]["status"] == "no_visible_quote"
        next_minute = report["sessions"][role]["checkpoints"]["7"]["quotes"]["FCG"]
        assert next_minute["first_receipt_at_utc"] == (anchor + tick).isoformat()

    comparison_frames.write_bytes(comparison_frames.read_bytes() + b"\n")
    damaged = observer.audit(tmp_path, slots, cutoff)
    assert damaged["sessions"]["comparison"]["status"] == "invalid_archive"
    assert damaged["publisher_matched"]["status"] == "missing_market_archive"
