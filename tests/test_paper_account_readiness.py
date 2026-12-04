import sys
from datetime import UTC, datetime
from hashlib import sha256
from json import dumps
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from check_paper_account_readiness import FLAGS, compare, observe  # noqa: E402

ACCOUNT = "fixture-paper"
PIN = sha256(ACCOUNT.encode()).hexdigest()[:12]


def test_scope_mismatch_stops_before_reading_account_exposure():
    calls = []

    def get(path):
        calls.append(path)
        return {"id": "wrong-paper-account"}

    with pytest.raises(ValueError, match="account identity mismatch"):
        observe(get, PIN)
    assert calls == ["/account"]


def test_two_empty_observations_record_only_redacted_results():
    account = {
        "id": ACCOUNT,
        "status": "ACTIVE",
        "cash": "1000",
        "buying_power": "1000",
        **dict.fromkeys(FLAGS, False),
    }
    calls = []

    def get(path, params=None):
        calls.append((path, params))
        return account if path == "/account" else []

    first = observe(get, PIN)
    assert calls == [
        ("/account", None),
        ("/positions", None),
        ("/orders", {"status": "all", "limit": 1}),
        ("/account/activities/FILL", {"page_size": 1}),
    ]
    report = compare(first, observe(get, PIN))
    assert report["status"] == "matching_empty_observations"
    assert report["balance_fields_match"]
    for observation in report["observations"]:
        assert not {"cash", "buying_power", "id"} & observation.keys()
        assert datetime.fromisoformat(observation["account_available_at_utc"]).tzinfo == UTC
    assert report["settled_cash_evidence"]["status"] == "unverified"

    del account["trade_suspended_by_user"]
    report = compare(first, observe(get, PIN))
    assert report["status"] == "blocked"
    assert report["blockers"] == [
        "broker_state_changed_between_reads",
        "paper_permissions_blocked_or_unverified",
    ]


def test_settlement_field_evidence_is_redacted_and_cannot_certify_spendable_cash():
    account = {
        "id": ACCOUNT,
        "status": "ACTIVE",
        "cash": "17391.74",
        "buying_power": "17391.74",
        "cash_withdrawable": None,
        "cash_transferable": "NaN",
        "non_marginable_buying_power": "19873.64",
        "multiplier": "1",
        **dict.fromkeys(FLAGS, False),
    }

    def get(path, params=None):
        return account if path == "/account" else []

    first = observe(get, PIN)
    account.update(non_marginable_buying_power="18667.98")
    report = compare(first, observe(get, PIN))
    assert report["status"] == "matching_empty_observations"
    settlement = report["settled_cash_evidence"]
    assert settlement["status"] == "unverified"
    assert settlement["fields"] == {
        "settled_cash": {"first": "missing", "second": "missing", "matching_numeric_values": None},
        "cash_withdrawable": {"first": "null", "second": "null", "matching_numeric_values": None},
        "cash_transferable": {
            "first": "invalid",
            "second": "invalid",
            "matching_numeric_values": None,
        },
        "non_marginable_buying_power": {
            "first": "numeric",
            "second": "numeric",
            "matching_numeric_values": False,
        },
        "multiplier": {"first": "numeric", "second": "numeric", "matching_numeric_values": True},
    }
    serialized = dumps(report)
    for private_value in (
        ACCOUNT,
        *[account[name] for name in ("cash", "buying_power")],
        "19873.64",
        "18667.98",
    ):
        assert private_value not in serialized
