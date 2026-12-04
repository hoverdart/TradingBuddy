import json
import sys
from datetime import date, timedelta
from pathlib import Path

from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.snapshots import sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import compare_delayed_sip_trades as comparison  # noqa: E402
import probe_delayed_sip_trades as probe  # noqa: E402


def message(at, identifier, price, *, symbol):
    return {
        "T": "t",
        "S": symbol,
        "t": at.isoformat(),
        "i": identifier,
        "x": "P",
        "z": "B",
        "p": price,
        "s": 100,
        "c": [" "],
    }


def test_reconciling_later_history_keeps_the_original_cutoff_distinct(tmp_path):
    session = date(2026, 12, 4)
    opened = probe.opening_time(session)
    delayed_open = opened + probe.DELAY
    cutoff = delayed_open + probe.OPENING_LENGTH
    deadline = cutoff + probe.CAPTURE_GRACE
    spy = message(opened, 1, 100, symbol="SPY")
    xlf = message(opened, 1, 48, symbol="XLF")
    revised = {
        "T": "c",
        "S": "SPY",
        "x": "P",
        "z": "B",
        "t": (opened + probe.OPENING_LENGTH).isoformat(),
        "oi": 1,
        "op": 100,
        "os": 100,
        "oc": [" "],
        "ci": 2,
        "cp": 98,
        "cs": 100,
        "cc": [" "],
    }
    frames = tmp_path / "frames.jsonl"
    frames.write_text(
        "".join(
            json.dumps({"received_at": at.isoformat(), "raw": json.dumps(batch)}) + "\n"
            for at, batch in (
                (delayed_open, [spy, xlf]),
                (cutoff + timedelta(seconds=1), [revised]),
            )
        )
    )
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "provider": probe.URL,
                "feed": probe.FEED,
                "session_date_et": session.isoformat(),
                "started_at": (delayed_open - probe.MINUTE).isoformat(),
                "finished_at": deadline.isoformat(),
                "subscription": {
                    "received_at": (delayed_open - timedelta(seconds=40)).isoformat(),
                    "raw": json.dumps([{"T": "subscription", "trades": ["SPY", "XLF"]}]),
                },
                "interruption": None,
                "frames_sha256": sha256(frames),
            }
        )
    )

    class HistoricalFixture:
        def pages(self, kind, request):
            assert kind == "trades" and request["feed"] == "sip"
            for token, rows, parameters in (
                ("more", {"SPY": [{**spy, "p": 98, "i": 2}]}, request),
                (None, {"XLF": [{**xlf, "p": 47}]}, {**request, "page_token": "more"}),
            ):
                payload = {"trades": rows, "next_page_token": token}
                yield Page(
                    json.dumps(payload).encode(),
                    payload,
                    parameters,
                    (deadline + probe.MINUTE).isoformat(),
                )

    report = comparison.compare(tmp_path, HistoricalFixture())
    earlier = report["checkpoints"]["delayed_cutoff"]["symbols"]
    later = report["checkpoints"]["capture_deadline"]["symbols"]
    assert earlier["SPY"]["stream_only"] == earlier["SPY"]["historical_only"] == 1
    assert later["SPY"]["exact_matches"] == 1
    assert earlier["XLF"] == later["XLF"]
    assert later["XLF"]["differences_by_field"] == {"price": 1}
    assert comparison.compare(tmp_path) == report
