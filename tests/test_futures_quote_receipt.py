import json
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.research.futures_quote_receipt import EPOCH, UNDEF_PRICE, verify_futures_quote

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_xlf_futures_receipt as audit  # noqa: E402

CUTOFF = datetime(2026, 12, 4, 15, tzinfo=UTC)
CUTOFF_NS = ((CUTOFF - EPOCH) // timedelta(seconds=1)) * 10**9
CONTRACT = "XAFZ6"


@pytest.fixture
def receipt():
    return {
        "version": 1,
        "dataset": "GLBX.MDP3",
        "schema": "mbp-1",
        "mode": "live",
        "mapping": {
            "stype_in": "raw_symbol",
            "stype_in_symbol": CONTRACT,
            "stype_out": "raw_symbol",
            "stype_out_symbol": CONTRACT,
            "instrument_id": 19,
            "start_ts": CUTOFF_NS - 60 * 10**9,
            "end_ts": CUTOFF_NS + 60 * 10**9,
            "local_received_ns": CUTOFF_NS - 30 * 10**9,
        },
        "book": {
            "rtype": 1,
            "publisher_id": 1,
            "instrument_id": 19,
            "ts_event": CUTOFF_NS - 5 * 10**9,
            "ts_recv": CUTOFF_NS - 4 * 10**9,
            "local_received_ns": CUTOFF_NS - 3 * 10**9,
            "flags": 128,
            "bid_px_00": 690_500_000_000,
            "ask_px_00": 691_000_000_000,
            "bid_sz_00": 2,
            "ask_sz_00": 1,
        },
        "available_at_ns": CUTOFF_NS,
    }


def verify(receipt):
    return verify_futures_quote(
        json.dumps(receipt).encode(),
        contract=CONTRACT,
        cutoff=CUTOFF,
        max_quote_age=timedelta(seconds=5),
    )


def test_verifies_one_receipt_at_exact_cutoff(receipt):
    report = verify(receipt)
    assert report["status"] == "two_sided_by_cutoff"
    assert report["receipt_sha256"] == sha256(json.dumps(receipt).encode()).hexdigest()
    assert report["quote_age_at_cutoff_ns"] == 5 * 10**9
    assert report["session_date_et"] == "2026-12-04"
    assert report["event_ns"] < report["vendor_received_ns"] < report["local_received_ns"]


@pytest.mark.parametrize(
    ("section", "field", "value", "expected"),
    [
        (None, "available_at_ns", CUTOFF_NS + 1, "available_after_cutoff"),
        ("book", "ts_event", CUTOFF_NS - 5 * 10**9 - 1, "stale_quote"),
        ("book", "ts_recv", CUTOFF_NS - 2 * 10**9, "invalid_receipt_clocks"),
        ("mapping", "local_received_ns", CUTOFF_NS + 1, "invalid_receipt_clocks"),
        ("mapping", "end_ts", CUTOFF_NS - 5 * 10**9, "exact_contract_unverified"),
        ("mapping", "stype_in_symbol", "XAF.c.0", "exact_contract_unverified"),
        ("mapping", "stype_out_symbol", "XAFH7", "exact_contract_unverified"),
        ("book", "instrument_id", 20, "exact_contract_unverified"),
        ("book", "flags", 128 | 32, "unusable_book_flags"),
        ("book", "flags", 128 | 8, "unusable_book_flags"),
        ("book", "flags", 128 | 4, "unusable_book_flags"),
        ("book", "flags", 0, "unusable_book_flags"),
        ("book", "bid_sz_00", 0, "unusable_book"),
        ("book", "ask_px_00", UNDEF_PRICE, "unusable_book"),
        ("book", "ask_px_00", 690_000_000_000, "unusable_book"),
    ],
)
def test_blocks_unusable_evidence(receipt, section, field, value, expected):
    (receipt[section] if section else receipt)[field] = value
    assert verify(receipt)["status"] == expected


def test_requires_local_quote_clock_instead_of_vendor_clock(receipt):
    receipt["book"].pop("local_received_ns")
    with pytest.raises(ValueError, match="local_received_ns"):
        verify(receipt)


def test_verifier_rejects_a_continuous_contract_as_the_expected_input(receipt):
    with pytest.raises(ValueError, match="exact contract"):
        verify_futures_quote(
            json.dumps(receipt).encode(),
            contract="XAF.c.0",
            cutoff=CUTOFF,
            max_quote_age=timedelta(seconds=5),
        )


def test_archived_receipt_can_be_replayed_through_the_cli(receipt, tmp_path, monkeypatch, capsys):
    capture = tmp_path / audit.ARCHIVE / "2026-12-04" / "capture.json"
    capture.parent.mkdir(parents=True)
    capture.write_text(json.dumps(receipt))
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "audit_xlf_futures_receipt.py",
            "--root",
            str(tmp_path),
            "--session",
            "2026-12-04",
            "--contract",
            CONTRACT,
            "--max-quote-age-ms",
            "5000",
        ],
    )

    class Clock(datetime):
        current = CUTOFF - timedelta(microseconds=1)

        @classmethod
        def now(cls, _):
            return cls.current

    monkeypatch.setattr(audit, "datetime", Clock)
    audit.main()
    assert json.loads(capsys.readouterr().out)["status"] == "pending"
    Clock.current = CUTOFF
    audit.main()
    assert json.loads(capsys.readouterr().out) == verify(receipt)
