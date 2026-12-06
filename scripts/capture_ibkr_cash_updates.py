"""Capture one pinned IBKR account download from a local read-only TWS API session."""

import argparse
import json
import os
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from importlib.metadata import version
from pathlib import Path
from queue import Empty, Queue
from re import fullmatch
from tempfile import mkdtemp
from threading import Thread
from time import monotonic

from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report

from tradingbuddy.data.access import _check
from tradingbuddy.research.ibkr_cash_evidence import (
    SECURITIES_KEY,
    TOTAL_KEY,
    account_notice,
    examine_cash_updates,
)

ARCHIVE = Path("data/quarantine/ibkr-cash-account-downloads")


def event(callback, **payload):
    return {"received_at_utc": datetime.now(UTC).isoformat(), "callback": callback, **payload}


def broker_client(client_type, wrapper_type, events, pin, deadline):
    class AccountClient(wrapper_type, client_type):
        def __init__(self):
            wrapper_type.__init__(self)
            client_type.__init__(self, self)
            self._api_ready = False
            self._managed_accounts = None
            self._pinned_account = None
            self._capture_finished = False

        def _subscribe(self):
            if (
                self._capture_finished
                or self._pinned_account is not None
                or not self._api_ready
                or self._managed_accounts is None
                or monotonic() >= deadline
            ):
                return
            matches = [
                code
                for code in self._managed_accounts
                if code and compare_digest(sha256(code.encode()).hexdigest(), pin)
            ]
            if len(matches) != 1:
                self._stop("account_pin_missing_or_ambiguous")
                return
            (self._pinned_account,) = matches
            events.put(event("subscription_started", account=self._pinned_account))
            self.reqAccountUpdates(True, self._pinned_account)

        def _stop(self, reason):
            self._capture_finished = True
            events.put(event("capture_stopped", reason=reason))

        def _account_event(self, callback, account, **payload):
            if self._capture_finished:
                return
            if self._pinned_account is None or account != self._pinned_account:
                self._stop("callback_account_unverified")
                return
            if callback == "accountDownloadEnd":
                self._capture_finished = True
            events.put(event(callback, account=account, **payload))

        def nextValidId(self, orderId):
            self._api_ready = True
            self._subscribe()

        def managedAccounts(self, accountsList):
            self._managed_accounts = accountsList.split(",")
            self._subscribe()

        def updateAccountValue(self, key, val, currency, accountName):
            if key.casefold() == "accountready" or key in {SECURITIES_KEY, TOTAL_KEY}:
                self._account_event(
                    "updateAccountValue", accountName, key=key, value=val, currency=currency
                )

        def accountDownloadEnd(self, accountName):
            self._account_event("accountDownloadEnd", accountName)

        def connectionClosed(self):
            if not self._capture_finished:
                events.put(event("connectionClosed"))
                self._stop("disconnected")

        def error(self, reqId, errorTime, errorCode, errorString, advancedOrderRejectJson=""):
            if not self._capture_finished:
                events.put(event("error", code=errorCode))
                if reason := account_notice(errorCode):
                    self._stop(reason)

    return AccountClient()


def read_callbacks(client, events, port, client_id):
    try:
        client.connect("127.0.0.1", port, client_id)
        if client.isConnected():
            client.run()
    except Exception:
        events.put(event("capture_stopped", reason="reader_failed"))
    else:
        events.put(event("capture_stopped", reason="reader_stopped"))


def collect_download(events, cutoff):
    rows = []
    while True:
        remaining = cutoff - monotonic()
        if remaining <= 0:
            return rows, "download_timed_out"
        try:
            row = events.get(timeout=remaining)
        except Empty:
            return rows, "download_timed_out"
        if row["callback"] == "capture_stopped":
            return rows, row["reason"]
        rows.append(row)
        if row["callback"] == "accountDownloadEnd":
            return rows, "download_received"


def capture(root, pin, port, client_id, timeout, max_cash_age):
    from ibapi.client import EClient
    from ibapi.wrapper import EWrapper

    sdk_version = version("ibapi")
    archive = checked(root / ARCHIVE)
    archive.mkdir(mode=0o700, parents=True, exist_ok=True)
    started = datetime.now(UTC)
    folder = Path(mkdtemp(prefix=f"{started:%Y%m%dT%H%M%S%fZ}-", dir=archive))
    events = Queue()
    deadline = monotonic() + timeout
    client = broker_client(EClient, EWrapper, events, pin, deadline)
    reader = Thread(target=read_callbacks, args=(client, events, port, client_id), daemon=True)
    reader.start()
    try:
        rows, transport = collect_download(events, deadline)
    finally:
        client.disconnect()
    finished = datetime.now(UTC)
    path = folder / "callbacks.jsonl"
    lines = [(json.dumps(row, sort_keys=True) + "\n").encode() for row in rows]
    # The file resides in a freshly created 0700 directory and can contain account data.
    with open(path, "xb", opener=private_open) as stream:
        stream.writelines(lines)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        audit = examine_cash_updates(
            lines, account_pin=pin, as_of=finished, max_cash_age=timedelta(seconds=max_cash_age)
        )
    except ValueError:
        audit = {"status": "unverified", "reason": "callback_evidence_invalid"}
    publish_timed_report(
        folder / "manifest.json",
        {
            "scope": "ibkr_read_only_cash_download_v1",
            "sdk_version": sdk_version,
            "endpoint": f"127.0.0.1:{port}",
            "balance_key": SECURITIES_KEY,
            "currency": "USD",
            "started_at_utc": started.isoformat(),
            "completed_at_utc": finished.isoformat(),
            "max_cash_age_seconds": max_cash_age,
            "timeout_seconds": timeout,
            "callback_count": len(lines),
            "callbacks_sha256": sha256(b"".join(lines)).hexdigest(),
            "transport_status": transport,
            "status": audit["status"],
            "reason": audit.get("reason"),
        },
    )
    print(f"{transport} | {audit['status']} | capture={folder.name}")
    return (
        0
        if transport == "download_received" and audit["status"] == "current_balance_observed"
        else 3
    )


def private_open(path, flags):
    return os.open(path, flags, mode=0o600)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--account-pin-file", required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--client-id", required=True, type=int)
    parser.add_argument("--timeout-seconds", type=int, default=15)
    parser.add_argument("--max-cash-age-seconds", required=True, type=int)
    args = parser.parse_args()
    if not 0 < args.port <= 65535 or not 0 < args.client_id < 2**31:
        parser.error("An explicit TCP port and nonzero client ID are required")
    if min(args.timeout_seconds, args.max_cash_age_seconds) <= 0:
        parser.error("Timeout and cash age limits must be positive")
    try:
        root = checked(args.root)
        if not root.is_dir():
            raise ValueError("Private deployment directory does not exist")
        pin = _check(args.account_pin_file, collection=True).read_text().strip()
        if fullmatch(r"[0-9a-f]{64}", pin) is None:
            raise ValueError("Expected a full SHA-256 account pin")
        return capture(
            root, pin, args.port, args.client_id, args.timeout_seconds, args.max_cash_age_seconds
        )
    except ModuleNotFoundError:
        parser.exit(3, "The official IBKR Python SDK and its dependencies are required\n")
    except (OSError, ValueError) as error:
        parser.exit(3, f"IBKR capture unavailable: {error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
