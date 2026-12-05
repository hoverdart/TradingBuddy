import json
import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_opening_research_receipts as receipts  # noqa: E402
import probe_alpaca_stream as probe  # noqa: E402


def test_check_keeps_each_schedule_and_unfinished_capture_separate(tmp_path):
    session = receipts.SESSIONS[0]
    opened, deadline = receipts.opening_bounds(session, minutes=receipts.MODEL_MINUTES)
    parent = receipts.opening_archive(tmp_path, session, receipts.MODEL_MINUTES)
    attempt = parent / "iex-test"
    attempt.mkdir(parents=True)
    (attempt / "manifest.json").write_text("invalid")

    def check(minutes):
        report = receipts.session_status(tmp_path, session, opened + timedelta(minutes=minutes))
        return {key: value["status"] for key, value in report.items() if key.startswith("c")}

    opening = "c2_iex_opening_quotes"
    history = "c2_iex_historical_quotes"
    reference = "c1_delayed_sip_reference"
    assert check(32) == {opening: "pending", reference: "pending", history: "pending"}
    assert check(33) == {opening: "unverified", reference: "pending", history: "pending"}
    manifest = {"started_at": opened.isoformat(), "finished_at": deadline.isoformat()}
    (attempt / "manifest.json").write_text(json.dumps(manifest))
    assert check(35) == {opening: "not_observed", reference: "not_observed", history: "pending"}
    (attempt / "manifest.json").unlink()
    assert check(59) == {opening: "incomplete", reference: "not_observed", history: "incomplete"}


def test_delayed_reference_replays_latest_visible_audit_and_reports_coverage(tmp_path, monkeypatch):
    session = receipts.SESSIONS[0]
    opened, _ = receipts.opening_bounds(session, minutes=receipts.MODEL_MINUTES)
    audited = opened + timedelta(minutes=35)
    available = audited + timedelta(seconds=2)
    later = available + timedelta(minutes=1)
    report = {
        "as_of_utc": audited.isoformat(),
        "stream_capture": {"status": "verified_capture"},
        "checkpoints": {
            str(minutes): {
                "status": "compared",
                "symbols": {
                    symbol: {
                        "trade_receipt_coverage": {"missing_minute_starts_utc": []},
                        "auction_trade_identity": {"status": "matched"},
                    }
                    for symbol in receipts.SYMBOLS
                },
            }
            for minutes in (5, 10)
        },
    }

    def replay(root, day, cutoff, *, with_closes):
        assert (root, day, cutoff) == (tmp_path, session, audited)
        assert not with_closes
        return report

    monkeypatch.setattr(receipts.auction, "audit_reference_clocks", replay)
    parent = tmp_path / receipts.auction.ARCHIVE / "reference-10m" / session.isoformat()
    parent.mkdir(parents=True)
    (parent / f"{later:{receipts.STAMP}}.json").write_text("invalid")
    retained = parent / f"{available:{receipts.STAMP}}.json"

    def save_report():
        retained.write_text(json.dumps({**report, "audit_available_at_utc": available.isoformat()}))

    save_report()
    assert receipts.delayed_reference(tmp_path, session, audited)["status"] == "not_observed"
    assert receipts.delayed_reference(tmp_path, session, available)["status"] == "verified"
    xlf = report["checkpoints"]["10"]["symbols"]["XLF"]["trade_receipt_coverage"]
    xlf["missing_minute_starts_utc"].append(opened.isoformat())
    save_report()
    result = receipts.delayed_reference(tmp_path, session, available)
    assert result["status"] == "incomplete"
    assert result["checkpoints"]["10"]["symbols"]["XLF"]["missing_minute_starts_utc"] == [
        opened.isoformat()
    ]
    row = receipts.session_status(tmp_path, session, later)
    assert row["c1_delayed_sip_reference"]["status"] == "unverified"


