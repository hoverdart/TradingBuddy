"""Reproduce the supervised recovery drill and optionally read the pinned paper broker."""

import argparse
import fcntl
import json
import signal
import sqlite3
from contextlib import ExitStack, closing
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path

import check_paper_account_readiness as paper_account
from public_http_receipt import stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import MissingCredentials

CLIENT_ID = "tb-recovery-001"
ORDER_LOOKUP = "/orders:by_client_order_id"
ORDER_TERMS = ("client_order_id", "symbol", "side", "type", "time_in_force")
FILL_FIELDS = ("id", "order_id", "symbol", "side", "qty", "price")
EXPECTED_EVENTS = (
    "second_executor_denied",
    "submission_attempt",
    "broker_observation_before_kill",
    "executor_killed",
    "restart_verified",
)
UNFILLED_STATUSES = {"new", "accepted", "pending_new", "rejected"}
OPEN_STATUSES = (UNFILLED_STATUSES - {"rejected"}) | {"partially_filled"}
INCOMPLETE_TERMINAL_STATUSES = {"canceled", "expired"}


def checked(path):
    if _check(path, collection=True) != path:
        raise ValueError("Drill evidence path contains a symlink")
    return path


def verify(condition, message):
    if not condition:
        raise ValueError(message)


def query(path, statement):
    with closing(sqlite3.connect(checked(path).as_uri() + "?mode=ro", uri=True, timeout=0)) as db:
        return db.execute(statement).fetchall()


def snapshot(folder, fixture):
    supervisor = checked(folder / "supervisor.jsonl")
    database = checked(folder / "intent.sqlite")
    if not supervisor.exists() and not database.exists():
        return [], [], {}, None
    with ExitStack() as locks:
        for name in ("supervisor.lock", "executor.lock"):
            handle = locks.enter_context(checked(folder / name).open("rb"))
            fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
        raw = supervisor.read_bytes() if supervisor.exists() else b""
        verify(not raw or raw.endswith(b"\n"), "Supervisor journal ends in a partial record")
        supervision = [json.loads(line) for line in raw.splitlines()]
        sources = {supervisor.name: sha256(raw).hexdigest()} if supervisor.exists() else {}
        journal = []
        if database.exists():
            rows = query(database, "SELECT seq, kind, payload FROM events ORDER BY seq")
            verify(
                [row[0] for row in rows] == list(range(1, len(rows) + 1)),
                "Intent journal has a sequence gap",
            )
            journal = [(kind, json.loads(payload)) for _, kind, payload in rows]
            sources[database.name] = sha256(database.read_bytes()).hexdigest()
        requests = None
        if fixture and checked(folder / "broker.sqlite").exists():
            broker = folder / "broker.sqlite"
            requests = [row[0] for row in query(broker, "SELECT client_id FROM requests")]
            sources[broker.name] = sha256(broker.read_bytes()).hexdigest()
    return supervision, journal, sources, requests


def valid_order_state(status, shares, quantity):
    return (
        (status in UNFILLED_STATUSES and shares == 0)
        or (status == "partially_filled" and 0 < shares < quantity)
        or (status == "filled" and shares == quantity)
        or (status in INCOMPLETE_TERMINAL_STATUSES and 0 <= shares < quantity)
    )


