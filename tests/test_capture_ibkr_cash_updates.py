import json
import stat
import subprocess
import sys
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from types import ModuleType
from zoneinfo import ZoneInfo

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import capture_ibkr_cash_updates as capture  # noqa: E402

ACCOUNT = "synthetic-cash-account"
OTHER = "other-synthetic-account"
PIN = sha256(ACCOUNT.encode()).hexdigest()


@pytest.mark.parametrize(
    ("mode", "transport", "reason", "subscribed"),
    [
        ("complete", "download_received", None, True),
        ("reversed_handshake", "download_received", None, True),
        ("no_handshake", "reader_stopped", "subscription_not_observed", False),
        ("missing_pin", "account_pin_missing_or_ambiguous", "subscription_not_observed", False),
        ("ambiguous_pin", "account_pin_missing_or_ambiguous", "subscription_not_observed", False),
        ("wrong_account", "callback_account_unverified", "account_download_incomplete", True),
        ("disconnected", "disconnected", "disconnected", True),
        ("wrong_currency", "download_received", "usd_dated_cash_not_observed", True),
        ("unready", "download_received", "account_not_ready", True),
    ],
)
def test_capture_pins_subscription_and_audits_private_callback_bytes(
    monkeypatch, tmp_path, capsys, mode, transport, reason, subscribed
):
    calls = []
    pin_path = tmp_path / "account-pin"
    pin_path.write_text(PIN)
    day = datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d")

    class Wrapper:
        pass

    class Client:
        def __init__(self, wrapper):
            self.wrapper = wrapper

        def connect(self, host, port, client_id):
            calls.append(("connect", host, port, client_id))

        def isConnected(self):
            return True

        def run(self):
            self.wrapper.error(-1, 1, 2104, "fixture farm notice")
            accounts = {"missing_pin": OTHER, "ambiguous_pin": f"{ACCOUNT},{ACCOUNT}"}.get(
                mode, f"{OTHER},{ACCOUNT}"
            )
            if mode == "reversed_handshake":
                self.wrapper.nextValidId(990000)
                assert len(calls) == 1
                self.wrapper.managedAccounts(accounts)
            else:
                self.wrapper.managedAccounts(accounts)
                assert len(calls) == 1
                if mode != "no_handshake":
                    self.wrapper.nextValidId(990000)

        def reqAccountUpdates(self, subscribe, account):
            calls.append(("account_updates", subscribe, account))
            self.wrapper.updateAccountValue("UnrealizedPnL", "888.19", "USD", account)
            if mode == "unready":
                self.wrapper.updateAccountValue("AccountReady", "false", "", account)
            self.wrapper.updateAccountValue(
                capture.SECURITIES_KEY,
                f"{day}:752.31",
                "BASE" if mode == "wrong_currency" else "USD",
                OTHER if mode == "wrong_account" else account,
            )
            if mode == "disconnected":
                self.wrapper.connectionClosed()
            self.wrapper.accountDownloadEnd(account)

        def disconnect(self):
            calls.append(("disconnect",))
            self.wrapper.connectionClosed()

    sdk = ModuleType("ibapi")
    client_module = ModuleType("ibapi.client")
    wrapper_module = ModuleType("ibapi.wrapper")
    client_module.EClient = Client
    wrapper_module.EWrapper = Wrapper
    for module in (sdk, client_module, wrapper_module):
        monkeypatch.setitem(sys.modules, module.__name__, module)
    monkeypatch.setattr(capture, "version", lambda name: "test-sdk")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "capture_ibkr_cash_updates.py",
            "--root",
            str(tmp_path),
            "--account-pin-file",
            str(pin_path),
            "--port",
            "7497",
            "--client-id",
            "78",
            "--max-cash-age-seconds",
            "60",
        ],
    )
    result = capture.main()
    assert result == (0 if reason is None else 3)
    account_calls = [("account_updates", True, ACCOUNT)] if subscribed else []
    assert calls == [("connect", "127.0.0.1", 7497, 78), *account_calls, ("disconnect",)]

    (directory,) = (tmp_path / capture.ARCHIVE).iterdir()
    raw_path = directory / "callbacks.jsonl"
    raw = raw_path.read_bytes()
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(raw_path.stat().st_mode) == 0o600
    manifest = (directory / "manifest.json").read_bytes()
    published = json.loads((directory / "manifest.publication.json").read_bytes())
    assert published["report_sha256"] == sha256(manifest).hexdigest()
    info = json.loads(manifest)
    assert info["callbacks_sha256"] == sha256(raw).hexdigest()
    assert info["callback_count"] == len(raw.splitlines())
    assert (info["transport_status"], info["reason"]) == (transport, reason)
    assert OTHER.encode() not in raw and b"888.19" not in raw
    console = capsys.readouterr().out
    for text in (ACCOUNT, OTHER, "752.31", PIN):
        assert text.encode() not in manifest and text not in console

    if result == 0:
        completed = datetime.fromisoformat(info["completed_at_utc"])
        assert completed.tzinfo == UTC
        audit = subprocess.run(
            [
                sys.executable,
                str(Path(capture.__file__).with_name("audit_ibkr_cash_updates.py")),
                "--callbacks",
                str(raw_path),
                "--account-pin-file",
                str(pin_path),
                "--max-cash-age-seconds",
                "60",
                "--as-of",
                completed.isoformat(),
            ],
            check=True,
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert json.loads(audit.stdout)["observed_current_settled_cash"] == "752.31"
