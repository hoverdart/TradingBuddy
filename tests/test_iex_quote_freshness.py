import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from probe_iex_quote_freshness import quote_times  # noqa: E402


def test_quote_receipt_checks_both_symbols_and_source_timestamps():
    tick = {"t": "2026-11-30T21:00:00.123456789Z", "bp": 50, "ap": 51, "bs": 1, "as": 1}
    payload = {"quotes": {"XLF": tick.copy(), "SPY": tick.copy()}}
    stamps = quote_times(json.dumps(payload).encode())
    assert stamps["XLF"].isoformat() == "2026-11-30T21:00:00.123456789+00:00"

    payload["quotes"]["SPY"]["t"] = "2026-11-30T21:00:00"
    with pytest.raises(ValueError, match="Invalid exchange quote timestamp"):
        quote_times(json.dumps(payload).encode())
    del payload["quotes"]["SPY"]
    with pytest.raises(ValueError, match="both requested symbols"):
        quote_times(json.dumps(payload).encode())