def verify_recovery(saved, state, broker_id, previous=None):
    intent = saved["intent"]
    quantity, cap = Decimal(intent["qty"]), Decimal(intent["limit_price"])
    verify(state["broker_id"] == broker_id, "Recovery refers to a different broker order")
    fills = state["fills"]
    verify(isinstance(fills, dict), "Invalid list of committed fills")
    shares = cost = Decimal(0)
    for fill_id, fill in fills.items():
        size, price = Decimal(fill["qty"]), Decimal(fill["price"])
        verify(
            fill_id
            and fill["id"] == fill_id
            and fill["order_id"] == broker_id
            and (fill["symbol"], fill["side"]) == (intent["symbol"], intent["side"])
            and size.is_finite()
            and size > 0
            and price.is_finite()
            and 0 < price <= cap,
            "Recovery contains a fill inconsistent with the saved order",
        )
        shares += size
        cost += size * price
    status = state["status"]
    verify(
        shares == Decimal(state["filled_shares"])
        and quantity - shares == Decimal(state["unfilled_shares"])
        and Decimal(saved["cash"]) - cost == Decimal(state["cash"])
        and type(state["open_orders"]) is int
        and state["open_orders"] == int(status in OPEN_STATUSES)
        and state["entry_allowed"]
        is (shares == 0 and status in INCOMPLETE_TERMINAL_STATUSES | {"rejected"})
        and valid_order_state(status, shares, quantity),
        "Recovery quantities, balance, or order status do not reconcile",
    )
    if previous is not None:
        unchanged_fills = all(fills.get(key) == fill for key, fill in previous["fills"].items())
        verify(
            unchanged_fills
            and (
                previous["status"] in OPEN_STATUSES
                or (previous["status"] == status and len(previous["fills"]) == len(fills))
            ),
            "A later recovery changed committed fill or terminal evidence",
        )
    return shares


def read_broker_recovery(get, pin, saved, previous):
    account = get("/account")
    paper_account.verify_account_id(account, pin)
    order = get(ORDER_LOOKUP, params={"client_order_id": CLIENT_ID})
    orders = get("/orders", params={"status": "all", "limit": 2})
    positions = get("/positions")
    activities = get("/account/activities/FILL", params={"page_size": 100})
    verify(
        isinstance(orders, list) and len(orders) == 1 and isinstance(order, dict),
        "The broker book does not contain exactly one drill order",
    )
    intent = saved["intent"]
    order_fields = (
        *ORDER_TERMS,
        "id",
        "status",
        "qty",
        "limit_price",
        "filled_qty",
        "filled_avg_price",
    )
    verify(
        all(orders[0][key] == order[key] for key in order_fields)
        and all(order[key] == intent[key] for key in ORDER_TERMS)
        and Decimal(order["qty"]) == Decimal(intent["qty"])
        and Decimal(order["limit_price"]) == Decimal(intent["limit_price"]),
        "Broker lookup, order list, and saved intent disagree",
    )
    verify(
        isinstance(activities, list) and len(activities) < 100, "Broker fill history is incomplete"
    )
    fills = {row["id"]: {key: row[key] for key in FILL_FIELDS} for row in activities}
    verify(len(fills) == len(activities), "Broker fill history contains duplicate IDs")
    shares = Decimal(order["filled_qty"])
    status = order["status"]
    verify(isinstance(positions, list), "Invalid broker position list")
    exposure = [(row["symbol"], row["side"], Decimal(row["qty"])) for row in positions]
    expected = [(intent["symbol"], "long", shares)] if shares else []
    verify(exposure == expected, "Broker position disagrees with filled quantity")
    state = {
        "broker_id": order["id"],
        "cash": account["cash"],
        "status": status,
        "filled_shares": str(shares),
        "unfilled_shares": str(Decimal(intent["qty"]) - shares),
        "fills": fills,
        "open_orders": int(status in OPEN_STATUSES),
        "entry_allowed": shares == 0 and status in INCOMPLETE_TERMINAL_STATUSES | {"rejected"},
    }
    if shares:
        cost = sum(Decimal(row["qty"]) * Decimal(row["price"]) for row in fills.values())
        verify(
            abs(Decimal(order["filled_avg_price"]) - cost / shares) <= Decimal("0.000001"),
            "Broker average fill price disagrees with account activities",
        )
    verify_recovery(saved, state, previous["broker_id"], previous)
    return state