def test_history_waits_for_pages_and_retains_verified_differences(tmp_path, monkeypatch):
    session = receipts.SESSIONS[0]
    opened, deadline = receipts.opening_bounds(session, minutes=receipts.MODEL_MINUTES)
    due = opened + timedelta(minutes=59)
    available = due + timedelta(seconds=1)
    attempt = tmp_path / "iex-test"
    attempt.mkdir()
    monkeypatch.setattr(receipts, "opening_capture", lambda *_: (attempt, b"manifest", None))
    original = {"status": "verified", "verification_sha256": "verified-digest"}
    report = {
        "stream_verification_sha256": original["verification_sha256"],
        "historical_receipts": {
            symbol: {"page_receipts_utc": [available.isoformat()]} for symbol in receipts.SYMBOLS
        },
        "cutoffs": [
            {
                "symbols": {
                    "XLF": {"status": "same_event_and_book"},
                    "SPY": {"status": "historical_newer_received_after_boundary"},
                }
            }
        ],
    }
    retained = attempt / "quote-history-reconciliation.json"
    retained.write_text(json.dumps(report))

    def replay(*args, preflight):
        assert args == (attempt, session, opened, deadline, receipts.MODEL_MINUTES, None)
        assert not preflight
        return report

    def check(cutoff):
        return receipts.iex_history(tmp_path, session, cutoff, opened, deadline, original)

    monkeypatch.setattr(
        receipts.quote_history, "compare", lambda *_a, **_k: pytest.fail("Future history was read")
    )
    assert check(due)["status"] == "not_observed"
    monkeypatch.setattr(receipts.quote_history, "compare", replay)
    assert check(available)["boundary_status_counts"] == {
        "same_event_and_book": 1,
        "historical_newer_received_after_boundary": 1,
    }


def test_december_11_uses_extended_archives_and_actual_job_clocks(tmp_path):
    session = receipts.EXTENDED_SESSION
    opened, _ = receipts.opening_bounds(session, minutes=receipts.RESEARCH_MINUTES)
    result = receipts.session_status(tmp_path, session, opened + timedelta(minutes=36))
    expected = {
        "c1_delayed_sip_reference": (35, "not_observed"),
        "c1_delayed_sip_candles": (37, "pending"),
        "c1_delayed_sip_historical_bars": (39, "pending"),
        "c2_iex_opening_quotes": (48, "pending"),
        "c2_iex_historical_quotes": (76, "pending"),
    }
    for name, (offset, status) in expected.items():
        row = result[name]
        assert row["scheduled_at_utc"] == (opened + timedelta(minutes=offset)).isoformat()
        assert row["status"] == status

    old_iex = receipts.opening_archive(tmp_path, session, receipts.MODEL_MINUTES) / "iex-legacy"
    old_iex.mkdir(parents=True)
    (old_iex / "manifest.json").write_text("invalid")
    status = receipts.session_status(tmp_path, session, opened + timedelta(minutes=76))
    assert status["c2_iex_opening_quotes"]["status"] == "not_observed"
    assert status["c1_delayed_sip_candles"]["status"] == "not_observed"
    assert status["c1_delayed_sip_historical_bars"]["status"] == "not_observed"


def test_opening_reference_coverage_uses_receive_and_committed_clocks_independently():
    session, minutes = receipts.EXTENDED_SESSION, receipts.RESEARCH_MINUTES
    opening, _ = receipts.opening_bounds(session, minutes=minutes)
    tick = timedelta(microseconds=1)
    observations, commits = [], []
    for offset in range(minutes):
        start = opening + offset * probe.MINUTE
        end = start + probe.MINUTE
        for symbol in receipts.SYMBOLS:
            row = {
                "T": "b",
                "S": symbol,
                "t": start.isoformat(),
                "o": 1,
                "h": 1,
                "l": 1,
                "c": 1,
                "v": 1,
            }
            received = end + tick if offset == 31 and symbol == "SPY" else end
            committed = received + tick if offset == 30 and symbol == "XLF" else received
            ((_, observation),) = probe.opening_bar_events(
                json.dumps([row]), [row], received, opening, session, minutes=minutes
            )
            observations.append(observation)
            commits.append(
                {
                    "frame_sha256": observation.vendor_response_hash,
                    "received_at_utc": received.isoformat(),
                    "committed_at_utc": committed.isoformat(),
                }
            )

    verified = {"blockers": [], "frame_commit_receipts": commits}
    result = receipts.opening_reference_receipts(
        verified, observations, opening, minutes, missing_bars_only=False
    )
    assert result["frame_commit_evidence"] == "verified"
    assert (
        result["at_local_receipt"]["paired"]["31"]["max_complete_trailing_lookback_minutes"] == 29
    )
    assert not result["at_disk_commit"]["paired"]["31"]["opening_range_and_test_pair_complete"]
    assert result["at_disk_commit"]["paired"]["31"]["max_complete_trailing_lookback_minutes"] == 0
    assert result["at_disk_commit"]["XLF"]["32"]["max_complete_trailing_lookback_minutes"] == 30
    assert result["at_local_receipt"]["paired"]["32"]["max_complete_trailing_lookback_minutes"] == 0
    assert result["at_disk_commit"]["paired"]["33"]["max_complete_trailing_lookback_minutes"] == 31
    assert result["at_disk_commit"]["paired"]["45"]["opening_range_and_test_pair_complete"]

    removed = receipts.opening_reference_receipts(
        {**verified, "frame_commit_receipts": commits[1:]},
        observations,
        opening,
        minutes,
        missing_bars_only=False,
    )
    assert removed == {"status": "unverified", "reason": "missing_initial_bar_commit"}
    interrupted = receipts.opening_reference_receipts(
        {**verified, "blockers": ["capture_incomplete_or_interrupted"]},
        observations,
        opening,
        minutes,
        missing_bars_only=False,
    )
    assert interrupted == {
        "status": "unverified",
        "capture_blockers": ["capture_incomplete_or_interrupted"],
    }


