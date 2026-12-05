import json
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

from tradingbuddy.data.alpaca_receipts import ReceiptPage
from tradingbuddy.data.snapshots import sha256

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_delayed_sip_bar_versions as bar_versions  # noqa: E402
import audit_opening_auction_timeline as timeline  # noqa: E402
import compare_delayed_sip_trades as comparison  # noqa: E402
import probe_delayed_sip_trades as probe  # noqa: E402
import replay_delayed_sip_candles as candle_replay  # noqa: E402


def opening_fixture(tmp_path, *, interruption=None):
    session = date(2026, 12, 4)
    opened = probe.opening_time(session)
    delayed_open = opened + probe.DELAY
    cutoff = delayed_open + probe.OPENING_LENGTH
    deadline = cutoff + probe.CAPTURE_GRACE
    raw_frames = [
        (
            delayed_open + timedelta(microseconds=200),
            {"T": "t", "S": "SPY", "t": opened.isoformat()},
        ),
        (
            cutoff + timedelta(microseconds=200),
            {"T": "t", "S": "XLF", "t": (opened + probe.MINUTE).isoformat()},
        ),
        (
            cutoff + timedelta(seconds=1),
            {"T": "c", "S": "SPY", "t": (opened + probe.OPENING_LENGTH).isoformat()},
        ),
    ]
    frames = tmp_path / "frames.jsonl"
    frames.write_text(
        "".join(
            json.dumps(
                {"received_at": received.isoformat(), "raw": json.dumps([{**message, "z": "B"}])}
            )
            + "\n"
            for received, message in raw_frames
        )
    )
    manifest = {
        "provider": probe.URL,
        "feed": probe.FEED,
        "session_date_et": session.isoformat(),
        "started_at": (delayed_open - probe.MINUTE).isoformat(),
        "finished_at": deadline.isoformat(),
        "subscription": {
            "received_at": (delayed_open - timedelta(seconds=40)).isoformat(),
            "raw": json.dumps([{"T": "subscription", "trades": ["SPY", "XLF"]}]),
        },
        "interruption": interruption,
        "frames_sha256": sha256(frames),
    }
    (tmp_path / "manifest.json").write_text(json.dumps(manifest))
    return tmp_path


def test_delayed_cutoff_uses_receipt_time_and_reports_revision_arrivals(tmp_path):
    report = probe.verify(opening_fixture(tmp_path))
    assert report["status"] == "verified_capture"
    assert report["opening_trade_messages"] == {"SPY": 1, "XLF": 1}
    assert report["opening_trade_messages_by_delayed_cutoff"] == {"SPY": 1, "XLF": 0}
    assert report["captured_message_counts"] == {"t": 2, "c": 1, "x": 0}
    assert report["tapes_observed"] == ["B"]
    assert report["acknowledged_channels"]["corrections"] is None


def test_capture_interruption_and_frame_damage_have_distinct_outcomes(tmp_path):
    report = probe.verify(opening_fixture(tmp_path, interruption="ConnectionClosedError"))
    assert report["blockers"] == ["capture_incomplete_or_interrupted"]
    frames = tmp_path / "frames.jsonl"
    frames.write_text(frames.read_text() + "\n")
    with pytest.raises(ValueError, match="frame checksum mismatch"):
        probe.verify(tmp_path)


def test_delayed_bar_agreement_keeps_late_and_duplicate_receipts_distinct():
    minute = probe.opening_time(date(2026, 12, 4))
    cutoff = minute + probe.MINUTE + probe.DELAY
    symbols = probe.SYMBOLS
    expected = {
        (symbol, minute + offset * probe.MINUTE) for symbol in symbols for offset in range(2)
    }
    first = ("SPY", minute)
    next_minute = ("SPY", minute + probe.MINUTE)
    alternate = ("XLF", minute)
    fields = {
        name: 100 for name in ("open", "high", "low", "close", "volume", "trade_count", "vwap")
    }
    late = cutoff + timedelta(microseconds=2)
    receipts = {
        first: [(late, fields)],
        next_minute: [(cutoff + probe.MINUTE, fields)],
        alternate: [(cutoff, fields), (late, fields)],
    }
    history = {key: fields for key in expected}
    history[next_minute] = {**fields, "volume": 101}
    paired = bar_versions.compare(expected, receipts, history)
    spy = paired["SPY"]
    assert spy["coverage"] == {
        "unique_stream_after_cutoff": 1,
        "exact_pairs": 1,
        "unique_stream_at_cutoff": 1,
        "pairs_with_changed_fields": 1,
    }
    assert spy["minutes"][0]["stream_delay_after_nominal_ms"] == 0.002
    assert spy["minutes"][0]["stream_receipts_at_cutoff"] == 0
    assert spy["minutes"][1]["different_fields"] == ["volume"]
    xlf = paired["XLF"]
    assert xlf["coverage"] == {"duplicate_stream_minutes": 1, "missing_stream_minutes": 1}
    assert xlf["minutes"][0]["stream_receipts_at_cutoff"] == 1
    assert "stream_available_at_utc" not in xlf["minutes"][0]


