import json
import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.data.snapshots import fetch_snapshot, sha256, verify_snapshot, write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import recover_forward_bar_gaps as recovery  # noqa: E402

DAY = "2026-11-30"


@pytest.mark.parametrize("second_has_gap", [False, True])
def test_partial_bar_refetch_is_separate_conservative_and_idempotent(tmp_path, second_has_gap):
    timing = schedule(DAY, DAY).iloc[0]
    stamps = pd.date_range(timing.open, timing.close, freq="min", inclusive="left")
    request = bar_parameters("XLF", "sip", DAY, DAY)
    due = timing.close + timedelta(minutes=20)

    class Client:
        def __init__(self, has_gap):
            self.has_gap = has_gap
            self.calls = []

        def pages(self, kind, params):
            self.calls.append((kind, params))
            rows = [
                {"t": time.isoformat(), "o": 50, "h": 51, "l": 49, "c": 50, "v": 1}
                for time in (stamps[:-1] if self.has_gap else stamps)
            ]
            body = {"bars": {"XLF": rows}}
            yield Page(json.dumps(body).encode(), body, params, timing.close.isoformat())

    original_path = tmp_path / recovery.ORIGINAL_ARCHIVE / DAY / "XLF"
    source = fetch_snapshot(Client(True), original_path, "bars", request)
    marker = original_path / "snapshot.json"
    write_json(
        marker,
        {
            "path": str(source.relative_to(tmp_path)),
            "checksum": verify_snapshot(source)["checksum"],
        },
    )
    original = marker.read_bytes(), sha256(source / "manifest.json")

    def never():
        pytest.fail("Unexpected provider request")

    assert recovery.run(tmp_path, due - timedelta(microseconds=1), never) == 0
    assert not (tmp_path / recovery.RETRIEVAL_ARCHIVE).exists()

    second = Client(second_has_gap)
    assert recovery.run(tmp_path, due, lambda: second) == int(second_has_gap)
    assert second.calls == [("bars", request)]
    (receipt,) = (tmp_path / recovery.RETRIEVAL_ARCHIVE).rglob("review.json")
    check = json.loads(receipt.read_bytes())
    assert check["original"]["coverage"]["present"] == 389
    assert check["retrieval"]["coverage"]["present"] == (389 if second_has_gap else 390)
    assert check["retrieval"]["snapshot"] != check["original"]["snapshot"]
    assert recovery.run(tmp_path, due, never) == int(second_has_gap)
    assert (marker.read_bytes(), sha256(source / "manifest.json")) == original
