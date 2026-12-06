import sys
from hashlib import sha256
from json import loads
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_tradestation_sim_account as sim  # noqa: E402

ACCOUNT = "SIM_PRIVATE_ACCOUNT"
TOKEN = "fixture-bearer-token"


@pytest.fixture
def payloads():
    prefix = f"/brokerage/accounts/{ACCOUNT}"
    return {
        "/brokerage/accounts": {
            "Accounts": [
                {"AccountID": ACCOUNT, "AccountType": "Cash", "Currency": "USD", "Status": "Active"}
            ]
        },
        f"{prefix}/balances": {
            "Balances": [
                {
                    "AccountID": ACCOUNT,
                    "AccountType": "Cash",
                    "CashBalance": "17391.74",
                    "BuyingPower": "14563.07",
                    "UnclearedDeposit": "112.50",
                    "BalanceDetail": {"UnsettledFunds": "1829.31"},
                }
            ]
        },
        f"{prefix}/positions": {"Positions": []},
        f"{prefix}/orders": {"Orders": []},
    }


def test_simulator_preflight_retains_a_redacted_receipt_and_only_uses_reads(
    monkeypatch, tmp_path, payloads
):
    calls = []

    class Reply:
        status_code = 200

        def __init__(self, body):
            self.body = body

        def json(self):
            return self.body

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *_):
            pass

        def get(self, uri, *, params, headers, timeout, allow_redirects):
            assert uri.startswith(sim.BASE) and not allow_redirects
            assert headers["Authorization"] == f"Bearer {TOKEN}"
            assert timeout == (5, 10)
            path = uri.removeprefix(sim.BASE)
            calls.append((path, params))
            return Reply(payloads[path])

    monkeypatch.setattr(sim.requests, "Session", Session)
    root = tmp_path.resolve()
    assert sim.fetch(root, TOKEN, ACCOUNT) == 0
    assert (
        calls
        == [(path, {"pageSize": 1} if path.endswith("/orders") else None) for path in payloads] * 2
    )
    (report_path,) = [
        item
        for item in (root / sim.ARCHIVE).glob("*.json")
        if not item.name.endswith(".publication.json")
    ]
    receipt = report_path.read_bytes()
    report = loads(receipt)
    assert report["status"] == "matching_cash_field_observations"
    assert report["settled_cash_evidence"]["status"] == "unverified"
    assert all(
        row["matching_numeric_values"] for row in report["settled_cash_evidence"]["fields"].values()
    )
    for value in (ACCOUNT, TOKEN, "17391.74", "14563.07", "112.50", "1829.31"):
        assert value.encode() not in receipt
    marker = loads(report_path.with_suffix(".publication.json").read_bytes())
    assert marker["report_sha256"] == sha256(receipt).hexdigest()


def test_cash_account_gate_stops_before_requesting_balances(payloads):
    calls = []

    def get(path):
        calls.append(path)
        return payloads[path]

    payloads["/brokerage/accounts"]["Accounts"][0]["AccountType"] = "Margin"
    state = sim.observe(get, ACCOUNT)
    result = sim.compare(state, state)
    assert result["status"] == "blocked"
    assert "active_usd_cash_account_unverified" in result["blockers"]
    assert calls == ["/brokerage/accounts"]
    payloads["/brokerage/accounts"]["Accounts"].clear()
    with pytest.raises(ValueError, match="identity"):
        sim.observe(get, ACCOUNT)
    assert calls == ["/brokerage/accounts"] * 2


def test_unsettled_funds_and_incomplete_orders_block_readiness(payloads):
    def get(path, params=None):
        return payloads[path]

    first = sim.observe(get, ACCOUNT)
    payloads[f"/brokerage/accounts/{ACCOUNT}/balances"]["Balances"][0]["BalanceDetail"].clear()
    payloads[f"/brokerage/accounts/{ACCOUNT}/orders"]["NextToken"] = "more-results"
    report = sim.compare(first, sim.observe(get, ACCOUNT))
    assert report["status"] == "blocked"
    assert report["blockers"] == [
        "cash_fields_missing_invalid_or_changed",
        "order_page_continues",
        "account_state_changed_between_reads",
    ]
    assert report["settled_cash_evidence"]["fields"]["BalanceDetail.UnsettledFunds"] == {
        "first": "numeric",
        "second": "missing",
        "matching_numeric_values": None,
    }
    payloads[f"/brokerage/accounts/{ACCOUNT}/orders"]["Errors"] = [{"Error": "Unavailable"}]
    with pytest.raises(ValueError, match="incomplete simulator Orders"):
        sim.observe(get, ACCOUNT)