def test_sip_bar_page_archive_preserves_sequential_body_and_handoff_clocks(tmp_path):
    opened = probe.opening_time(date(2026, 12, 4))
    finished = opened + 30 * probe.MINUTE + probe.CAPTURE_GRACE
    first_body = finished + timedelta(seconds=1)
    first_handoff = first_body + timedelta(seconds=30)
    second_body = first_handoff + timedelta(seconds=1)
    request = bar_versions.historical_request(opened, opened)
    archive = tmp_path / "historical-sip-bars.json"

    class FixtureHistory:
        def pages(self, kind, params):
            assert kind == "bars" and params == request
            continuation = {**params, "page_token": "second"}
            for page_params, token, body, handoff in (
                (params, "second", first_body, first_handoff),
                (continuation, None, second_body, second_body),
            ):
                payload = {"bars": {}, "next_page_token": token}
                yield ReceiptPage(
                    json.dumps(payload).encode(),
                    payload,
                    page_params,
                    handoff.isoformat(),
                    body.isoformat(),
                )

    pages, evidence = bar_versions.read_pages(archive, "bars", request, finished, FixtureHistory())
    assert len(pages) == 2
    assert evidence["http_body_receipts_utc"] == [first_body.isoformat(), second_body.isoformat()]
    assert evidence["page_receipts_utc"] == [first_handoff.isoformat(), second_body.isoformat()]
    assert bar_versions.read_pages(archive, "bars", request, finished, None) == (pages, evidence)

    raw = json.loads(archive.read_bytes())
    raw["pages"][1]["response_received_at_utc"] = first_body.isoformat()
    archive.write_text(json.dumps(raw))
    with pytest.raises(ValueError, match="disagrees with its page handoff"):
        bar_versions.read_pages(archive, "bars", request, finished, None)


def test_reference_receipt_counts_keep_a_late_fifth_minute_out_of_the_first_cutoff(tmp_path):
    opening_fixture(tmp_path)
    manifest_path = tmp_path / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    opened = probe.opening_time(date.fromisoformat(manifest["session_date_et"]))
    first_event, first_cutoff = probe.reference_clocks(opened)[5]
    _, second_cutoff = probe.reference_clocks(opened)[10]
    frames = []
    for offset in range(10):
        stamp = opened + offset * probe.MINUTE + timedelta(seconds=2)
        for symbol in probe.SYMBOLS:
            received = stamp + probe.DELAY
            if offset == 4 and symbol == "XLF":
                received = first_cutoff + timedelta(microseconds=1)
            quote = {"T": "t", "S": symbol, "z": "B", "t": stamp.isoformat()}
            frames.append((received, quote))
    frame_path = tmp_path / "frames.jsonl"
    frame_path.write_text(
        "".join(
            json.dumps({"received_at": received.isoformat(), "raw": json.dumps([trade])}) + "\n"
            for received, trade in sorted(frames, key=lambda pair: pair[0])
        )
    )
    manifest_path.write_text(
        json.dumps(
            {
                **manifest,
                "opening_minutes": 10,
                "finished_at": (second_cutoff + probe.CAPTURE_GRACE).isoformat(),
                "frames_sha256": sha256(frame_path),
            }
        )
    )

    report = probe.verify(tmp_path)
    checkpoints = report["reference_receipt_checkpoints"]
    fifth = checkpoints["5"]["symbols"]["XLF"]
    tenth = checkpoints["10"]["symbols"]["XLF"]

    assert report["status"] == "verified_capture"
    assert fifth["trade_messages_received"] == 4
    assert fifth["missing_minute_starts_utc"] == [(first_event - probe.MINUTE).isoformat()]
    assert tenth == {"trade_messages_received": 10, "missing_minute_starts_utc": []}
    assert (
        probe.opening_archive_parent(tmp_path, date(2026, 12, 4)).parent.name == probe.ARCHIVE.name
    )
    assert (
        probe.opening_archive_parent(tmp_path, date(2026, 12, 4), 10).parent.name == "reference-10m"
    )


