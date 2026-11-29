"""Run one crash drill. Paper submission is available only at a foreground terminal."""

import argparse
import json
import multiprocessing
import os
import signal
import sys
import time
from decimal import Decimal
from pathlib import Path

from .brokers import AlpacaPaper, FakeBroker
from .recovery import CLIENT_ID, Blocked, exclusive, execute, iso_now, require

CTX = multiprocessing.get_context("spawn")


def broker_for(mode, folder):
    return FakeBroker(folder) if mode == "fake" else AlpacaPaper()


def worker(mode, folder, pipe, start):
    def submit(order):
        pipe.send(("submit", order))
        # The supervisor owns this end-to-end transport fault. No ack is delivered.
        pipe.recv()

    try:
        outcome = execute(folder, broker_for(mode, folder), submit, start=start)
        pipe.send(("recovered", outcome))
    except Exception as exc:
        pipe.send(("blocked", str(exc)))
    finally:
        pipe.close()


def launch(mode, folder, start):
    peer, child = CTX.Pipe()
    proc = CTX.Process(target=worker, args=(mode, folder, child, start), daemon=True)
    proc.start()
    child.close()
    return proc, peer


def receive(peer, timeout=35):
    require(peer.poll(timeout), "executor timed out")
    return peer.recv()


def reap(proc, peer):
    proc.join(timeout=0.2)
    if proc.is_alive():
        proc.kill()
    proc.join(timeout=5)
    peer.close()


def recover(mode, folder):
    proc, peer = launch(mode, folder, False)
    try:
        kind, result = receive(peer)
        require(kind == "recovered", str(result))
        return result
    finally:
        reap(proc, peer)


def record(folder, event, **details):
    payload = {"event": event, "utc": iso_now(), **details}
    with (folder / "supervisor.jsonl").open("a") as out:
        out.write(json.dumps(payload, sort_keys=True) + "\n")
        out.flush()
        os.fsync(out.fileno())
    return payload


def run(mode, folder):
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    with exclusive(folder / "supervisor.lock"):
        return run_locked(mode, folder)


def run_locked(mode, folder):
    broker = broker_for(mode, folder)
    proc, peer = launch(mode, folder, True)
    attempted = False
    try:
        kind, order = receive(peer)
        if kind == "recovered":
            return {"status": "previous_intent_reconciled", "new_submissions": 0, "state": order}
        require(kind == "submit", str(order))
        standby, other = launch(mode, folder, True)
        try:
            require(
                receive(other) == ("blocked", "second executor denied"), "executor fence failed"
            )
        finally:
            reap(standby, other)
        record(folder, "second_executor_denied")
        record(folder, "submission_attempt", client_order_id=order["client_order_id"])
        attempted = True
        broker.submit(order)
        # Independent by-client-ID observation, never forwarded to the executor.
        cutoff = time.monotonic() + 12
        observed = None
        while time.monotonic() < cutoff:
            observed = broker.lookup(CLIENT_ID)
            if observed and observed["status"] not in {"new", "accepted", "pending_new"}:
                break
            time.sleep(0.15)
        require(observed is not None, "broker acceptance unresolved")
        record(
            folder,
            "broker_observation_before_kill",
            status=observed["status"],
            filled_qty=observed["filled_qty"],
            broker_id=observed["id"],
        )
        proc.kill()
        proc.join(5)
        require(proc.exitcode == -signal.SIGKILL, "executor did not terminate by SIGKILL")
        record(folder, "executor_killed", exit_code=proc.exitcode, acknowledgments_delivered=0)
    except Exception as exc:
        if attempted:
            # A lost HTTP response leaves submission ambiguous. Stop the executor
            # and immediately try the same read-only startup path.
            reap(proc, peer)
            record(folder, "submission_or_observation_uncertain", reason=str(exc))
            state = recover(mode, folder)
            record(folder, "read_only_recovery_after_error", state=state)
            raise Blocked("fault sequence incomplete; existing intent reconciled") from exc
        raise
    finally:
        reap(proc, peer)
    state = recover(mode, folder)
    # A repeat invocation also has to be read-only.
    again = recover(mode, folder)
    require(
        state["broker_id"] == again["broker_id"] == observed["id"]
        and Decimal(again["filled_shares"])
        >= Decimal(state["filled_shares"])
        >= Decimal(observed["filled_qty"]),
        "restart contradicts broker observation",
    )
    if mode == "fake":
        require(
            state == again and broker.count() == 1, "repeat recovery or submission count mismatch"
        )
    status = (
        "partial_fill_crash_reconciled"
        if observed["status"] == "partially_filled"
        and 0 < Decimal(observed["filled_qty"]) < Decimal(order["qty"])
        else "inconclusive_no_partial_fill_observed_at_kill"
    )
    result = record(
        folder,
        "restart_verified",
        status=status,
        first_recovery=state,
        latest_recovery=again,
        submission_requests=1,
        duplicate_submissions=0,
        executor_exit=-signal.SIGKILL,
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["fake", "paper"])
    parser.add_argument("action", choices=["drill", "recover", "preflight"])
    parser.add_argument("--fixture-dir", type=Path, help="Fake broker state directory")
    args = parser.parse_args()
    if args.mode == "paper" and args.fixture_dir:
        parser.error("Paper state is account-scoped")
    if args.mode == "paper":
        try:
            folder = AlpacaPaper.STATE_DIR / AlpacaPaper.account_pin()
        except (OSError, Blocked) as exc:
            parser.exit(2, f"ALERT: {exc}\n")
    else:
        folder = (args.fixture_dir or Path("data/recovery-fake")).resolve()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    try:
        if args.action == "preflight":
            broker = broker_for(args.mode, folder)
            book = broker.book()
            health = broker.health()
            result = {
                "account": book["account"],
                "positions": len(book["positions"]),
                "orders": len(book["orders"]),
                "activities": len(book["fills"]),
                "health": health,
            }
        elif args.action == "recover":
            result = recover(args.mode, folder)
        else:
            if args.mode == "paper":
                require(
                    sys.stdin.isatty() and os.tcgetpgrp(0) == os.getpgrp(),
                    "supervised paper drill requires a foreground terminal",
                )
            result = run(args.mode, folder)
        print(json.dumps(result, indent=2))
        return 3 if result.get("status", "").startswith("inconclusive_") else 0
    except Exception as exc:
        print(
            json.dumps(record(folder, "ALERT", entry_allowed=False, reason=str(exc))),
            file=sys.stderr,
        )
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
