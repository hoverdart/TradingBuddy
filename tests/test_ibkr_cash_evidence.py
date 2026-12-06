import json
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.research.ibkr_cash_evidence import (
    SECURITIES_KEY,
    TOTAL_KEY,
    examine_cash_updates,
)

BASE = datetime(2026, 10, 29, 15, tzinfo=UTC)
ACCOUNT = "synthetic-only-account"
PIN = sha256(ACCOUNT.encode()).hexdigest()


def record(second, callback, **payload):
    return (
        json.dumps(
            {
                "received_at_utc": (BASE + timedelta(seconds=second)).isoformat(),
                "callback": callback,
                **payload,
            }
        )
        + "\n"
    ).encode()


def update(second, value, *, key=SECURITIES_KEY, currency="USD", account=ACCOUNT):
    return record(
        second, "updateAccountValue", account=account, key=key, value=value, currency=currency
    )


def download(value="20261029:100.25;20261030:250.25;20261102:175.25"):
    return [
        record(0, "subscription_started", account=ACCOUNT),
        update(1, value),
        record(2, "accountDownloadEnd", account=ACCOUNT),
    ]


def examine(lines, second, **kwargs):
    return examine_cash_updates(
        lines,
        account_pin=PIN,
        as_of=BASE + timedelta(seconds=second),
        max_cash_age=timedelta(seconds=10),
        **kwargs,
    )


def test_current_cash_requires_complete_download_and_ignores_future_callbacks():
    lines = download()
    lines.append(update(3, "20261029:200;20261030:250"))
    pending = examine(lines, 1)
    assert pending["reason"] == "account_download_incomplete"
    assert pending["callback_prefix_sha256"] == sha256(b"".join(lines[:2])).hexdigest()
    result = examine(lines, 2)
    assert result["status"] == "current_balance_observed"
    assert result["observed_current_settled_cash"] == "100.25"
    assert result["balance_available_at_utc"] == (BASE + timedelta(seconds=2)).isoformat()
    assert result["future_cumulative_balances"] == [
        {"date": "2026-10-30", "balance": "250.25"},
        {"date": "2026-11-02", "balance": "175.25"},
    ]
    assert examine(lines, 3)["observed_current_settled_cash"] == "200"
    assert examine(lines, 14)["reason"] == "cash_value_stale"


@pytest.mark.parametrize(
    ("value", "reason"),
    [
        ("20261028:100;20261029:200", "current_session_date_not_confirmed"),
        ("20261030:200", "current_session_date_not_confirmed"),
        ("20261029:-1;20261030:200", "negative_current_settled_cash"),
        ("20261029:NaN", "invalid_dated_cash"),
        ("20261029:100;20261029:200", "invalid_dated_cash"),
        ("20261131:100", "invalid_dated_cash"),
    ],
)
def test_malformed_or_previous_day_cash_never_exposes_funding(value, reason):
    result = examine(download(value), 2)
    assert result["status"] == "unverified" and result["reason"] == reason
    assert "observed_current_settled_cash" not in result


def test_reset_or_mismatched_account_requires_a_fresh_pinned_download():
    lines = download()
    lines.extend(
        [
            update(3, "false", key="AccountReady", currency=""),
            update(4, "true", key="accountReady", currency=""),
            update(5, "20261029:500"),
            record(6, "subscription_started", account="different-synthetic-account"),
            record(7, "accountDownloadEnd", account="different-synthetic-account"),
            record(8, "subscription_started", account=ACCOUNT),
            update(9, "20261029:400"),
            record(10, "accountDownloadEnd", account=ACCOUNT),
            record(11, "disconnect"),
        ]
    )
    assert examine(lines, 5)["reason"] == "account_not_ready"
    assert examine(lines, 7)["reason"] == "account_identity_mismatch"
    assert examine(lines, 9)["reason"] == "account_download_incomplete"
    assert examine(lines, 10)["observed_current_settled_cash"] == "400"
    assert examine(lines, 11)["reason"] == "disconnected"


