import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_delayed_sip_revision_coverage as coverage  # noqa: E402
import probe_delayed_sip_close_revisions as close  # noqa: E402

SESSION = date(2026, 12, 7)


def saved_capture(root, *, truncated=False):
    event, end = close.bounds(SESSION)
    before_start = event + close.stream.DELAY - timedelta(minutes=1)
    cutoff = end + close.stream.DELAY
    deadline = cutoff + close.stream.CAPTURE_GRACE
    base = {"S": "SPY", "x": "D", "z": "B", "t": event.isoformat()}
    trade = {**base, "T": "t", "i": 40, "p": 100, "s": 100, "c": ["I"]}
    revision = {
        **base,
        "T": "c",
        "oi": 40,
        "op": 100,
        "os": 100,
        "oc": ["I"],
        "ci": 41,
        "cp": 100,
        "cs": 90,
        "cc": ["I"],
    }
    missing_cancel = {**base, "T": "x", "S": "XLF", "i": 50, "p": 10, "s": 10, "a": "C"}
    frames = b"".join(
        json.dumps({"received_at": received.isoformat(), "raw": json.dumps([message])}).encode()
        + b"\n"
        for received, message in (
            (event + close.stream.DELAY, trade),
            (cutoff, revision),
            (cutoff + timedelta(microseconds=1), missing_cancel),
        )
    )
    if truncated:
        frames = frames[:-1]
    (root / "frames.jsonl").write_bytes(frames)
    (root / "manifest.json").write_text(
        json.dumps(
            {
                "session_date_et": str(SESSION),
                "provider": close.stream.URL,
                "feed": close.stream.FEED,
                "requested_trades": list(close.stream.SYMBOLS),
                "event_start_utc": event.isoformat(),
                "event_end_utc": end.isoformat(),
                "started_at_utc": before_start.isoformat(),
                "finished_at_utc": deadline.isoformat(),
                "websockets_version": "fixture",
                "subscription": {
                    "received_at": before_start.isoformat(),
                    "raw": json.dumps([{"T": "subscription", "trades": close.stream.SYMBOLS}]),
                },
                "interruption": None,
                "frames_sha256": sha256(frames).hexdigest(),
            }
        )
    )
    return cutoff, deadline


def test_close_revision_probe_separates_receipt_window_and_original_identity(tmp_path):
    cutoff, deadline = saved_capture(tmp_path)
    before = close.verify(tmp_path, as_of=deadline - timedelta(microseconds=1))
    assert before["status"] == "pending" and "revision_receipts" not in before

    report = close.verify(tmp_path, as_of=deadline)
    assert report["status"] == "verified_transport"
    assert report["acknowledged_channels"]["corrections"] is None
    assert report["counts_by_symbol"]["SPY"]["trades_in_window_by_delayed_cutoff"] == 1
    corrected, cancelled = report["revision_receipts"]
    assert corrected["original_match_status"] == "matched_prior_trade_message"
    assert corrected["received_at_utc"] == cutoff.isoformat()
    assert corrected["matched_trade_event_at_utc"] == corrected["provider_message_at_utc"]
    assert corrected["received_in_declared_window"] is True
    assert cancelled["original_match_status"] == "no_prior_trade_message"
    assert cancelled["received_in_declared_window"] is False


def test_close_revision_probe_rejects_an_unterminated_frame(tmp_path):
    _, deadline = saved_capture(tmp_path, truncated=True)
    with pytest.raises(ValueError, match="frames disagreed"):
        close.verify(tmp_path, as_of=deadline)


def test_revision_comparison_preserves_receipt_boundaries_and_source_counts(tmp_path, monkeypatch):
    attempt = tmp_path / close.ARCHIVE / str(SESSION) / "attempt"
    attempt.mkdir(parents=True)
    cutoff, deadline = saved_capture(attempt)
    rows = {
        "SPY": [
            {"revision": "cancel", "reported_transmission_time": "_16:04:00."},
            {"revision": "correction", "reported_transmission_time": "_16:18:00.000"},
        ],
        "XLF": [{"revision": "cancel", "reported_transmission_time": "_16:15:00.89"}],
    }

    def cta_report(root, session, as_of):
        assert (root, session) == (tmp_path, SESSION)
        if as_of < cutoff:
            return {"status": "receipt_pending"}
        return {
            "status": "verified",
            "symbols": rows,
            "archive_received_at_utc": cutoff.isoformat(),
        }

    monkeypatch.setattr(coverage.cta, "audit", cta_report)
    pending = coverage.audit(tmp_path, SESSION, cutoff - timedelta(microseconds=1))
    assert pending["cta"]["revision_rows_by_symbol_and_type"] is None
    assert pending["stream_attempts"] == []
    between_sources = coverage.audit(tmp_path, SESSION, deadline - timedelta(microseconds=1))
    assert between_sources["cta"]["status"] == "verified"
    assert between_sources["status"] == "comparison_unavailable"
    assert between_sources["stream_attempts"] == []

    ready = coverage.audit(tmp_path, SESSION, deadline)
    assert ready["status"] == "verified_comparison"
    (source,) = ready["stream_attempts"]
    spy, xlf = (source["comparison"][symbol] for symbol in ("SPY", "XLF"))
    assert spy["cta_revision_rows_by_type"] == {"cancel": 1, "correction": 0, "error": 0}
    assert spy["stream_revision_messages_by_type"] == {"cancel": 0, "correction": 1, "error": 0}
    assert spy["cta_types_with_no_stream_receipt"] == ["cancel"]
    assert spy["stream_types_with_no_cta_row"] == ["correction"]
    assert xlf["stream_revision_messages_by_type"] == {"cancel": 0, "correction": 0, "error": 0}
    assert xlf["cta_types_with_no_stream_receipt"] == ["cancel"]