def broker_evidence(folder, sources, get, pin, saved=None, previous=None):
    started = datetime.now(UTC)
    if saved is None:
        first, second = paper_account.observe(get, pin), paper_account.observe(get, pin)
        lookup = get(ORDER_LOOKUP, params={"client_order_id": CLIENT_ID}, allow_missing=True)
        verify(
            lookup is None
            and paper_account.compare(first, second)["status"] == "matching_empty_observations",
            "Empty paper broker evidence disagrees with the local journal",
        )
        result = {"status": "matching_empty_broker_book", "visible_orders": 0, "fill_records": 0}
    else:
        first = read_broker_recovery(get, pin, saved, previous)
        second = read_broker_recovery(get, pin, saved, previous)
        verify(first == second, "Broker state changed between the two recovery reads")
        result = {
            "status": "matching_broker_recovery",
            "visible_orders": 1,
            "fill_records": len(second["fills"]),
            "broker_order_status": second["status"],
            "current_filled_quantity": second["filled_shares"],
            "matching_broker_state_sha256": sha256(
                json.dumps(second, sort_keys=True).encode()
            ).hexdigest(),
        }
    verify(
        snapshot(folder, False)[2] == sources, "Local drill journals changed during broker reads"
    )
    return {
        "independent_broker_read": True,
        "broker_evidence": {
            **result,
            "started_at_utc": started.isoformat(),
            "completed_at_utc": datetime.now(UTC).isoformat(),
        },
    }


