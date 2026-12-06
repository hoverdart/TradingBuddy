"""Inspect a pinned TradeStation simulator cash account using read-only endpoints."""

import argparse
import os
import re
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import requests
from check_forward_coverage import DEFAULT_ROOT
from check_paper_account_readiness import observe_numeric_field
from opening_receipt_publication import checked, publish_timed_report

BASE = "https://sim-api.tradestation.com/v3"
ARCHIVE = Path("data/quarantine/tradestation-sim-account-readiness-v1")
FIELDS = ("CashBalance", "BuyingPower", "UnclearedDeposit", "BalanceDetail.UnsettledFunds")


def rows(document, name):
    if not isinstance(document, dict) or document.get("Errors"):
        raise ValueError(f"Unexpected or incomplete simulator {name} response")
    result = document.get(name)
    if not isinstance(result, list) or any(not isinstance(item, dict) for item in result):
        raise ValueError(f"Unexpected simulator {name} list")
    return result


def observe(get, account_id):
    accounts = rows(get("/brokerage/accounts"), "Accounts")
    pinned = [item for item in accounts if item.get("AccountID") == account_id]
    if len(pinned) != 1:
        raise ValueError("Pinned simulator account identity is missing or ambiguous")
    (account,) = pinned
    checks = {
        "cash_account": account.get("AccountType") == "Cash",
        "usd_account": account.get("Currency") == "USD",
        "active_account": account.get("Status") == "Active",
    }
    if not all(checks.values()):
        return {"account_checks": checks}

    prefix = f"/brokerage/accounts/{account_id}"
    balances = rows(get(f"{prefix}/balances"), "Balances")
    received_at = datetime.now(UTC).isoformat()
    if len(balances) != 1 or balances[0].get("AccountID") != account_id:
        raise ValueError("Simulator balance response disagrees with the pinned account")
    (balance,) = balances
    if balance.get("AccountType") != "Cash":
        raise ValueError("Simulator balance response disagrees with the cash account type")
    detail = balance.get("BalanceDetail", {})
    if not isinstance(detail, dict):
        raise ValueError("Simulator cash balance detail is invalid")
    fields = {name: observe_numeric_field(balance, name) for name in FIELDS[:-1]}
    fields[FIELDS[-1]] = observe_numeric_field(detail, "UnsettledFunds")

    positions = rows(get(f"{prefix}/positions"), "Positions")
    orders_response = get(f"{prefix}/orders", params={"pageSize": 1})
    orders = rows(orders_response, "Orders")
    if any(item.get("AccountID") != account_id for item in (*positions, *orders)):
        raise ValueError("Simulator position or order response disagrees with the pinned account")
    return {
        "account_checks": checks,
        "balance_received_at_utc": received_at,
        "positions_present": bool(positions),
        "recent_orders_present": bool(orders),
        "order_page_continues": bool(orders_response.get("NextToken")),
        "fields": fields,
    }


def compare(first, second):
    blockers = []
    if any(not all(state["account_checks"].values()) for state in (first, second)):
        blockers.append("active_usd_cash_account_unverified")
    fields = {}
    for name in FIELDS:
        a, b = (
            state.get("fields", {}).get(name, ("unobserved", None)) for state in (first, second)
        )
        fields[name] = {
            "first": a[0],
            "second": b[0],
            "matching_numeric_values": a[1] == b[1]
            if a[1] is not None and b[1] is not None
            else None,
        }
    if any(item["matching_numeric_values"] is not True for item in fields.values()):
        blockers.append("cash_fields_missing_invalid_or_changed")
    for field in ("positions_present", "recent_orders_present", "order_page_continues"):
        if first.get(field) or second.get(field):
            blockers.append(field)
    if any(
        first.get(key) != second.get(key)
        for key in (
            "account_checks",
            "positions_present",
            "recent_orders_present",
            "order_page_continues",
        )
    ):
        blockers.append("account_state_changed_between_reads")
    return {
        "status": "blocked" if blockers else "matching_cash_field_observations",
        "blockers": blockers,
        "settled_cash_evidence": {"status": "unverified", "fields": fields},
        "observations": [
            {key: value for key, value in state.items() if key != "fields"}
            for state in (first, second)
        ],
    }


def fetch(root, token, account_id):
    if not token or not re.fullmatch(r"[A-Za-z0-9_-]+", account_id):
        raise ValueError("TRADESTATION_SIM_TOKEN and TRADESTATION_SIM_ACCOUNT_ID are required")
    started = datetime.now(UTC)
    with requests.Session() as client:

        def get(path, params=None):
            response = client.get(
                BASE + path,
                params=params,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                timeout=(5, 10),
                allow_redirects=False,
            )
            if response.status_code != 200:
                raise ValueError(
                    f"TradeStation simulator read returned HTTP {response.status_code}"
                )
            return response.json()

        result = compare(observe(get, account_id), observe(get, account_id))
    finished = datetime.now(UTC)
    report = {
        **result,
        "scope": "tradestation_sim_cash_account_preflight_v1",
        "endpoint": BASE,
        "started_at_utc": started.isoformat(),
        "completed_at_utc": finished.isoformat(),
    }
    destination = checked(root / ARCHIVE / f"{finished:%Y%m%dT%H%M%S%fZ}.json")
    destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    publish_timed_report(destination, report)
    print(f"{report['status']} | settled_cash_evidence=unverified | receipt={destination.stem}")
    print(f"SHA-256 {sha256(destination.read_bytes()).hexdigest()}")
    return int(report["status"] == "blocked")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = checked(args.root)
        if not root.is_dir():
            raise ValueError("Private deployment directory does not exist")
        return fetch(
            root,
            os.environ.get("TRADESTATION_SIM_TOKEN", ""),
            os.environ.get("TRADESTATION_SIM_ACCOUNT_ID", ""),
        )
    except requests.RequestException as error:
        parser.error(f"TradeStation simulator read failed: {type(error).__name__}")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
