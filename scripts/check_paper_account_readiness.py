"""Check the pinned Alpaca paper account with a pair of read-only broker observations."""

import argparse
import json
import os
import re
from contextlib import contextmanager
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

import requests
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.snapshots import write_json

BASE = "https://paper-api.alpaca.markets/v2"
PIN_PATH = Path.home() / "Library/Application Support/TradingBuddy-paper-recovery/account-pin"
ARCHIVE = Path("data/quarantine/paper-account-readiness")
FLAGS = ("account_blocked", "trading_blocked", "trade_suspended_by_user")
SETTLEMENT_FIELDS = (
    "settled_cash",
    "cash_withdrawable",
    "cash_transferable",
    "non_marginable_buying_power",
    "multiplier",
)


def observe_numeric_field(account, name):
    if name not in account:
        return "missing", None
    value = account[name]
    if value is None:
        return "null", None
    if not isinstance(value, str):
        return "invalid", None
    try:
        amount = Decimal(value)
    except InvalidOperation:
        return "invalid", None
    return ("numeric", amount) if amount.is_finite() else ("invalid", None)


def verify_account_id(account, pin):
    account_id = account["id"]
    if not isinstance(account_id, str) or sha256(account_id.encode()).hexdigest()[:12] != pin:
        raise ValueError("Dedicated paper account identity mismatch")


def observe(get, pin):
    account = get("/account")
    account_available_at = datetime.now(UTC)
    verify_account_id(account, pin)
    permissions = {
        name: account.get(name) if type(account.get(name)) is bool else None for name in FLAGS
    }
    cash, buying_power = (Decimal(account[name]) for name in ("cash", "buying_power"))
    if not cash.is_finite() or not buying_power.is_finite():
        raise ValueError("Broker account balance fields are invalid")
    positions = get("/positions")
    orders = get("/orders", params={"status": "all", "limit": 1})
    fills = get("/account/activities/FILL", params={"page_size": 1})
    if not all(isinstance(rows, list) for rows in (positions, orders, fills)):
        raise ValueError("Unexpected paper position, order, or fill response shape")
    status = account.get("status")
    return {
        "account_available_at_utc": account_available_at.isoformat(),
        "status": status if isinstance(status, str) else None,
        "permissions": permissions,
        "cash": cash,
        "buying_power": buying_power,
        "positions_present": bool(positions),
        "order_history_present": bool(orders),
        "fill_history_present": bool(fills),
        "settlement_fields": {
            name: observe_numeric_field(account, name) for name in SETTLEMENT_FIELDS
        },
    }


def compare_settlement_fields(first, second):
    evidence = {}
    for name in SETTLEMENT_FIELDS:
        first_status, first_value = first[name]
        second_status, second_value = second[name]
        evidence[name] = {
            "first": first_status,
            "second": second_status,
            "matching_numeric_values": (
                first_value == second_value
                if first_value is not None and second_value is not None
                else None
            ),
        }
    return {"status": "unverified", "fields": evidence}


def compare(first, second):
    blockers = []
    if any(
        first[key] != second[key]
        for key in first
        if key not in ("account_available_at_utc", "settlement_fields")
    ):
        blockers.append("broker_state_changed_between_reads")
    if any(
        state["status"] != "ACTIVE"
        or any(value is not False for value in state["permissions"].values())
        for state in (first, second)
    ):
        blockers.append("paper_permissions_blocked_or_unverified")
    for field in ("positions_present", "order_history_present", "fill_history_present"):
        if first[field] or second[field]:
            blockers.append(field)
    return {
        "status": "blocked" if blockers else "matching_empty_observations",
        "blockers": blockers,
        "identity_verified_twice": True,
        "balance_fields_match": all(first[key] == second[key] for key in ("cash", "buying_power")),
        "settled_cash_evidence": compare_settlement_fields(
            first["settlement_fields"], second["settlement_fields"]
        ),
        "observations": [
            {
                key: value
                for key, value in state.items()
                if key not in ("cash", "buying_power", "settlement_fields")
            }
            for state in (first, second)
        ],
    }


def load_account_pin():
    if _check(PIN_PATH, collection=True) != PIN_PATH:
        raise ValueError("Dedicated paper account pin path contains a symlink")
    pin = PIN_PATH.read_text().strip()
    if not re.fullmatch(r"[0-9a-f]{12}", pin):
        raise ValueError("Dedicated paper account pin is invalid")
    return pin


@contextmanager
def paper_get():
    if os.environ.get("ALPACA_PAPER", "").lower() != "true":
        raise ValueError("Explicit paper mode is required")
    credentials = Credentials.from_environment()
    headers = {
        "APCA-API-KEY-ID": credentials.key,
        "APCA-API-SECRET-KEY": credentials.secret,
    }
    with requests.Session() as client:

        def get(path, params=None, *, allow_missing=False):
            response = client.get(
                BASE + path,
                params=params,
                headers=headers,
                timeout=(5, 10),
                allow_redirects=False,
            )
            if allow_missing and response.status_code == 404:
                return None
            if response.status_code != 200:
                raise ValueError(f"Paper {path} returned HTTP {response.status_code}")
            return response.json()

        yield get


def read_paper_account():
    pin = load_account_pin()
    with paper_get() as get:
        started = datetime.now(UTC)
        first, second = observe(get, pin), observe(get, pin)
        clock = get("/clock")
        finished = datetime.now(UTC)
    if type(clock["is_open"]) is not bool:
        raise ValueError("Broker market clock did not state regular session status")
    return {
        **compare(first, second),
        "endpoint": BASE,
        "started_at_utc": started.isoformat(),
        "completed_at_utc": finished.isoformat(),
        "market_clock": {
            "regular_session_open": clock["is_open"],
            "timestamp_utc": utc(datetime.fromisoformat(clock["timestamp"])).isoformat(),
            "next_open_utc": utc(datetime.fromisoformat(clock["next_open"])).isoformat(),
        },
    }


def fetch(root: Path):
    report = read_paper_account()
    archive = root / ARCHIVE
    if _check(archive, collection=True) != archive:
        raise ValueError("Paper readiness archive contains a symlink")
    archive.mkdir(mode=0o700, parents=True, exist_ok=True)
    destination = archive / f"{uuid4().hex}.json"
    write_json(destination, report)
    print(json.dumps(report, sort_keys=True))
    print(f"Read-only paper receipt: {destination}")
    return int(report["status"] == "blocked")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Private deployment directory does not exist")
        return fetch(root)
    except requests.RequestException as error:
        parser.error(f"Alpaca paper read failed: {type(error).__name__}")
    except (
        OSError,
        ValueError,
        MissingCredentials,
        InvalidOperation,
        KeyError,
        TypeError,
    ) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