def audit(folder, expected_account, *, fixture, broker_get=None):
    verify(not fixture or broker_get is None, "The paper broker cannot be used to verify a fixture")
    folder = checked(folder.expanduser().absolute())
    supervision, journal, sources, requests = snapshot(folder, fixture)
    names = [item["event"] for item in supervision]
    intents = [row for kind, row in journal if kind == "intent"]
    report = {
        "source": "synthetic_fixture" if fixture else "local_paper_journals",
        "sources_sha256": sources,
        "intent_records": len(intents),
        "submission_attempts_in_supervisor": names.count("submission_attempt"),
        "independent_broker_read": False,
    }
    if not intents and all(name == "ALERT" for name in names):
        verify(
            all(kind == "alert" for kind, _ in journal), "Recovery exists without a saved intent"
        )
        verify(not requests, "Fixture broker shows a submission without a saved intent")
        if broker_get is not None:
            report.update(broker_evidence(folder, sources, broker_get, expected_account))
        return {**report, "status": "awaiting_submission"}
    if "restart_verified" not in names:
        return {**report, "status": "incomplete_drill"}

    offset = names.index("second_executor_denied") if "second_executor_denied" in names else 0
    verify(
        all(name == "ALERT" for name in names[:offset])
        and tuple(names[offset:]) == EXPECTED_EVENTS,
        "Supervisor journal does not show exactly one completed fault sequence",
    )
    verify(len(intents) == 1, "Exactly one committed intent is required")
    saved = intents[0]
    intent = saved["intent"]
    saved_cash, limit = Decimal(saved["cash"]), Decimal(intent["limit_price"])
    verify(saved["account"] == expected_account, "Saved intent does not match the selected account")
    verify(
        (intent["symbol"], intent["side"], intent["type"], intent["time_in_force"])
        == ("XLF", "buy", "limit", "ioc")
        and intent["client_order_id"] == CLIENT_ID
        and Decimal(intent["qty"]) == 2
        and saved_cash.is_finite()
        and 0 < limit <= min(Decimal(75), saved_cash / 2),
        "Unexpected terms in the saved drill intent",
    )
    _, submitted, observed, killed, completed = supervision[offset:]
    verify(submitted["client_order_id"] == intent["client_order_id"], "Submission ID mismatch")
    if fixture:
        verify(
            requests == [intent["client_order_id"]],
            "Fixture broker shows a different request count or ID",
        )
    clocks = [stamp(item["utc"]) for item in supervision[offset:]]
    journal_clocks = [stamp(row["at"]) for _, row in journal]
    verify(
        clocks == sorted(clocks)
        and journal_clocks == sorted(journal_clocks)
        and stamp(saved["at"]) <= clocks[0],
        "Fault sequence clocks are out of order",
    )
    verify(
        all(
            type(killed[field]) is int and killed[field] == value
            for field, value in (("exit_code", -signal.SIGKILL), ("acknowledgments_delivered", 0))
        )
        and all(
            type(completed[field]) is int and completed[field] == value
            for field, value in (
                ("executor_exit", -signal.SIGKILL),
                ("submission_requests", 1),
                ("duplicate_submissions", 0),
            )
        ),
        "The executor kill, withheld acknowledgement, or submission totals are unverified",
    )
    states = [row for kind, row in journal if kind == "reconciled"]
    before = [row for row in states if stamp(row["at"]) <= clocks[-1]]
    verify(
        len(before) == 2
        and clocks[-2] <= stamp(before[0]["at"]) <= stamp(before[1]["at"])
        and all(
            kind in {"intent", "reconciled"}
            or (kind == "alert" and stamp(row["at"]) < stamp(saved["at"]))
            for kind, row in journal
        ),
        "Two committed post-kill recoveries could not be established",
    )
    for row, key in zip(before, ("first_recovery", "latest_recovery"), strict=True):
        verify(
            {name: value for name, value in row.items() if name != "at"} == completed[key],
            "Supervisor recovery differs from the committed intent journal",
        )
    observed_shares = Decimal(observed["filled_qty"])
    broker_id = observed["broker_id"]
    verify(
        isinstance(broker_id, str)
        and broker_id
        and observed_shares.is_finite()
        and valid_order_state(observed["status"], observed_shares, Decimal(intent["qty"])),
        "Pre-kill quantity or ID contradicts the broker observation",
    )
    partial = observed["status"] == "partially_filled"
    previous = None
    for row in states:
        state = {key: value for key, value in row.items() if key != "at"}
        shares = verify_recovery(saved, state, broker_id, previous)
        verify(shares >= observed_shares, "Recovery lost shares observed before the kill")
        previous = state
    expected = (
        "partial_fill_crash_reconciled"
        if partial
        else "inconclusive_no_partial_fill_observed_at_kill"
    )
    verify(
        completed["status"] == expected,
        "Supervisor verdict disagrees with the pre-kill order state",
    )
    if broker_get is not None:
        report.update(
            broker_evidence(folder, sources, broker_get, expected_account, saved, previous)
        )
    return {
        **report,
        "status": "partial_fill_recovery_reproduced" if partial else "no_partial_fill_observed",
        "committed_recoveries": len(states),
        "observed_fill_quantity": str(observed_shares),
        "fixture_broker_requests": len(requests) if fixture else None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fixture-dir", type=Path, help="Audit an explicit fake-broker drill")
    mode.add_argument(
        "--verify-broker", action="store_true", help="Cross-check with read-only Alpaca paper GETs"
    )
    args = parser.parse_args()
    try:
        if args.fixture_dir:
            report = audit(args.fixture_dir, "fake-dedicated", fixture=True)
        else:
            pin = paper_account.load_account_pin()
            folder = paper_account.PIN_PATH.parent / pin
            if args.verify_broker:
                with paper_account.paper_get() as get:
                    report = audit(folder, pin, fixture=False, broker_get=get)
            else:
                report = audit(folder, pin, fixture=False)
    except BlockingIOError:
        print(json.dumps({"status": "drill_journal_busy"}))
        return 3
    except (MissingCredentials, OSError, sqlite3.Error) as error:
        print(json.dumps({"status": "unverifiable", "detail": type(error).__name__}))
        return 2
    except (InvalidOperation, KeyError, TypeError, ValueError) as error:
        print(json.dumps({"status": "unverifiable", "detail": str(error)}))
        return 2
    print(json.dumps(report, sort_keys=True))
    return 0 if report["status"] == "partial_fill_recovery_reproduced" else 3


if __name__ == "__main__":
    raise SystemExit(main())
