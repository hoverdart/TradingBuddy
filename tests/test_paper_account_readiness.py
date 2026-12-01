import sys
from hashlib import sha256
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

    del account["trade_suspended_by_user"]
    report = compare(first, observe(get, PIN))
    assert report["status"] == "blocked"
    assert report["blockers"] == [
        "broker_state_changed_between_reads",
        "paper_permissions_blocked_or_unverified",
    ]
