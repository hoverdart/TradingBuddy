import json
import sys
from pathlib import Path

import pytest

from tradingbuddy.data.snapshots import sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_iex_missing_minutes import URL, verify_attempt  # noqa: E402


def test_missing_minute_trade_audit_requires_terminal_page(tmp_path):
    request = {
        "symbols": "XLF",
        "feed": "iex",
        "start": "2026-02-02T14:31:00+00:00",
        "end": "2026-02-02T14:31:59.999999999+00:00",
    }
    first = tmp_path / "0000.json"
    first.write_text(json.dumps({"trades": {}, "next_page_token": "next"}))
    second = tmp_path / "0001.json"
    second.write_text(
        json.dumps(
            {
                "trades": {"XLF": [{"x": "V", "t": "2026-02-02T14:31:59.999999999Z"}]},
                "next_page_token": None,
            }
        )
    )
    manifest = tmp_path / "manifest.json"
    payload = {
        "status": "complete",
        "request": request,
        "endpoint": URL,
        "pages": [{"file": path.name, "sha256": sha256(path)} for path in (first, second)],
    }
    manifest.write_text(json.dumps(payload))
    assert verify_attempt(tmp_path, request) == 1
    payload["pages"].pop()
    manifest.write_text(json.dumps(payload))
    with pytest.raises(ValueError, match="Incomplete trade pagination archive"):
        verify_attempt(tmp_path, request)