def test_late_candles_bind_to_the_reference_capture_without_reclassifying_original_close(
    tmp_path, monkeypatch
):
    session = receipts.EXTENDED_SESSION
    opened, _ = receipts.opening_bounds(session, minutes=receipts.RESEARCH_MINUTES)
    checked_at = opened + timedelta(minutes=37)
    manifest_sha256 = "fixture-source"
    monkeypatch.setattr(
        receipts.auction, "visible_stream_attempt", lambda *_: (tmp_path, manifest_sha256)
    )
    result = {
        "manifest_sha256": manifest_sha256,
        "windows": [
            {
                "cutoffs": {
                    "scheduled_close": {
                        "symbols": {"SPY": {"status": "unavailable"}, "XLF": {"status": "ready"}}
                    },
                    "capture_deadline": {
                        "symbols": {symbol: {"status": "ready"} for symbol in receipts.SYMBOLS}
                    },
                }
            },
        ],
    }
    (tmp_path / "candle-replay.json").write_text(json.dumps(result))
    monkeypatch.setattr(receipts.candle_replay, "replay_attempt", lambda *_a, **_k: result)
    reference = {"status": "incomplete", "capture_manifest_sha256": manifest_sha256}
    row = receipts.delayed_candles(tmp_path, session, checked_at, reference)
    assert row["status"] == "late"
    assert (
        row["windows"][0]["cutoffs"]["scheduled_close"]["symbols"]["SPY"]["status"] == "unavailable"
    )
    with pytest.raises(ValueError, match="identify different captures"):
        receipts.delayed_candles(
            tmp_path, session, checked_at, {"capture_manifest_sha256": "another"}
        )


def test_delayed_sip_history_stays_hidden_until_its_last_page_and_binds_capture(
    tmp_path, monkeypatch
):
    session = receipts.EXTENDED_SESSION
    opened, _ = receipts.opening_bounds(session, minutes=receipts.RESEARCH_MINUTES)
    arrived = opened + timedelta(minutes=39, seconds=1)
    monkeypatch.setattr(receipts.auction, "visible_stream_attempt", lambda *_: (tmp_path, "one"))
    result = {
        "manifest_sha256": "one",
        "archive": {"page_receipts_utc": [arrived.isoformat()]},
        "symbols": {
            "SPY": {
                "expected_minutes": 10,
                "coverage": {"exact_pairs": 10, "unique_stream_after_cutoff": 10},
            }
        },
    }
    retained = tmp_path / "sip-bar-comparison.json"
    retained.write_text(json.dumps(result))
    monkeypatch.setattr(
        receipts.bar_history,
        "audit",
        lambda *_a, **_k: pytest.fail("Future SIP history was replayed"),
    )
    reference = {"capture_manifest_sha256": "one"}
    candles = {"status": "late", "manifest_sha256": "one"}
    assert (
        receipts.delayed_history(
            tmp_path, session, arrived - timedelta(microseconds=1), reference, candles
        )["status"]
        == "not_observed"
    )

    def replay(attempt, client, *, preflight, session):
        assert attempt == tmp_path and client is None and not preflight
        assert session == receipts.EXTENDED_SESSION
        return result

    monkeypatch.setattr(receipts.bar_history, "audit", replay)
    row = receipts.delayed_history(tmp_path, session, arrived, reference, candles)
    assert row["status"] == "verified"
    assert row["symbols"]["SPY"]["coverage"]["unique_stream_after_cutoff"] == 10
    with pytest.raises(ValueError, match="different captures"):
        receipts.delayed_history(tmp_path, session, arrived, reference, {"manifest_sha256": "two"})
    retained.write_text(json.dumps({**result, "unexpected": True}))
    with pytest.raises(ValueError, match="disagrees with replay"):
        receipts.delayed_history(tmp_path, session, arrived, reference, candles)