def test_currency_alias_and_aggregate_do_not_replace_the_securities_balance():
    lines = download()
    lines[1:2] = [
        update(1, "20261029:700", currency="BASE"),
        update(1, "20261029:800", currency="CAD"),
        update(1, "20261029:300", key=TOTAL_KEY),
    ]
    assert examine(lines, 2)["reason"] == "usd_dated_cash_not_observed"
    assert examine(lines, 2, balance_key=TOTAL_KEY)["observed_current_settled_cash"] == "300"


@pytest.mark.parametrize("restore", [1101, 1102])
def test_broker_connection_notice_requires_entire_new_cash_download(restore):
    lines = [
        *download(),
        record(3, "error", code=2104),
        record(4, "error", code=1100),
        record(5, "subscription_started", account=ACCOUNT),
        update(6, "20261029:999"),
        record(7, "accountDownloadEnd", account=ACCOUNT),
        record(8, "error", code=restore),
        update(9, "20261029:700"),
        record(10, "subscription_started", account=ACCOUNT),
        update(11, "900", key="BuyingPower"),
        update(11, "20261029:800", currency="BASE"),
        record(12, "accountDownloadEnd", account=ACCOUNT),
        update(13, "20261029:400.00"),
    ]
    assert examine(lines, 3.999999)["observed_current_settled_cash"] == "100.25"
    assert examine(lines, 4)["reason"] == "broker_connection_lost"
    assert examine(lines, 7)["reason"] == "broker_connection_lost"
    at_restore = examine(lines, 8)
    assert at_restore["last_account_notice"]["code"] == restore
    assert (
        at_restore["last_account_notice"]["received_at_utc"]
        == (BASE + timedelta(seconds=8)).isoformat()
    )
    assert examine(lines, 9)["reason"] == "fresh_account_download_required_after_restore"
    assert examine(lines, 11)["reason"] == "account_download_incomplete"
    no_usd = examine(lines, 12)
    assert no_usd["reason"] == "usd_dated_cash_not_observed"
    assert "observed_current_settled_cash" not in no_usd
    assert examine(lines, 13)["observed_current_settled_cash"] == "400.00"


@pytest.mark.parametrize(
    ("callback", "payload", "reason"),
    [
        ("connectionClosed", {}, "disconnected"),
        ("error", {"code": 1300}, "api_socket_reset"),
        ("error", {"code": 2100}, "account_subscription_interrupted"),
        ("error", {"code": 2101}, "account_subscription_interrupted"),
        ("error", {"code": 0}, "unclassified_ibkr_error"),
    ],
)
def test_native_callback_invalidates_cash_until_next_pinned_download(callback, payload, reason):
    lines = [
        *download(),
        record(3, callback, **payload),
        update(4, "20261029:500"),
        record(5, "subscription_started", account=ACCOUNT),
        update(6, "20261029:600"),
        record(7, "accountDownloadEnd", account=ACCOUNT),
    ]
    assert examine(lines, 3)["reason"] == reason
    assert examine(lines, 4)["reason"] == reason
    assert examine(lines, 6)["reason"] == "account_download_incomplete"
    assert examine(lines, 7)["observed_current_settled_cash"] == "600"


def test_cli_reports_only_the_pinned_account_cash_scope(tmp_path):
    capture = tmp_path / "callbacks.jsonl"
    capture.write_bytes(b"".join(download()))
    pin = tmp_path / "account-pin"
    pin.write_text(PIN)
    script = Path(__file__).resolve().parents[1] / "scripts/audit_ibkr_cash_updates.py"
    command = [
        sys.executable,
        str(script),
        "--callbacks",
        str(capture),
        "--account-pin-file",
        str(pin),
        "--max-cash-age-seconds",
        "10",
        "--as-of",
        (BASE + timedelta(seconds=2)).isoformat(),
    ]
    report = subprocess.run(command, check=True, capture_output=True, text=True, timeout=10)
    assert ACCOUNT not in report.stdout and PIN not in report.stdout
    assert json.loads(report.stdout)["observed_current_settled_cash"] == "100.25"
    pin.write_text("0" * 64)
    report = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert report.returncode == 3
    assert json.loads(report.stdout)["reason"] == "account_identity_mismatch"