def test_comparison_capture_preserves_late_and_duplicate_bar_receipts(tmp_path):
    session = date(2026, 12, 4)
    opened = probe.opening_time(session)
    delayed = opened + probe.DELAY
    deadline = delayed + probe.COMPARISON_MINUTES * probe.MINUTE + probe.CAPTURE_GRACE
    parent = probe.opening_archive_parent(tmp_path, session, probe.COMPARISON_MINUTES)
    assert parent.parent.name == "comparison-15m"
    attempt = parent / "attempt-test"
    attempt.mkdir(parents=True)
    opening_fixture(attempt)
    manifest_path = attempt / "manifest.json"
    manifest = json.loads(manifest_path.read_text())
    frames = []
    for offset in range(probe.COMPARISON_MINUTES):
        start = opened + offset * probe.MINUTE
        for symbol in probe.SYMBOLS:
            trade = {"T": "t", "S": symbol, "z": "B", "t": start.isoformat()}
            frames.append((start + probe.DELAY, trade))
            if offset < 5:
                continue
            bar = {
                "T": "b",
                "S": symbol,
                "t": start.isoformat(),
                "o": 100,
                "h": 100,
                "l": 99,
                "c": 100,
                "v": 100,
            }
            received = start + probe.MINUTE + probe.DELAY
            if offset in (9, 14) and symbol == "SPY":
                received += timedelta(microseconds=1)
            frames.append((received, bar))
            if offset == 10 and symbol == "XLF":
                frames.append((received + timedelta(seconds=1), {**bar, "v": 0}))
    data = attempt / "frames.jsonl"
    data.write_text(
        "".join(
            json.dumps({"received_at": stamp.isoformat(), "raw": json.dumps([row])}) + "\n"
            for stamp, row in sorted(frames, key=lambda item: item[0])
        )
    )
    manifest.update(
        opening_minutes=probe.COMPARISON_MINUTES,
        finished_at=deadline.isoformat(),
        frames_sha256=sha256(data),
    )
    ack = manifest["subscription"]
    original_ack = ack["raw"]
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="did not acknowledge both bar symbols"):
        probe.verify(attempt)
    ack["raw"] = json.dumps([{**json.loads(original_ack)[0], "bars": list(probe.SYMBOLS)}])
    manifest_path.write_text(json.dumps(manifest))

    verified = probe.verify(attempt)
    assert verified["status"] == "verified_capture"
    assert verified["captured_message_counts"]["b"] == 21
    for records in comparison.verified_trade_receipts(attempt, verified).values():
        assert len(records) == 15 and all(row.message["T"] == "t" for row in records)
    assert (
        timeline.audit_reference_clocks(tmp_path, session, deadline)["stream_capture"]["status"]
        == "not_observed"
    )
    before = timeline.audit_reference_clocks(
        tmp_path, session, deadline - timedelta(microseconds=1), with_closes=True
    )
    assert before["stream_capture"]["status"] == "pending"
    report = timeline.audit_reference_clocks(tmp_path, session, deadline, with_closes=True)
    assert report["scope"] == "opening_vwap_reference_and_close_receipts"
    assert report["checkpoints"]["10"]["status"] == "identity_unverified"
    closes = report["stream_capture"]["candidate_close_receipt_checkpoints"]
    for offset in (5, 10):
        end = opened + (offset + 5) * probe.MINUTE
        cutoff = end + probe.DELAY
        assert closes[str(offset)]["delayed_receipt_cutoff_utc"] == cutoff.isoformat()
        spy = closes[str(offset)]["symbols"]["SPY"]
        assert spy == {
            "status": "incomplete",
            "missing_minute_starts_utc": [(end - probe.MINUTE).isoformat()],
            "duplicate_minute_starts_utc": [],
            "all_minutes_first_received_at_utc": (cutoff + timedelta(microseconds=1)).isoformat(),
        }
    assert closes["5"]["symbols"]["XLF"]["status"] == "complete"
    xlf = closes["10"]["symbols"]["XLF"]
    assert xlf["status"] == "incomplete"
    assert xlf["duplicate_minute_starts_utc"] == [(opened + 10 * probe.MINUTE).isoformat()]

    replay = candle_replay.replay_attempt(attempt, preflight=False)
    assert replay["frames_sha256"] == verified["frames_sha256"]
    first, second = replay["windows"]
    for row in (first, second):
        initial = row["cutoffs"]["scheduled_close"]
        assert initial["symbols"]["SPY"]["status"] == "unavailable"
        late = row["cutoffs"]["capture_deadline"]["symbols"]["SPY"]
        assert late["status"] == "ready"
        assert (
            late["available_at_utc"]
            == (probe.parse_utc(initial["as_of_utc"]) + timedelta(microseconds=1)).isoformat()
        )
    assert second["cutoffs"]["capture_deadline"]["symbols"]["XLF"]["status"] == "unavailable"
