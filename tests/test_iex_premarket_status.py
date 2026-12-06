import asyncio
import importlib
import json
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest


@pytest.mark.parametrize("scenario", ["initial_status", "silent", "disconnected"])
def test_premarket_capture_requires_received_status_and_continuity(tmp_path, monkeypatch, scenario):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    observer = importlib.import_module("probe_iex_premarket_status")
    provider = importlib.import_module("probe_alpaca_stream")
    session = date(2026, 12, 11)
    start, end = observer.observation_window(session)
    assert start.isoformat() == "2026-12-11T12:20:00+00:00"
    assert end.isoformat() == "2026-12-11T13:05:00+00:00"
    tick = timedelta(microseconds=1)

    class Clock(datetime):
        current = start

        @classmethod
        def now(cls, _):
            return cls.current

    def status(code, at):
        return {"T": "s", "S": "XLF", "z": "B", "sc": code, "t": at.isoformat()}

    subscription = {"T": "subscription", **provider.requested_channels(False, True)}
    sequence = [
        (start, [{"T": "success", "msg": "connected"}]),
        (start + tick, [{"T": "success", "msg": "authenticated"}]),
        (start + 2 * tick, [subscription]),
        (end - timedelta(minutes=6), [{"T": "b", "S": "XLF"}]),
    ]
    if scenario != "silent":
        trading = end - timedelta(minutes=5)
        sequence.append((trading + tick, [status("3", trading)]))
    if scenario != "disconnected":
        sequence.append((end + tick, [status("2", end)]))

    class Stream:
        async def __aenter__(self):
            self.frames = iter(sequence)
            return self

        async def __aexit__(self, *_):
            pass

        async def send(self, _):
            pass

        async def recv(self):
            message = next(self.frames, None)
            if message is None:
                raise OSError("simulated disconnect")
            Clock.current, rows = message
            return json.dumps(rows)

    monkeypatch.setattr(provider, "datetime", Clock)
    monkeypatch.setattr(observer, "now_utc", lambda: Clock.current)
    monkeypatch.setattr(observer, "websocket", Stream)
    asyncio.run(
        observer.capture(
            tmp_path, session, start, end, observer.Credentials("key", "secret"), preflight=False
        )
    )
    assert observer.audit(tmp_path, Clock.current - tick) == {"status": "capture_not_yet_available"}
    report = observer.audit(tmp_path, Clock.current)
    assert report["subscription_acknowledged"]
    assert report["status"] == ("capture_incomplete" if scenario == "disconnected" else "observed")
    assert (
        report["symbols"]["XLF"]["state"]
        == {
            "initial_status": "resumed",
            "silent": "exchange_status_unverified",
            "disconnected": "capture_incomplete",
        }[scenario]
    )
    assert report["symbols"]["XLF"]["status_codes"] == ({} if scenario == "silent" else {"3": 1})
    assert report["symbols"]["SPY"]["status_codes"] == {}
    assert report["purpose"] == "premarket_status_on_this_subscription_only"

    publication = importlib.import_module("opening_receipt_publication")
    folder = tmp_path / observer.ARCHIVE / session.isoformat() / "attempt"
    folder.mkdir(parents=True)
    for name in ("manifest.json", "status-frames.jsonl"):
        (folder / name).write_bytes((tmp_path / name).read_bytes())
    published = Clock.current + tick
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    observer.publish_timed_report(folder / "status-observation.json", report)
    assert observer.view(tmp_path, session, published - tick, published)["status"] == "not_observed"
    late = observer.view(tmp_path, session, published, published - tick)
    assert late["status"] == "published_after_cutoff" and "symbols" not in late
    on_time = observer.view(tmp_path, session, published, published)
    assert on_time["symbols"] == report["symbols"]

    path = tmp_path / "status-frames.jsonl"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="frame digest"):
        observer.audit(tmp_path, Clock.current)
