"""Read a locally timestamped IBKR account download followed by its update callbacks."""

import json
import re
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from hmac import compare_digest
from zoneinfo import ZoneInfo

from buddycore.contracts import utc

EASTERN = ZoneInfo("America/New_York")
SECURITIES_KEY = "SettledCashByDate-S"
TOTAL_KEY = "SettledCashByDate"
DATED_AMOUNT = re.compile(r"(\d{8}):([+-]?\d+(?:\.\d+)?)", re.ASCII)
SERVER_LOST = {1100, 2110}
SERVER_RESTORED = {1101, 1102}
UNRELATED_FARM_NOTICES = {2103, 2104, 2105, 2106, 2107, 2108, 2158}
ACCOUNT_INTERRUPTED = {513, 2100, 2101}


def account_notice(code):
    if type(code) is not int:
        raise ValueError("IBKR error callbacks require an integer code")
    if code in UNRELATED_FARM_NOTICES:
        return None
    if code in SERVER_LOST:
        return "broker_connection_lost"
    if code in SERVER_RESTORED:
        return "fresh_account_download_required_after_restore"
    if code == 1300:
        return "api_socket_reset"
    if code in ACCOUNT_INTERRUPTED:
        return "account_subscription_interrupted"
    return "unclassified_ibkr_error"


def parse_settled_cash(value: str) -> tuple[tuple[date, Decimal], ...]:
    """Return reported balances in their original date order, without rolling them forward."""
    balances = []
    for entry in value.split(";"):
        match = DATED_AMOUNT.fullmatch(entry)
        if match is None:
            raise ValueError("Invalid IBKR dated cash value")
        day = date.fromisoformat(match[1])
        if balances and day <= balances[-1][0]:
            raise ValueError("IBKR cash dates must be strictly increasing")
        balances.append((day, Decimal(match[2])))
    return tuple(balances)


@dataclass
class AccountDownload:
    started_at: datetime
    completed_at: datetime | None = None
    cash_at: datetime | None = None
    balances: tuple[tuple[date, Decimal], ...] = ()
    blocker: str | None = None

    def update(self, row, received_at, balance_key):
        key = row["key"]
        if key.casefold() == "accountready" and row["value"].casefold() != "true":
            self.blocker = "account_not_ready"
        if key != balance_key or row["currency"] != "USD":
            return
        try:
            self.balances = parse_settled_cash(row["value"])
        except ValueError:
            self.blocker = "invalid_dated_cash"
        else:
            self.cash_at = received_at


def examine_cash_updates(
    lines: Iterable[bytes],
    *,
    account_pin: str,
    as_of: datetime,
    max_cash_age: timedelta,
    balance_key: str = SECURITIES_KEY,
) -> dict:
    """Replay a captured callback prefix for one pinned account and explicit cash scope."""
    if re.fullmatch(r"[0-9a-f]{64}", account_pin) is None:
        raise ValueError("Expected a full SHA-256 account pin")
    if max_cash_age <= timedelta(0) or balance_key not in {SECURITIES_KEY, TOTAL_KEY}:
        raise ValueError("Expected a positive cash age limit and a documented IBKR balance key")
    cutoff = utc(as_of)
    session = cutoff.astimezone(EASTERN).date()
    digest = sha256()
    epoch = None
    previous = None
    server_down = False
    last_notice = None
    for line in lines:
        row = json.loads(line)
        received = utc(datetime.fromisoformat(row["received_at_utc"]))
        if previous is not None and received < previous:
            raise ValueError("IBKR callback receipt clock moved backward")
        if received > cutoff:
            break
        previous = received
        digest.update(line)
        callback = row["callback"]
        if callback in {"disconnect", "connectionClosed"}:
            server_down = False
            if epoch is not None:
                epoch.blocker = "disconnected"
            continue
        if callback == "error":
            code = row["code"]
            if reason := account_notice(code):
                if code in SERVER_LOST:
                    server_down = True
                elif code in SERVER_RESTORED or code == 1300:
                    server_down = False
                last_notice = {
                    "code": code,
                    "received_at_utc": received.isoformat(),
                    "reason": reason,
                }
                if epoch is not None:
                    epoch.blocker = reason
            continue
        if callback not in {"subscription_started", "updateAccountValue", "accountDownloadEnd"}:
            raise ValueError("Unexpected event in the retained IBKR callback stream")
        account_matches = compare_digest(sha256(row["account"].encode()).hexdigest(), account_pin)
        if callback == "subscription_started":
            epoch = AccountDownload(received)
            if server_down:
                epoch.blocker = "broker_connection_lost"
        if epoch is None:
            raise ValueError("IBKR callbacks require a local subscription start record")
        if not account_matches:
            epoch.blocker = "account_identity_mismatch"
        if epoch.blocker is not None:
            continue
        if callback == "accountDownloadEnd":
            if epoch.completed_at is not None:
                raise ValueError("Repeated IBKR account download completion")
            epoch.completed_at = received
        elif callback == "updateAccountValue":
            epoch.update(row, received, balance_key)

    result = {
        "scope": "ibkr_settled_cash_callback_audit_v1",
        "as_of_utc": cutoff.isoformat(),
        "session_date_et": session.isoformat(),
        "currency": "USD",
        "balance_key": balance_key,
        "callback_prefix_sha256": digest.hexdigest(),
    }
    if last_notice is not None:
        result["last_account_notice"] = last_notice
    if epoch is not None:
        result["subscription_started_at_utc"] = epoch.started_at.isoformat()
        if epoch.completed_at is not None:
            result["account_download_completed_at_utc"] = epoch.completed_at.isoformat()
        if epoch.cash_at is not None:
            result["cash_received_at_utc"] = epoch.cash_at.isoformat()
    if reason := cash_blocker(epoch, cutoff, session, max_cash_age):
        return {**result, "status": "unverified", "reason": reason}
    return {
        **result,
        "status": "current_balance_observed",
        "balance_available_at_utc": max(epoch.cash_at, epoch.completed_at).isoformat(),
        "observed_current_settled_cash": str(epoch.balances[0][1]),
        "future_cumulative_balances": [
            {"date": day.isoformat(), "balance": str(amount)} for day, amount in epoch.balances[1:]
        ],
    }


def cash_blocker(epoch, cutoff, session, max_cash_age):
    if epoch is None:
        return "subscription_not_observed"
    if epoch.blocker is not None:
        return epoch.blocker
    if epoch.completed_at is None:
        return "account_download_incomplete"
    if epoch.cash_at is None:
        return "usd_dated_cash_not_observed"
    if cutoff - epoch.cash_at > max_cash_age:
        return "cash_value_stale"
    if epoch.balances[0][0] != session:
        return "current_session_date_not_confirmed"
    if epoch.balances[0][1] < 0:
        return "negative_current_settled_cash"
    return None
