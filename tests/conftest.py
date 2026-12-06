import json
from datetime import datetime, timedelta
from hashlib import sha256

import pytest

from buddycore.contracts import Bar, MarketObservation


@pytest.fixture
def observation():
    def make(start="2026-11-27T17:59:00+00:00", delay=0):
        begin = datetime.fromisoformat(start)
        end = begin + timedelta(minutes=1)
        return MarketObservation(
            event_time=begin,
            available_at=end + timedelta(seconds=delay),
            session_date=begin.astimezone(
                __import__("zoneinfo").ZoneInfo("America/New_York")
            ).date(),
            instrument_id="TEST",
            symbol="TEST",
            feed="synthetic",
            exchange_timestamp=begin,
            received_time=None,
            retrieval_time=end,
            availability_basis="historical_bar_end_assumption",
            vendor_response_hash="fixture",
            adjustment="raw",
            bar=Bar(start=begin, end=end, open=100, high=101, low=99, close=100, volume=1),
        )

    return make


@pytest.fixture(autouse=True)
def deny_real_network(monkeypatch):
    import requests

    def forbidden(*args, **kwargs):
        pytest.fail("Tests must not access the network; inject a synthetic transport")

    monkeypatch.setattr(requests.Session, "request", forbidden)


@pytest.fixture
def write_iex_capture():
    def write(attempt, slot, *, delayed_bar=False, final_bar=False):
        attempt.mkdir(parents=True, exist_ok=True)
        launch, start, finish = (
            datetime.fromisoformat(slot[key])
            for key in ("launch_utc", "start_utc", "capture_deadline_utc")
        )
        channels = ("quotes", "bars", "updatedBars")
        bar = {
            "T": "b",
            "S": slot["symbols"][0],
            "t": start.isoformat(),
            "o": 50,
            "h": 51,
            "l": 49,
            "c": 50,
            "v": 5,
        }
        first_close = start + timedelta(minutes=1)
        quote = {
            "T": "q",
            "S": slot["symbols"][0],
            "t": (first_close - timedelta(microseconds=1)).isoformat(),
            "bx": "V",
            "ax": "V",
            "bp": 50,
            "ap": 50.01,
            "bs": 100,
            "as": 100,
        }
        messages = [
            (launch, {"T": "success", "msg": "connected"}),
            (launch, {"T": "success", "msg": "authenticated"}),
            (launch, {"T": "subscription", **dict.fromkeys(channels, slot["symbols"])}),
            (first_close, quote),
            (first_close + timedelta(microseconds=int(delayed_bar)), bar),
        ]
        if final_bar:
            close = datetime.fromisoformat(slot["end_utc"])
            messages.extend(
                [
                    (close, {**quote, "t": close.isoformat()}),
                    (
                        close + timedelta(microseconds=1),
                        {**bar, "t": (close - timedelta(minutes=1)).isoformat()},
                    ),
                ]
            )
        frames = "".join(
            json.dumps({"received_at": clock.isoformat(), "raw": json.dumps([msg])}) + "\n"
            for clock, msg in messages
        ).encode()
        frame_path = attempt / "frames.jsonl"
        frame_path.write_bytes(frames)
        (attempt / "manifest.json").write_text(
            json.dumps(
                {
                    "mode": "capture",
                    "feed": "iex",
                    "endpoint": "wss://stream.data.alpaca.markets/v2/iex",
                    "session_date_et": slot["session_date_et"],
                    "started_at": slot["launch_utc"],
                    "finished_at": finish.isoformat(),
                    "window_start_at": slot["start_utc"],
                    "window_end_at": slot["end_utc"],
                    "capture_deadline_at": finish.isoformat(),
                    "websockets_version": "synthetic",
                    "requested_quotes": slot["symbols"],
                    "requested_bars": slot["symbols"],
                    "requested_updated_bars": slot["symbols"],
                    "frame_count": len(messages),
                    "frames_sha256": sha256(frames).hexdigest(),
                    "interruption": None,
                }
            )
        )
        return finish

    return write
