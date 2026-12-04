import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_xlf_fx_quote as fx  # noqa: E402

SESSION = date(2026, 12, 4)
CUTOFF = datetime(2026, 12, 4, 15, tzinfo=UTC)


def quote_body(event, *, bid="1.20", ask="1.21"):
    return json.dumps(
        [
            {"currency": "USD/JPY"},
            {
                "currency": fx.PAIR,
                "bid": bid,
                "ask": ask,
                "timestamp": str((event - fx.EPOCH) // timedelta(milliseconds=1)),
            },
        ]
    ).encode()


@pytest.mark.parametrize(
    ("provider_offset", "receipt_offset", "bid", "status"),
    [
        (-5_000, 0, "1.20", "two_sided_by_cutoff"),
        (-5_001, 0, "1.20", "outside_five_second_window"),
        (-100, 1, "1.20", "received_after_cutoff"),
        (-100, -200, "1.20", "provider_time_after_receipt"),
        (-100, -50, "1.22", "unusable_quote"),
        (-100, -50, "NaN", "unusable_quote"),
    ],
)
def test_quote_must_be_two_sided_with_two_valid_clocks(
    provider_offset, receipt_offset, bid, status
):
    body = quote_body(CUTOFF + timedelta(milliseconds=provider_offset), bid=bid)
    received = CUTOFF + timedelta(milliseconds=receipt_offset)
    result = fx.assess_quote(body, received, CUTOFF)
    assert result["status"] == status
    assert result["quote_age_at_receipt_ms"] == receipt_offset - provider_offset


def test_receipt_requires_request_time_for_session_and_binds_original_bytes(tmp_path):
    path = tmp_path / "fx.json"
    body = quote_body(CUTOFF - timedelta(seconds=1))
    record = {
        "source_url": fx.URL,
        "received_at_utc": CUTOFF.isoformat(),
        "sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }
    path.write_text(json.dumps(record))
    assert fx.verify_archive(path, None)["status"] == "two_sided_at_receipt"
    with pytest.raises(ValueError, match="local request timestamp"):
        fx.verify_archive(path, CUTOFF)
    record["requested_at_utc"] = (CUTOFF - timedelta(milliseconds=500)).isoformat()
    path.write_text(json.dumps(record))
    assert fx.verify_archive(path, CUTOFF)["status"] == "two_sided_by_cutoff"
    record["body"] = base64.b64encode(b"[]").decode()
    path.write_text(json.dumps(record))
    with pytest.raises(ValueError, match="body checksum"):
        fx.verify_archive(path, CUTOFF)


def test_fx_request_is_made_once_before_cutoff_and_preserves_late_receipt(tmp_path, monkeypatch):
    request_at = CUTOFF - fx.REQUEST_LEAD
    received = CUTOFF + timedelta(milliseconds=1)
    moments = iter((CUTOFF - timedelta(seconds=3), request_at, request_at, received))
    sleeps, calls = [], []

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return next(moments)

    class Response:
        status_code = 200
        content = quote_body(CUTOFF - timedelta(milliseconds=1))

    def get(url, *, timeout, allow_redirects):
        calls.append((url, timeout, allow_redirects))
        return Response()

    monkeypatch.setattr(fx, "datetime", Clock)
    monkeypatch.setattr(fx.time, "sleep", sleeps.append)
    monkeypatch.setattr(fx.requests, "get", get)
    path = fx.fetch_quote(tmp_path, fx.cutoff_for(SESSION))
    assert sleeps == [1] and calls == [(fx.URL, 8, False)]
    assert fx.verify_archive(path, CUTOFF)["status"] == "received_after_cutoff"
