import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_employment_quote_window as quotes  # noqa: E402
import observe_employment_iex_quotes as stream  # noqa: E402


def test_employment_reference_skips_the_thanksgiving_early_close(tmp_path):
    assert quotes.reference_session() == date(2026, 11, 20)
    mark = quotes.anchor(quotes.RELEASE)
    assert mark.isoformat() == "2026-12-04T13:30:00+00:00"
    before_historical_receipt = mark + quotes.WINDOW + quotes.HISTORICAL_DELAY
    with pytest.raises(ValueError, match="still pending"):
        quotes.audit(tmp_path, before_historical_receipt - timedelta(microseconds=1), fetch=True)
    assert not list(tmp_path.iterdir())


def test_exact_release_quote_counts_after_and_excludes_the_final_boundary():
    mark = quotes.anchor(quotes.RELEASE)
    start, end = mark - quotes.WINDOW, mark + quotes.WINDOW
    unlocked = {"bp": 100, "ap": 101, "as": 2, "bs": 3}
    locked = {**unlocked, "ap": 100}
    one_sided = {**unlocked, "bs": 0}
    rows = [(start, unlocked), (mark, locked), (mark, one_sided), (end, unlocked)]

    result = quotes.summarize(rows, start, mark, end)
    assert result["before"] == {
        "quote_updates": 1,
        "two_sided_updates": 1,
        "median_spread_bps": 99.502488,
    }
    assert result["after"] == {
        "quote_updates": 2,
        "two_sided_updates": 1,
        "median_spread_bps": 0,
    }
    assert result["at_end_excluded"] == 1
    assert quotes.summarize([], start, mark, end)["before"]["median_spread_bps"] is None


def test_stream_replay_keeps_late_quotes_out_of_each_original_receipt_window(tmp_path):
    mark = quotes.anchor(quotes.RELEASE)
    start, end = mark - quotes.WINDOW, mark + quotes.WINDOW
    started, finished = start - timedelta(seconds=5), end + stream.GRACE
    hello = [
        (started, {"T": "success", "msg": "connected"}),
        (started, {"T": "success", "msg": "authenticated"}),
        (started, {"T": "subscription", "quotes": list(quotes.SYMBOLS)}),
    ]
    example = {"T": "q", "S": "XLF", "bp": 100, "ap": 101, "bs": 3, "as": 2}
    late = timedelta(microseconds=1)
    events = [
        (mark, {**example, "t": start.isoformat()}),
        (mark + late, {**example, "t": (mark - late).isoformat()}),
        (end, {**example, "t": mark.isoformat()}),
        (end + late, {**example, "t": (end - late).isoformat()}),
    ]

    def archive(rows, failure=None):
        raw = "".join(
            json.dumps({"received_at": receipt.isoformat(), "raw": json.dumps([message])}) + "\n"
            for receipt, message in rows
        ).encode()
        (tmp_path / "frames.jsonl").write_bytes(raw)
        (tmp_path / "manifest.json").write_text(
            json.dumps(
                {
                    "endpoint": stream.URL,
                    "feed": "iex",
                    "requested_quotes": quotes.SYMBOLS,
                    "session_date_et": quotes.RELEASE.isoformat(),
                    "mode": "capture",
                    "started_at": started.isoformat(),
                    "finished_at": finished.isoformat(),
                    "interruption": failure,
                    "frames_sha256": sha256(raw).hexdigest(),
                }
            )
        )

    archive([*hello, *events])
    report = stream.verify(tmp_path)
    assert report["transport_complete"]
    assert report["symbols"]["SPY"]["received_by_window_end"]["before"]["quote_updates"] == 0
    xlf = report["symbols"]["XLF"]
    assert xlf["event_window"]["before"]["quote_updates"] == 2
    assert xlf["event_window"]["after"]["quote_updates"] == 2
    assert xlf["received_by_window_end"]["before"]["quote_updates"] == 1
    assert xlf["received_by_window_end"]["after"]["quote_updates"] == 1

    archive([*hello, *events, (finished, {"T": "error", "code": 407})], "Alpaca stream error 407")
    lost = stream.verify(tmp_path)
    assert not lost["transport_complete"]
    assert lost["symbols"] == report["symbols"]
    (tmp_path / "frames.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="provenance disagrees"):
        stream.verify(tmp_path)
