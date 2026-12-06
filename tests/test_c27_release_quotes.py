import importlib
import json
from datetime import timedelta
from pathlib import Path

import pytest

from tradingbuddy.data.alpaca_receipts import ReceiptPage


def test_c27_quote_windows_bind_receipts_and_keep_the_release_tick_after(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    quotes = importlib.import_module("audit_c27_release_quotes")
    day = "2025-11-05"
    mark = quotes.stamp(f"{day}T16:00:00+00:00")
    started = mark + timedelta(hours=1)
    source = {
        "scope": "c27_household_credit_release_context",
        "report_sha256": "fixture",
        "available_at_utc": (started - timedelta(seconds=1)).isoformat(),
        "editions": {
            "2025 Q3": {
                "release_date_et": day,
                "household_credit_scheduled_at_utc": mark.isoformat(),
            }
        },
    }
    binding = quotes.plan(source, "iex")
    assert binding["dates"][day] == {
        "scheduled_release_at_utc": f"{day}T16:00:00+00:00",
        "start_utc_inclusive": f"{day}T15:59:00+00:00",
        "end_utc_exclusive": f"{day}T16:01:00+00:00",
    }
    windows = {
        "XLF": [f"{day}T15:59:59.999999999Z", f"{day}T16:00:00Z"],
        "SPY": [f"{day}T16:00:00Z"],
    }

    class Client:
        def pages(self, kind, parameters):
            symbol = parameters["symbols"]
            assert kind == "quotes" and parameters["feed"] == "iex"
            assert parameters["end"] == f"{day}T16:00:59.999999999+00:00"
            receipt = started + timedelta(seconds=1 if symbol == "XLF" else 3)
            book = {"bx": "V", "ax": "V", "bp": 100, "ap": 101, "bs": 1, "as": 1}
            payload = {"quotes": {symbol: [{"t": at, **book} for at in windows[symbol]]}}
            yield ReceiptPage(
                json.dumps(payload).encode(),
                payload,
                parameters,
                (receipt + timedelta(seconds=1)).isoformat(),
                receipt.isoformat(),
            )

    archive = tmp_path.resolve()
    report = quotes.audit(archive, binding, started, Client())
    assert quotes.audit(archive, binding, started) == report
    before, after = (report["summary"][side] for side in ("before", "after"))
    assert before["sessions_with_both_latest_books_two_sided"] == 0
    assert before["symbols"]["SPY"]["minimum_sampled_seconds"] == 0
    assert before["symbols"]["SPY"]["median_of_window_spread_medians_bps"] is None
    assert after["sessions_with_both_latest_books_two_sided"] == 1
    assert after["symbols"]["SPY"]["minimum_sampled_seconds"] == 1

    with pytest.raises(ValueError, match="disagrees with its page handoff"):
        quotes.audit(archive, binding, started + timedelta(seconds=1))
