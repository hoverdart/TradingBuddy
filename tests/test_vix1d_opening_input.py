import json
import subprocess
import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.research.vix1d_opening_input import Vix1dReceipt, opening_vix1d_input

SESSION = date(2026, 12, 7)
CUTOFF = pd.Timestamp("2026-12-07T15:00:00Z").value
TEST_AGE = timedelta(milliseconds=10)


def receipt(**changes):
    return Vix1dReceipt.model_validate(
        {
            "feed": "cboe_cgif_main",
            "symbol": "VIX1D",
            "session_date": SESSION,
            "delivery": "live",
            "message_kind": "index_value",
            "quality": "normal",
            "disseminated_at_ns": CUTOFF - 1_000_000,
            "received_at_ns": CUTOFF - 1,
            "available_at_ns": CUTOFF,
            "value": Decimal("14.85"),
            "feed_message_sha256": "1" * 64,
            **changes,
        }
    )


def test_vix1d_cutoff_is_inclusive_and_hides_late_availability():
    at_cutoff = receipt()
    late_revision = receipt(
        value=Decimal("17.32"),
        available_at_ns=CUTOFF + 1,
        feed_message_sha256="2" * 64,
    )
    later_event = receipt(
        disseminated_at_ns=CUTOFF + 2,
        received_at_ns=CUTOFF + 2,
        available_at_ns=CUTOFF + 3,
        feed_message_sha256="3" * 64,
    )
    eligible = opening_vix1d_input(SESSION, [at_cutoff], max_event_age=TEST_AGE)
    audited = opening_vix1d_input(
        SESSION, [later_event, late_revision, at_cutoff], max_event_age=TEST_AGE
    )
    assert audited == eligible
    assert audited["status"] == "observed"
    assert audited["value"] == "14.85"
    assert audited["event_age_ns"] == 1_000_000
    assert audited["available_at_utc"] == "2026-12-07T15:00:00+00:00"
    at_exact_event = receipt(disseminated_at_ns=CUTOFF, received_at_ns=CUTOFF)
    assert (
        opening_vix1d_input(SESSION, [at_exact_event], max_event_age=TEST_AGE)["event_age_ns"] == 0
    )


def test_vix1d_latest_event_blocks_conflicts_and_indicative_values():
    older = receipt(disseminated_at_ns=CUTOFF - 2_000_000, value=Decimal("14.81"))
    first = receipt(available_at_ns=CUTOFF - 1)
    duplicate = receipt(feed_message_sha256="2" * 64)
    selected = opening_vix1d_input(SESSION, [duplicate, first, older], max_event_age=TEST_AGE)
    assert selected["available_at_utc"] == "2026-12-07T14:59:59.999999999+00:00"
    assert selected["feed_message_sha256s"] == ["1" * 64, "2" * 64]

    for newest, status in (
        ([first, receipt(value=Decimal("14.86"))], "conflicting_latest_index_value"),
        ([receipt(quality="indicative")], "latest_index_status_unverified"),
        ([receipt(quality="unknown")], "latest_index_status_unverified"),
    ):
        blocked = opening_vix1d_input(SESSION, [older, *newest], max_event_age=TEST_AGE)
        assert blocked["status"] == status
        assert "value" not in blocked


def test_vix1d_requires_live_ticks_and_an_explicit_freshness_limit():
    prior_close = pd.Timestamp("2026-12-04T21:15:00Z").value
    ineligible = [
        receipt(
            session_date=date(2026, 12, 4),
            disseminated_at_ns=prior_close,
            received_at_ns=prior_close,
            available_at_ns=prior_close,
        ),
        receipt(disseminated_at_ns=pd.Timestamp("2026-12-07T14:29:59Z").value),
        receipt(delivery="delayed"),
        receipt(delivery="archive"),
        receipt(delivery="reconstructed"),
        receipt(message_kind="daily_summary"),
        receipt(message_kind="settlement"),
    ]
    no_tick = opening_vix1d_input(SESSION, ineligible, max_event_age=TEST_AGE)
    assert no_tick["status"] == "no_visible_live_index_value"
    assert opening_vix1d_input(SESSION, [receipt()], max_event_age=None)["status"] == (
        "freshness_limit_unresolved"
    )
    exact = receipt(disseminated_at_ns=CUTOFF - 10_000_000)
    assert opening_vix1d_input(SESSION, [exact], max_event_age=TEST_AGE)["status"] == "observed"
    stale = receipt(disseminated_at_ns=CUTOFF - 10_000_001)
    assert opening_vix1d_input(SESSION, [stale], max_event_age=TEST_AGE)["status"] == (
        "stale_index_value"
    )
    prelaunch = opening_vix1d_input(date(2023, 4, 21), [], max_event_age=TEST_AGE)
    assert prelaunch["status"] == "before_public_launch"
    assert prelaunch["cutoff_utc"] == "2023-04-21T14:00:00+00:00"
    with pytest.raises(ValueError, match="clocks are out of order"):
        receipt(disseminated_at_ns=CUTOFF)
    with pytest.raises(ValueError, match="Eastern session date"):
        receipt(session_date=date(2026, 12, 8))


def test_vix1d_cutoff_cli_reads_receipts_and_rejects_holdout(tmp_path):
    tape = tmp_path / "receipts.jsonl"
    tape.write_text(receipt().model_dump_json() + "\n")
    script = Path(__file__).resolve().parents[1] / "scripts/audit_vix1d_opening_input.py"
    command = [sys.executable, str(script), "--session", str(SESSION), "--max-age-ms", "10"]
    eligible = subprocess.run(
        [*command, "--receipts", str(tape)], capture_output=True, text=True, check=True
    )
    assert json.loads(eligible.stdout) == opening_vix1d_input(
        SESSION, [receipt()], max_event_age=TEST_AGE
    )
    holdout = tmp_path / "holdout"
    holdout.mkdir()
    guarded = holdout / tape.name
    guarded.write_bytes(tape.read_bytes())
    rejected = subprocess.run(
        [*command, "--receipts", str(guarded)], capture_output=True, text=True, check=False
    )
    assert rejected.returncode == 2
    assert "Restricted dataset path" in rejected.stderr
