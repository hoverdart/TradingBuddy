import json
import select
import signal
import sqlite3
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from dataclasses import asdict, replace
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from threading import Barrier

import pandas as pd
import pytest

from buddycore.accounting import CashAccount, CashCredit, Position
from buddycore.confirmed_cash import ConfirmationRequiredCashAccount
from buddycore.contracts import Fill, MarketObservation, Quote
from buddycore.halt import HaltJournal, HealthSample, _evidence_digest
from buddycore.risk import EntryLimits, EntryRequest, size_entry
from tradingbuddy.data.access import RestrictedDataError
from tradingbuddy.research import settlement_calendar
from tradingbuddy.research.alpaca_trading_status import StatusReceipt
from tradingbuddy.research.distribution_rehearsal import EASTERN
from tradingbuddy.research.limit_rehearsal import BrokerLimitOrder, OrderUpdate
from tradingbuddy.research.spy_allocation_rehearsal import (
    SYMBOL,
    AllocationAccount,
    AllocationArm,
    AllocationTarget,
    rehearse_spy_allocations,
)
from tradingbuddy.research.synthetic_order_journal import (
    SyntheticLimitFixture,
    SyntheticOrderJournal,
)
from tradingbuddy.research.synthetic_order_reconciliation import (
    SyntheticAccountSnapshot,
    SyntheticOpenOrder,
    SyntheticSaleSettlement,
    reconcile_recovered_order,
)
from tradingbuddy.research.synthetic_resume_readiness import (
    check_synthetic_resume,
    verify_synthetic_resume_sources,
)
from tradingbuddy.research.synthetic_shutdown import (
    SyntheticShutdownCheck,
    _payload_sha256,
    _receipt_name,
    check_synthetic_shutdown,
    latest_synthetic_shutdown_check,
)

DECISION = datetime(2027, 2, 1, 14, 32, tzinfo=UTC)
ORDER_ID = "synthetic-spy:2027-02-01:variable"
BROKER_ID = "synthetic-broker-order-702"
RUN = "synthetic-restart"


@pytest.fixture
def opening():
    preceding = AllocationAccount(CashAccount(session_date=date(2027, 1, 29), settled_cash=505))
    target = AllocationTarget(
        event_time=DECISION,
        available_at=DECISION,
        session_date=DECISION.date(),
        weight=1,
    )
    quote = MarketObservation(
        event_time=DECISION,
        available_at=DECISION,
        session_date=DECISION.date(),
        instrument_id=SYMBOL,
        symbol=SYMBOL,
        feed="synthetic",
        exchange_timestamp=DECISION,
        received_time=DECISION,
        retrieval_time=DECISION,
        availability_basis="observed_receipt",
        vendor_response_hash="synthetic-quote",
        adjustment="raw",
        quote=Quote(timestamp=DECISION, bid=99, ask=101, bid_size=4, ask_size=4),
    )
    plan = rehearse_spy_allocations(
        {"variable": AllocationArm(preceding, target)},
        decision_at=DECISION,
        decision_quote=quote,
        fill_quote=None,
        as_of=DECISION,
        expires_at=DECISION + timedelta(seconds=5),
        max_quote_age=timedelta(seconds=2),
        limit_evidence={"variable": []},
    )["variable"]
    return SyntheticLimitFixture(
        opening=plan.account,
        intent=plan.order.intent,
        close_at=DECISION.replace(hour=21, minute=0),
        settles_on=date(2027, 2, 2),
    )


def update(action, event_delta, receipt_delta):
    return OrderUpdate(
        event_id=f"fixture-{action}",
        client_order_id=ORDER_ID,
        action=action,
        event_time=DECISION + timedelta(milliseconds=event_delta),
        available_at=DECISION + timedelta(milliseconds=receipt_delta),
        session_date=DECISION.date(),
    )


@pytest.fixture
def partial_fill():
    return Fill(
        fill_id="synthetic-partial-1",
        broker_order_id=ORDER_ID,
        symbol=SYMBOL,
        quantity=1,
        price=100,
        fees=0,
        quote_at_decision=None,
        quote_at_submission=None,
        quote_at_fill=None,
        slippage=None,
        remaining_quantity=3,
        event_time=DECISION + timedelta(milliseconds=300),
        available_at=DECISION + timedelta(milliseconds=400),
        session_date=DECISION.date(),
    )


def broker_order(intent, order_id=BROKER_ID):
    return BrokerLimitOrder(
        order_id=order_id,
        symbol=intent.symbol,
        side=intent.side,
        order_type=intent.order_type,
        quantity=intent.quantity,
        limit_price=intent.price_constraint,
    )


@pytest.mark.parametrize("require_broker_order", [False, True])
def test_fresh_process_rebuilds_partial_fill_and_reservation_after_writer_is_killed(
    tmp_path, opening, partial_fill, require_broker_order
):
    path = tmp_path / "rehearsal.sqlite3"
    activation = update("activate", 100, 100)
    cancellation = update("cancel", 5000, 5300)
    if require_broker_order:
        opening = opening.model_copy(update={"require_broker_order": True})
        binding = broker_order(opening.intent)
        activation = update("activate", 100, 350).model_copy(update={"broker_order": binding})
        cancellation = cancellation.model_copy(update={"broker_order": binding})
        partial_fill = partial_fill.model_copy(update={"broker_order_id": binding.order_id})
    writer_code = """
import sys
from pathlib import Path
from threading import Event
from buddycore.contracts import Fill
from tradingbuddy.research.limit_rehearsal import OrderUpdate
from tradingbuddy.research.synthetic_order_journal import (
    SyntheticLimitFixture,
    SyntheticOrderJournal,
)

fixture = SyntheticLimitFixture.model_validate_json(sys.argv[3])
journal = SyntheticOrderJournal.initialize(Path(sys.argv[1]), sys.argv[2], fixture)
assert journal.append(OrderUpdate.model_validate_json(sys.argv[4]))
assert journal.append(Fill.model_validate_json(sys.argv[5]))
print('committed', flush=True)
Event().wait()
"""
    writer = subprocess.Popen(
        [
            sys.executable,
            "-c",
            writer_code,
            str(path),
            RUN,
            opening.model_dump_json(),
            activation.model_dump_json(),
            partial_fill.model_dump_json(),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert select.select([writer.stdout], [], [], 10)[0], "Writer never reported its commit"
        assert writer.stdout.readline().strip() == "committed"
        assert writer.poll() is None
    finally:
        if writer.poll() is None:
            writer.kill()
        writer.communicate(timeout=10)
    assert writer.returncode == -signal.SIGKILL

    reader_code = """
import json
import sys
from datetime import timedelta
from pathlib import Path
from buddycore.contracts import Fill
from tradingbuddy.research.limit_rehearsal import OrderUpdate
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal
from tradingbuddy.research.synthetic_order_reconciliation import (
    SyntheticAccountSnapshot, SyntheticOpenOrder, reconcile_recovered_order,
)

journal = SyntheticOrderJournal(Path(sys.argv[1]), sys.argv[2])
fill = Fill.model_validate_json(sys.argv[3])
cancel = OrderUpdate.model_validate_json(sys.argv[4])
def view(cutoff):
    wallet, (order,), fills = journal.replay(cutoff)
    return [
        wallet.shares,
        str(wallet.cash.settled_cash),
        str(order.reserved_cash),
        len(fills),
        order.status,
    ]

def account_snapshot(at, reserved, orders):
    return SyntheticAccountSnapshot(
        run_id=sys.argv[2], complete=True, session_date=at.date(),
        event_time=at, available_at=at + timedelta(milliseconds=10),
        held_shares=1, settled_cash=405, reserved_cash=reserved,
        pending_sale_credits=(), open_orders=orders,
    )

def check(snapshot, cutoff):
    state = reconcile_recovered_order(
        journal, snapshot, as_of=cutoff, max_snapshot_age=timedelta(seconds=10)
    )
    return [state.reconciled, state.ready_for_new_decision, state.reasons]

before = view(fill.event_time)
recovered = view(fill.available_at)
deduplicated = not journal.append(fill)
remaining = SyntheticOpenOrder(
    client_order_id=cancel.client_order_id, side='buy', remaining_shares=3, limit_price=101,
    broker_order_id=cancel.broker_order.order_id if cancel.broker_order else None,
)
reported = account_snapshot(fill.available_at, 303, (remaining,))
open_check = check(reported, reported.available_at)
assert journal.append(cancel)
cancel_in_flight = view(cancel.event_time)
after = view(cancel.available_at)
past_snapshot = check(reported, cancel.available_at)
fresh = account_snapshot(cancel.available_at, 0, ())
clear = check(fresh, fresh.available_at)
print(json.dumps([
    before, recovered, deduplicated, cancel_in_flight, after, open_check, past_snapshot, clear
]))
"""
    reader = subprocess.run(
        [
            sys.executable,
            "-c",
            reader_code,
            str(path),
            RUN,
            partial_fill.model_dump_json(),
            cancellation.model_dump_json(),
        ],
        capture_output=True,
        text=True,
        timeout=10,
        check=True,
    )
    assert json.loads(reader.stdout) == [
        [0, "505", "0", 0, "planned"] if require_broker_order else [0, "505", "404", 0, "open"],
        [1, "405", "303", 1, "open"],
        True,
        [1, "405", "303", 1, "open"],
        [1, "405", "0", 1, "cancelled"],
        [True, False, ["open_order_present"]],
        [False, False, ["journal_advanced_after_snapshot"]],
        [True, True, []],
    ]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_order_recovery_rejects_lookalike_ids_and_late_broker_activation(
    tmp_path, opening, partial_fill
):
    path = tmp_path / "exact-order.sqlite3"
    fixture = opening.model_copy(update={"require_broker_order": True})
    journal = SyntheticOrderJournal.initialize(path, RUN, fixture)
    binding = broker_order(fixture.intent)
    partial_fill = partial_fill.model_copy(
        update={"available_at": DECISION + timedelta(milliseconds=5200)}
    )
    no_ack = update("activate", 100, 5100)
    activation = no_ack.model_copy(update={"broker_order": binding})
    with pytest.raises(ValueError, match="identity evidence"):
        journal.append(no_ack)
    with pytest.raises(ValueError, match="unknown instruction"):
        journal.append(partial_fill.model_copy(update={"broker_order_id": binding.order_id}))
    mismatched_terms = binding.model_copy(update={"quantity": binding.quantity + 1})
    with pytest.raises(ValueError, match="terms disagree"):
        journal.append(activation.model_copy(update={"broker_order": mismatched_terms}))
    with pytest.raises(ValueError, match="before its deadline"):
        journal.append(update("activate", 5000, 5100).model_copy(update={"broker_order": binding}))

    assert journal.append(activation)
    before = activation.available_at - timedelta(microseconds=1)
    empty = SyntheticAccountSnapshot(
        run_id=RUN,
        complete=True,
        session_date=before.date(),
        event_time=before,
        available_at=before,
        held_shares=0,
        settled_cash=505,
        reserved_cash=0,
        pending_sale_credits=(),
        open_orders=(),
    )
    unresolved = reconcile_recovered_order(
        journal, empty, as_of=before, max_snapshot_age=timedelta(seconds=1)
    )
    assert not unresolved.ready_for_new_decision and unresolved.reasons == ("plan_unresolved",)
    # A client ID alone cannot identify the fill of a broker-confirmed order.
    with pytest.raises(ValueError, match="unknown instruction"):
        journal.append(partial_fill)
    bound_fill = partial_fill.model_copy(update={"broker_order_id": binding.order_id})
    assert journal.append(bound_fill)
    report = journal.timeline(bound_fill.available_at, quote_tape=[])
    assert report["fill_quote_evidence"][0]["order_id"] == binding.order_id
    assert (
        report["fill_quote_evidence"][0]["submission_quote"]["stage_at_utc"]
        == activation.event_time.isoformat()
    )
    assert report["checkpoints"][-1]["orders"][0]["broker_order_id"] == binding.order_id

    at = bound_fill.available_at + timedelta(milliseconds=10)
    wrong_id = binding.model_copy(update={"order_id": "different-broker-order"})
    position = SyntheticAccountSnapshot(
        run_id=RUN,
        complete=True,
        session_date=at.date(),
        event_time=at,
        available_at=at,
        held_shares=1,
        settled_cash=405,
        reserved_cash=303,
        pending_sale_credits=(),
        open_orders=(
            SyntheticOpenOrder(
                client_order_id=ORDER_ID,
                broker_order_id=wrong_id.order_id,
                side="buy",
                remaining_shares=3,
                limit_price=101,
            ),
        ),
    )
    check = reconcile_recovered_order(
        journal, position, as_of=at, max_snapshot_age=timedelta(seconds=1)
    )
    assert not check.ready_for_new_decision
    assert check.reasons == ("open_orders_mismatch",)
    cancellation = update("cancel", 5000, 5300)
    with pytest.raises(ValueError, match="Cancellation broker order ID"):
        journal.append(cancellation.model_copy(update={"broker_order": wrong_id}))
    assert journal.append(cancellation.model_copy(update={"broker_order": binding}))


@pytest.mark.parametrize("separate_fill_total", [False, True])
def test_cancellation_with_unseen_fill_blocks_flat_shutdown_until_fill_arrives(
    tmp_path, opening, partial_fill, separate_fill_total
):
    fixture = opening.model_copy(update={"require_broker_order": True})
    journal = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite3", RUN, fixture)
    halt = HaltJournal.initialize(tmp_path / "halt.sqlite3", RUN)
    binding = broker_order(fixture.intent)
    assert journal.append(update("activate", 100, 100).model_copy(update={"broker_order": binding}))
    halt.record_shutdown("daily", at=DECISION + timedelta(milliseconds=450))
    if separate_fill_total:
        without_total = update("cancel", 500, 600).model_copy(update={"broker_order": binding})
        assert journal.append(without_total)
        earlier = independent_snapshot(
            without_total.available_at, held=0, cash=505, reserved=0, orders=()
        )
        assert check_snapshot(journal, earlier, earlier.available_at).ready_for_new_decision
    cancellation = update("cancel", 500, 650).model_copy(
        update={
            "event_id": "cancel-with-fill-total",
            "broker_order": binding.model_copy(update={"filled_quantity": Decimal(1)}),
        }
    )
    assert journal.append(cancellation)

    reopened = SyntheticOrderJournal(journal.path, RUN)
    flat = independent_snapshot(cancellation.available_at, held=0, cash=505, reserved=0, orders=())
    assert check_snapshot(reopened, flat, flat.available_at).reasons == (
        "cancellation_fills_incomplete",
    )
    result = check_synthetic_shutdown(
        halt,
        reopened,
        "daily",
        flat,
        as_of=flat.available_at,
        max_snapshot_age=timedelta(seconds=1),
    )
    assert result.state == "account_unverified" and result.held_shares is None
    assert result.reasons == ("cancellation_fills_incomplete",)

    late = partial_fill.model_copy(
        update={
            "broker_order_id": BROKER_ID,
            "available_at": DECISION + timedelta(milliseconds=800),
        }
    )
    assert reopened.append(late)
    assert check_snapshot(reopened, flat, flat.available_at).reasons == (
        "cancellation_fills_incomplete",
    )
    held = independent_snapshot(late.available_at, held=1, cash=405, reserved=0, orders=())
    reconciled = check_snapshot(reopened, held, held.available_at)
    assert reconciled.reconciled and reconciled.decision_cash.position.shares == 1
    result = check_synthetic_shutdown(
        halt,
        reopened,
        "daily",
        held,
        as_of=held.available_at,
        max_snapshot_age=timedelta(seconds=1),
    )
    assert result.state == "exposure_unresolved" and result.held_shares == 1
    assert result.reasons == ("position_still_held",)


@pytest.mark.parametrize("fill_first", [True, False])
def test_cancellation_filled_quantity_conflict_survives_reopen(
    tmp_path, opening, partial_fill, fill_first
):
    fixture = opening.model_copy(update={"require_broker_order": True})
    journal = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite3", RUN, fixture)
    binding = broker_order(fixture.intent)
    assert journal.append(update("activate", 100, 100).model_copy(update={"broker_order": binding}))
    cancellation = update("cancel", 500, 650).model_copy(
        update={"broker_order": binding.model_copy(update={"filled_quantity": Decimal(0)})}
    )
    fill = partial_fill.model_copy(update={"broker_order_id": BROKER_ID})
    if fill_first:
        first, conflict = fill, cancellation
    else:
        first, conflict = (
            cancellation,
            fill.model_copy(update={"available_at": DECISION + timedelta(milliseconds=800)}),
        )
    assert journal.append(first)
    with pytest.raises(ValueError, match="Cancellation filled quantity contradicts"):
        journal.append(conflict)

    reopened = SyntheticOrderJournal(journal.path, RUN)
    assert reopened.evidence_at(conflict.available_at - timedelta(microseconds=1)).conflict is None
    evidence = reopened.evidence_at(conflict.available_at)
    assert len(evidence.receipts) == 2
    assert evidence.conflict is not None and evidence.conflict.refused_receipt == conflict
    snapshot = independent_snapshot(conflict.available_at, held=0, cash=505, reserved=0, orders=())
    assert check_snapshot(reopened, snapshot, snapshot.available_at).reasons == (
        "order_receipt_conflict",
    )


def test_exact_broker_rejection_resolves_plan_only_after_receipt_and_fresh_account_check(
    tmp_path, opening
):
    fixture = opening.model_copy(update={"require_broker_order": True})
    journal = SyntheticOrderJournal.initialize(tmp_path / "rejected.sqlite3", RUN, fixture)
    binding = broker_order(fixture.intent)
    rejected = update("reject", 7000, 8000)
    before = independent_snapshot(
        rejected.available_at - timedelta(milliseconds=25), held=0, cash=505, reserved=0, orders=()
    )
    for invalid, reason in (
        (rejected, "identity evidence"),
        (rejected.model_copy(update={"broker_order": binding}), "exact broker client ID"),
        (
            rejected.model_copy(
                update={"broker_order": binding.model_copy(update={"client_order_id": "wrong"})}
            ),
            "terms disagree",
        ),
        (
            rejected.model_copy(
                update={
                    "broker_order": binding.model_copy(
                        update={"client_order_id": ORDER_ID, "filled_quantity": 1}
                    )
                }
            ),
            "zero filled shares",
        ),
    ):
        with pytest.raises(ValueError, match=reason):
            journal.append(invalid)
    assert check_snapshot(journal, before, before.available_at).reasons == ("plan_unresolved",)

    exact = rejected.model_copy(
        update={
            "broker_order": binding.model_copy(
                update={"client_order_id": ORDER_ID, "filled_quantity": Decimal(0)}
            )
        }
    )
    assert journal.append(exact)
    assert not journal.append(exact)
    reopened = SyntheticOrderJournal(journal.path, RUN)
    assert check_snapshot(reopened, before, before.available_at).reasons == ("plan_unresolved",)
    stale = check_snapshot(reopened, before, exact.available_at)
    assert not stale.ready_for_new_decision and stale.reasons == (
        "journal_advanced_after_snapshot",
    )
    fresh = independent_snapshot(exact.available_at, held=0, cash=505, reserved=0, orders=())
    assert check_snapshot(reopened, fresh, fresh.available_at).ready_for_new_decision
    wallet, (order,), fills = reopened.replay(fresh.available_at)
    assert (order.status, order.broker_order_id, order.reserved_cash) == ("rejected", BROKER_ID, 0)
    assert wallet.cash.settled_cash == 505 and not wallet.shares and not fills
    reported = reopened.timeline(fresh.available_at)["checkpoints"]
    assert reported[-2]["receipts"] == [exact.model_dump(mode="json")]
    assert reported[-1]["orders"][0]["status"] == "rejected"


@pytest.mark.parametrize(
    "contradiction",
    ["accepted_after_rejection", "fill_after_rejection", "rejected_after_acceptance"],
)
def test_distinct_receipt_that_contradicts_rejection_leaves_durable_conflict(
    tmp_path, opening, partial_fill, contradiction
):
    fixture = opening.model_copy(update={"require_broker_order": True})
    journal = SyntheticOrderJournal.initialize(tmp_path / "contradiction.sqlite3", RUN, fixture)
    binding = broker_order(fixture.intent).model_copy(
        update={"client_order_id": ORDER_ID, "filled_quantity": Decimal(0)}
    )
    rejection = update("reject", 7000, 8000).model_copy(update={"broker_order": binding})
    activation = update("activate", 100, 200).model_copy(update={"broker_order": binding})
    if contradiction == "rejected_after_acceptance":
        first, second = activation, rejection
    else:
        first = rejection
        late = first.available_at + timedelta(milliseconds=100)
        second = (
            activation.model_copy(update={"available_at": late})
            if contradiction == "accepted_after_rejection"
            else partial_fill.model_copy(
                update={"broker_order_id": BROKER_ID, "available_at": late}
            )
        )
    assert journal.append(first)
    with pytest.raises(ValueError, match="contradicts the saved order"):
        journal.append(second)
    reopened = SyntheticOrderJournal(journal.path, RUN)
    historical = reopened.evidence_at(second.available_at - timedelta(microseconds=1))
    assert historical.receipts == (first,) and historical.conflict is None
    retained = reopened.evidence_at(second.available_at)
    assert retained.receipts == (first,)
    assert retained.conflict is not None and retained.conflict.refused_receipt == second
    assert retained.conflict.admitted_receipt_count == 1
    assert historical.sha256 != retained.sha256
    snapshot = independent_snapshot(second.available_at, held=0, cash=505, reserved=0, orders=())
    assert check_snapshot(reopened, snapshot, snapshot.available_at).reasons == (
        "order_receipt_conflict",
    )


def interrupt_journal_writer(path, kind, operation, payload, at):
    writer_code = """
import os
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from threading import Event
from buddycore.halt import HaltJournal
from tradingbuddy.research.limit_rehearsal import OrderUpdate
from tradingbuddy.research.synthetic_order_journal import SyntheticLimitFixture
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal

kind, operation, path, run_id, stopped_at = sys.argv[1:]

def pause_at_checkpoint():
    print('paused at checkpoint', flush=True)
    Event().wait()

class InterruptBeforeCommit(sqlite3.Connection):
    def execute(self, sql, parameters=(), /):
        cursor = super().execute(sql, parameters)
        if operation != 'publish' and sql.lstrip().startswith((
            'INSERT INTO receipts', 'INSERT INTO checks', 'INSERT INTO fixture',
            'INSERT INTO identity',
        )):
            pause_at_checkpoint()
        return cursor

def connect(self, mode='rw'):
    connection = sqlite3.connect(f'{self.path.as_uri()}?mode={mode}', uri=True,
                                 factory=InterruptBeforeCommit)
    connection.execute('PRAGMA synchronous=FULL')
    connection.execute('PRAGMA cache_size=1')
    return connection

if operation == 'publish':
    link = os.link

    def publish_then_pause(source, destination):
        link(source, destination)
        pause_at_checkpoint()

    os.link = publish_then_pause

payload = sys.stdin.read()
journal = SyntheticOrderJournal if kind == 'order' else HaltJournal
journal._connect = connect
if operation in ('initialize', 'publish'):
    extra = (SyntheticLimitFixture.model_validate_json(payload),) if kind == 'order' else ()
    journal.initialize(Path(path), run_id, *extra)
elif kind == 'order':
    journal(Path(path), run_id).append(OrderUpdate.model_validate_json(payload))
else:
    journal(Path(path), run_id).record_shutdown(payload, at=datetime.fromisoformat(stopped_at))
"""
    writer = subprocess.Popen(
        [sys.executable, "-c", writer_code, kind, operation, str(path), RUN, at.isoformat()],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        with writer.stdin:
            writer.stdin.write(payload)
        assert select.select([writer.stdout], [], [], 10)[0], "Writer never staged the update"
        assert writer.stdout.readline().strip() == "paused at checkpoint"
        assert writer.poll() is None
    finally:
        if writer.poll() is None:
            writer.kill()
        writer.wait(timeout=10)
        writer.stdout.close()
        writer.stderr.close()
    assert writer.returncode == -signal.SIGKILL


@pytest.mark.parametrize("kind", ["order", "halt"])
def test_cold_read_recovers_an_interrupted_sqlite_write(tmp_path, opening, partial_fill, kind):
    path = tmp_path / f"{kind}.sqlite3"
    # This large synthetic identifier and the child's small page cache force SQLite to spill
    # dirty pages to disk before commit, making the interruption deterministic.
    interrupted_id = "synthetic-interrupted-" + "x" * 160_000
    stopped_at = DECISION + timedelta(seconds=4)
    cancel = update("cancel", 5000, 5300).model_copy(update={"event_id": interrupted_id})
    if kind == "order":
        order_journal = SyntheticOrderJournal.initialize(path, RUN, opening)
        assert order_journal.append(update("activate", 100, 100))
        assert order_journal.append(partial_fill)
        retained = order_journal.evidence_digest(cancel.available_at)
        payload = cancel.model_dump_json()
    else:
        halt_journal = HaltJournal.initialize(path, RUN)
        assert halt_journal.record_shutdown("daily", at=stopped_at) == stopped_at
        payload = interrupted_id

    interrupt_journal_writer(path, kind, "write", payload, stopped_at)
    with closing(sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True)) as connection:
        with pytest.raises(sqlite3.OperationalError) as error:
            connection.execute("SELECT 1 FROM sqlite_schema").fetchone()
    assert error.value.sqlite_errorcode == sqlite3.SQLITE_READONLY_ROLLBACK

    if kind == "order":
        reopened = SyntheticOrderJournal(path, RUN)
        wallet, (order,), fills = reopened.replay(cancel.available_at)
        assert (wallet.shares, order.status, order.reserved_cash) == (1, "open", Decimal(303))
        assert fills == (partial_fill,)
        assert reopened.evidence_digest(cancel.available_at) == retained
        assert reopened.append(cancel)
        assert not reopened.append(cancel)
        assert reopened.replay(cancel.available_at)[1][0].status == "cancelled"
    else:
        reopened = HaltJournal(path, RUN)
        assert reopened.shutdown_evidence("daily") == (stopped_at, ("session_shutdown",))
        assert reopened.shutdown_evidence(interrupted_id) is None
    assert not path.with_name(f"{path.name}-journal").exists()


@pytest.mark.parametrize("kind", ["order", "halt"])
def test_interrupted_initialization_leaves_the_final_path_available_for_retry(
    tmp_path, opening, kind
):
    path = tmp_path / f"{kind}.sqlite3"
    payload = opening.model_dump_json() if kind == "order" else ""
    interrupt_journal_writer(path, kind, "initialize", payload, DECISION)
    assert not path.exists()
    (interrupted_stage,) = tmp_path.glob(".journal-init-*")
    assert stat.S_IMODE(interrupted_stage.stat().st_mode) == 0o700

    if kind == "order":
        journal = SyntheticOrderJournal.initialize(path, RUN, opening)
        assert journal.replay(DECISION) == opening.replay((), DECISION)
    else:
        journal = HaltJournal.initialize(path, RUN)
        assert journal.shutdown_evidence("daily") is None
        assert journal.record_shutdown("daily", at=DECISION) == DECISION
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert tuple(tmp_path.glob(".journal-init-*")) == (interrupted_stage,)


@pytest.mark.parametrize("kind", ["order", "halt"])
def test_interruption_after_publication_leaves_a_complete_journal(tmp_path, opening, kind):
    path = tmp_path / f"{kind}.sqlite3"
    payload = opening.model_dump_json() if kind == "order" else ""
    interrupt_journal_writer(path, kind, "publish", payload, DECISION)

    journal_type = SyntheticOrderJournal if kind == "order" else HaltJournal
    extra = (opening,) if kind == "order" else ()
    with pytest.raises(FileExistsError):
        journal_type.initialize(path, "replacement", *extra)
    journal = journal_type(path, RUN)
    if kind == "order":
        assert journal.replay(DECISION) == opening.replay((), DECISION)
    else:
        assert journal.shutdown_evidence("daily") is None
        assert journal.record_shutdown("daily", at=DECISION) == DECISION
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


@pytest.mark.parametrize("kind", ["order", "halt"])
def test_competing_initializations_publish_exactly_one_journal(tmp_path, opening, kind):
    path = tmp_path / f"{kind}.sqlite3"
    journal_type = SyntheticOrderJournal if kind == "order" else HaltJournal
    extra = (opening,) if kind == "order" else ()
    ready = Barrier(2)

    def initialize(run_id):
        ready.wait(timeout=10)
        try:
            return journal_type.initialize(path, run_id, *extra)
        except FileExistsError:
            return None

    with ThreadPoolExecutor(max_workers=2) as workers:
        (winner,) = [journal for journal in workers.map(initialize, (RUN, "concurrent")) if journal]

    other_id = "concurrent" if winner.run_id == RUN else RUN
    if kind == "order":
        assert winner.replay(DECISION) == opening.replay((), DECISION)
        with pytest.raises(ValueError, match="identity"):
            journal_type(path, other_id).replay(DECISION)
    else:
        assert winner.record_shutdown("daily", at=DECISION) == DECISION
        with pytest.raises(ValueError, match="identity"):
            journal_type(path, other_id).shutdown_evidence("daily")
    assert not tuple(tmp_path.glob(".journal-init-*"))


def test_concurrent_identical_delivery_commits_once_and_conflicts_preserve_state(
    tmp_path, opening, partial_fill
):
    journal = SyntheticOrderJournal.initialize(tmp_path / "rehearsal.sqlite3", RUN, opening)
    activation = update("activate", 100, 100)
    assert journal.append(activation)
    with ThreadPoolExecutor(max_workers=2) as workers:
        assert sorted(workers.map(journal.append, [partial_fill, partial_fill])) == [False, True]

    before = journal.replay(partial_fill.available_at)
    conflict = partial_fill.model_copy(update={"price": Decimal(99)})
    with pytest.raises(ValueError, match="Conflicting receipt requires reconciliation"):
        journal.append(conflict)
    with pytest.raises(ValueError, match="predates the committed journal cutoff"):
        journal.append(update("cancel", 200, 250))
    with pytest.raises(ValueError, match="Fill disagrees"):
        journal.append(
            partial_fill.model_copy(
                update={
                    "fill_id": "oversize",
                    "quantity": Decimal(5),
                    "available_at": partial_fill.available_at + timedelta(milliseconds=1),
                }
            )
        )
    assert journal.replay(partial_fill.available_at) == before
    assert journal.append(update("cancel", 5000, 5300))


def test_reopen_fails_closed_on_missing_wrong_or_damaged_evidence(tmp_path, opening):
    with pytest.raises(RestrictedDataError):
        SyntheticOrderJournal(tmp_path / "holdout" / "rehearsal.sqlite3", RUN)
    path = tmp_path / "rehearsal.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        SyntheticOrderJournal(path, RUN).replay(DECISION)
    assert not path.exists()
    journal = SyntheticOrderJournal.initialize(path, RUN, opening)
    with pytest.raises(FileExistsError):
        SyntheticOrderJournal.initialize(path, RUN, opening)
    with pytest.raises(ValueError, match="identity or fixture digest"):
        SyntheticOrderJournal(path, "wrong-run").replay(DECISION)
    activation = update("activate", 100, 100)
    assert journal.append(activation)
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.execute(
            "UPDATE receipts SET payload = '{}' WHERE event_id = ?", (activation.event_id,)
        )
    with pytest.raises(ValueError, match="receipt digest"):
        journal.replay(activation.available_at)


def independent_snapshot(at, *, held=1, cash=405, reserved=303, orders=None):
    if orders is None:
        orders = (
            SyntheticOpenOrder(
                client_order_id=ORDER_ID, side="buy", remaining_shares=3, limit_price=101
            ),
        )
    return SyntheticAccountSnapshot(
        event_time=at,
        available_at=at + timedelta(milliseconds=10),
        session_date=DECISION.date(),
        run_id=RUN,
        complete=True,
        held_shares=held,
        settled_cash=cash,
        reserved_cash=reserved,
        open_orders=orders,
        pending_sale_credits=(),
    )


def check_snapshot(journal, snapshot, as_of):
    return reconcile_recovered_order(
        journal, snapshot, as_of=as_of, max_snapshot_age=timedelta(seconds=2)
    )


def test_reconciliation_keeps_an_open_order_blocked_and_requires_a_fresh_snapshot_after_cancel(
    tmp_path, opening, partial_fill
):
    path = tmp_path / "rehearsal.sqlite3"
    writer = SyntheticOrderJournal.initialize(path, RUN, opening)
    assert writer.append(update("activate", 100, 100))
    assert writer.append(partial_fill)
    restored = SyntheticOrderJournal(path, RUN)
    reported = independent_snapshot(partial_fill.available_at)
    matched = check_snapshot(restored, reported, reported.available_at)
    assert matched.reconciled and not matched.ready_for_new_decision
    assert matched.reasons == ("open_order_present",)

    cancellation = update("cancel", 1500, 1600)
    assert writer.append(cancellation)
    stale_state = check_snapshot(restored, reported, cancellation.available_at)
    assert not stale_state.reconciled and not stale_state.ready_for_new_decision
    assert stale_state.reasons == ("journal_advanced_after_snapshot",)

    fresh = independent_snapshot(cancellation.available_at, reserved=0, orders=())
    cleared = check_snapshot(restored, fresh, fresh.available_at)
    assert cleared.reconciled and cleared.ready_for_new_decision and not cleared.reasons


def test_reconciliation_checks_each_account_field_before_clearing_a_decision(
    tmp_path, opening, partial_fill
):
    journal = SyntheticOrderJournal.initialize(tmp_path / "rehearsal.sqlite3", RUN, opening)
    assert journal.append(update("activate", 100, 100))
    assert journal.append(partial_fill)
    reported = independent_snapshot(
        partial_fill.available_at, held=2, cash=410, reserved=0, orders=()
    )
    reported = reported.model_copy(
        update={"pending_sale_credits": (CashCredit(settles_on=opening.settles_on, amount=99),)}
    )
    checked = check_snapshot(journal, reported, reported.available_at)
    assert not checked.reconciled and not checked.ready_for_new_decision
    assert set(checked.reasons) == {
        "holdings_mismatch",
        "settled_cash_mismatch",
        "reserved_cash_mismatch",
        "pending_sale_credits_mismatch",
        "open_orders_mismatch",
    }


def test_reconciliation_compares_unsettled_credits_by_amount_and_date(tmp_path, opening):
    payable = opening.settles_on
    pending = (CashCredit(settles_on=payable, amount=10), CashCredit(settles_on=payable, amount=15))
    wallet = replace(
        opening.opening, cash=opening.opening.cash.model_copy(update={"pending": pending})
    )
    fixture = opening.model_copy(update={"opening": wallet})
    journal = SyntheticOrderJournal.initialize(tmp_path / "rehearsal.sqlite3", RUN, fixture)
    snapshot = independent_snapshot(DECISION, held=0, cash=505, reserved=0, orders=())
    merged = snapshot.model_copy(
        update={"pending_sale_credits": (CashCredit(settles_on=payable, amount=25),)}
    )
    assert check_snapshot(journal, merged, merged.available_at).reconciled
    shifted = merged.model_copy(
        update={
            "pending_sale_credits": (CashCredit(settles_on=payable + timedelta(days=1), amount=25),)
        }
    )
    assert check_snapshot(journal, shifted, shifted.available_at).reasons == (
        "pending_sale_credits_mismatch",
    )


def test_reconciliation_requires_an_available_complete_snapshot_and_resolved_plan(
    tmp_path, opening
):
    path = tmp_path / "rehearsal.sqlite3"
    journal = SyntheticOrderJournal.initialize(path, RUN, opening)
    reported = independent_snapshot(DECISION, held=0, cash=505, reserved=0, orders=())
    pending = check_snapshot(journal, reported, reported.available_at)
    assert pending.reconciled and not pending.ready_for_new_decision
    assert pending.reasons == ("plan_unresolved",)
    assert check_snapshot(journal, reported, DECISION).reasons == ("snapshot_unavailable",)
    assert check_snapshot(journal, None, DECISION).reasons == ("snapshot_unavailable",)
    incomplete = reported.model_copy(update={"complete": False})
    assert check_snapshot(journal, incomplete, reported.available_at).reasons == (
        "snapshot_incomplete",
    )
    wrong_run = reported.model_copy(update={"run_id": "different-run"})
    assert check_snapshot(journal, wrong_run, reported.available_at).reasons == (
        "snapshot_run_mismatch",
    )
    delayed = reported.model_copy(update={"available_at": DECISION + timedelta(seconds=3)})
    assert check_snapshot(journal, delayed, delayed.available_at).reasons == ("snapshot_stale",)
    unavailable = SyntheticOrderJournal(tmp_path / "missing.sqlite3", RUN)
    assert check_snapshot(unavailable, reported, reported.available_at).reasons == (
        "journal_unavailable",
    )


def published_sale(opening, session):
    decision = datetime.combine(session, time(9, 32), EASTERN).astimezone(UTC)
    cash = CashAccount(
        session_date=session, settled_cash=0, position=Position(symbol=SYMBOL, shares=4)
    )
    return {
        "opening": AllocationAccount(cash),
        "intent": opening.intent.model_copy(
            update={
                "side": "sell",
                "price_constraint": Decimal(99),
                "session_date": session,
                "event_time": decision,
                "available_at": decision,
                "submission_deadline": decision + timedelta(seconds=5),
            }
        ),
        "close_at": decision + timedelta(hours=5),
    }


@pytest.mark.parametrize(
    ("trade", "due"),
    [
        (date(2019, 7, 1), date(2019, 7, 3)),
        (date(2024, 10, 11), date(2024, 10, 15)),
        (date(2025, 1, 8), date(2025, 1, 9)),
    ],
)
def test_reopened_journal_recovers_published_settlement_credit(
    tmp_path, opening, partial_fill, trade, due, monkeypatch
):
    sale = published_sale(opening, trade)
    decision = sale["intent"].available_at
    path = tmp_path / "published.sqlite3"
    writer = SyntheticOrderJournal.initialize_with_published_settlement(path, RUN, **sale)
    activation = update("activate", 100, 100).model_copy(
        update={
            "session_date": trade,
            "event_time": decision + timedelta(milliseconds=100),
            "available_at": decision + timedelta(milliseconds=100),
        }
    )
    fill = partial_fill.model_copy(
        update={
            "session_date": trade,
            "event_time": decision + timedelta(milliseconds=300),
            "available_at": decision + timedelta(milliseconds=400),
        }
    )
    assert writer.append(activation)
    assert writer.append(fill)

    recorded = writer.timeline(fill.available_at)
    notice = settlement_calendar.published_settlement_date(trade, as_of=decision)
    assert notice is not None
    assert recorded["settlement_notice"] == {
        "settles_on": due.isoformat(),
        "available_at": notice.available_at.isoformat().replace("+00:00", "Z"),
        "source_url": notice.source_url,
    }
    monkeypatch.delitem(settlement_calendar._PUBLISHED_DATES, trade)
    recovered = SyntheticOrderJournal(path, RUN)
    before, after = recovered.replay_at(fill.event_time, fill.available_at)
    assert before[0].cash.pending == ()
    assert after[0].cash.settled_cash == 0
    assert after[0].cash.pending == (CashCredit(settles_on=due, amount=100),)
    assert recovered.timeline(fill.available_at) == recorded
    assert recovered.evidence_digest(fill.available_at) == recorded["order_journal_sha256"]
    assert not recovered.append(fill)
    assert recovered.replay(fill.available_at) == after


def test_journal_rejects_a_stored_notice_after_the_decision(tmp_path, opening):
    path = tmp_path / "published.sqlite3"
    sale = published_sale(opening, date(2019, 7, 1))
    journal = SyntheticOrderJournal.initialize_with_published_settlement(path, RUN, **sale)
    decision = sale["intent"].available_at
    with closing(sqlite3.connect(path)) as connection, connection:
        (raw,) = connection.execute("SELECT payload FROM fixture").fetchone()
        data = json.loads(raw)
        late = decision + timedelta(microseconds=1)
        data["settlement_notice"]["available_at"] = late.isoformat()
        amended = json.dumps(data)
        connection.execute(
            "UPDATE fixture SET payload = ?, sha256 = ?",
            (amended, sha256(amended.encode()).hexdigest()),
        )
    with pytest.raises(ValueError, match="Invalid published settlement notice"):
        journal.timeline(decision)


def test_published_settlement_required_at_decision_before_journal_creation(
    tmp_path, opening, monkeypatch
):
    path = tmp_path / "published.sqlite3"
    trade = date(2025, 1, 8)
    sale = published_sale(opening, trade)
    decision = sale["intent"].available_at
    evidence = settlement_calendar.published_settlement_date(trade, as_of=decision)
    assert evidence is not None

    monkeypatch.delitem(settlement_calendar._PUBLISHED_DATES, trade)
    with pytest.raises(ValueError, match="No published settlement date"):
        SyntheticOrderJournal.initialize_with_published_settlement(path, RUN, **sale)
    assert not path.exists()

    late = replace(evidence, available_at=decision + timedelta(microseconds=1))
    monkeypatch.setitem(settlement_calendar._PUBLISHED_DATES, trade, late)
    with pytest.raises(ValueError, match="No published settlement date"):
        SyntheticOrderJournal.initialize_with_published_settlement(path, RUN, **sale)
    assert not path.exists()

    monkeypatch.setitem(
        settlement_calendar._PUBLISHED_DATES, trade, replace(evidence, available_at=decision)
    )
    journal = SyntheticOrderJournal.initialize_with_published_settlement(path, RUN, **sale)
    assert journal.replay(decision)[1][0].status == "planned"
    assert journal.timeline(decision)["settlement_notice"]["available_at"] == (
        decision.isoformat().replace("+00:00", "Z")
    )


def test_settlement_date_alone_does_not_release_recovered_sale_cash(
    tmp_path, opening, partial_fill
):
    before_sale = CashAccount(
        session_date=DECISION.date(), settled_cash=0, position=Position(symbol=SYMBOL, shares=4)
    )
    intent = opening.intent.model_copy(update={"side": "sell", "price_constraint": Decimal(99)})
    fixture = opening.model_copy(
        update={"opening": AllocationAccount(before_sale), "intent": intent}
    )
    path = tmp_path / "sale.sqlite3"
    writer = SyntheticOrderJournal.initialize(path, RUN, fixture)
    assert writer.append(update("activate", 100, 100))
    assert writer.append(partial_fill)
    assert writer.append(update("cancel", 1500, 1600))
    recovered = SyntheticOrderJournal(path, RUN)

    morning = DECISION + timedelta(days=1)
    scheduled = CashCredit(settles_on=fixture.settles_on, amount=100)
    before_receipt = independent_snapshot(
        morning, held=3, cash=0, reserved=0, orders=()
    ).model_copy(update={"session_date": fixture.settles_on, "pending_sale_credits": (scheduled,)})
    pending = check_snapshot(recovered, before_receipt, before_receipt.available_at)
    assert pending.ready_for_new_decision
    assert pending.decision_cash is not None
    assert pending.decision_cash.settled_cash == 0
    assert pending.decision_cash.pending == (scheduled,)
    assert pending.decision_cash.advance(fixture.settles_on) == pending.decision_cash
    later = pending.decision_cash.advance(fixture.settles_on + timedelta(days=1))
    assert later.settled_cash == 0 and later.pending == (scheduled,)

    afternoon = morning.replace(hour=20, minute=0)
    receipt = independent_snapshot(afternoon, held=3, cash=100, reserved=0, orders=()).model_copy(
        update={"session_date": fixture.settles_on}
    )
    assert check_snapshot(recovered, receipt, receipt.event_time).reasons == (
        "snapshot_unavailable",
    )
    cleared = check_snapshot(recovered, receipt, receipt.available_at)
    assert cleared.ready_for_new_decision
    assert cleared.decision_cash is not None
    assert cleared.decision_cash.settled_cash == 100
    assert cleared.decision_cash.pending == ()
    assert cleared.decision_cash.advance(fixture.settles_on) == cleared.decision_cash
    assert check_snapshot(recovered, receipt, receipt.available_at) == cleared

    inconsistent = receipt.model_copy(update={"settled_cash": Decimal(99)})
    mismatch = check_snapshot(recovered, inconsistent, inconsistent.available_at)
    assert mismatch.reasons == ("settled_cash_mismatch",)
    assert mismatch.decision_cash is None

    partial = receipt.model_copy(
        update={
            "settled_cash": Decimal(40),
            "pending_sale_credits": (CashCredit(settles_on=fixture.settles_on, amount=60),),
        }
    )
    unsupported = check_snapshot(recovered, partial, partial.available_at)
    assert unsupported.reasons == ("settled_cash_mismatch", "pending_sale_credits_mismatch")
    assert unsupported.decision_cash is None

    premature = independent_snapshot(
        DECISION + timedelta(seconds=2), held=3, cash=100, reserved=0, orders=()
    )
    early = check_snapshot(recovered, premature, premature.available_at)
    assert "pending_sale_credits_mismatch" in early.reasons
    assert early.decision_cash is None


def test_exact_settlement_releases_only_named_sell_fills_after_restart(
    tmp_path, opening, partial_fill
):
    due = opening.settles_on
    carried = CashCredit(settles_on=due, amount=100)
    wallet = AllocationAccount(
        CashAccount(
            session_date=DECISION.date(),
            settled_cash=0,
            position=Position(symbol=SYMBOL, shares=2),
            pending=(carried,),
        )
    )
    sell = opening.intent.model_copy(
        update={"side": "sell", "quantity": Decimal(2), "price_constraint": Decimal(99)}
    )
    fixture = opening.model_copy(
        update={
            "opening": wallet,
            "intent": sell,
            "require_broker_order": True,
            "require_settlement_receipts": True,
        }
    )
    path = tmp_path / "exact-sale.sqlite3"
    with pytest.raises(ValueError, match="require broker-bound orders"):
        SyntheticOrderJournal.initialize(
            path, RUN, fixture.model_copy(update={"require_broker_order": False})
        )
    journal = SyntheticOrderJournal.initialize(path, RUN, fixture)
    broker = broker_order(sell)
    assert journal.append(update("activate", 100, 100).model_copy(update={"broker_order": broker}))
    fill = partial_fill.model_copy(
        update={"broker_order_id": broker.order_id, "remaining_quantity": Decimal(1)}
    )
    second_fill = fill.model_copy(
        update={
            "fill_id": "second-sale-fill",
            "remaining_quantity": Decimal(0),
            "event_time": fill.event_time + timedelta(milliseconds=25),
            "available_at": fill.available_at + timedelta(milliseconds=25),
        }
    )
    assert journal.append(fill) and journal.append(second_fill)
    recovered = SyntheticOrderJournal(path, RUN)
    assert recovered.timeline(second_fill.available_at)["require_settlement_receipts"] is True

    morning = DECISION + timedelta(days=1)
    report = independent_snapshot(morning, held=0, cash=100, reserved=0, orders=()).model_copy(
        update={
            "session_date": due,
            "pending_sale_credits": (CashCredit(settles_on=due, amount=200),),
        }
    )
    unavailable = check_snapshot(recovered, report, report.available_at)
    assert unavailable.reasons == ("settled_cash_mismatch", "pending_sale_credits_mismatch")
    receipt = SyntheticSaleSettlement(
        fill_id=fill.fill_id,
        broker_order_id=broker.order_id,
        event_time=morning - timedelta(seconds=1),
        available_at=morning,
        session_date=due,
        settles_on=due,
        net_amount=100,
    )
    partial = report.model_copy(update={"sale_settlements": (receipt,)})
    assert check_snapshot(recovered, partial, partial.event_time).reasons == (
        "snapshot_unavailable",
    )
    cleared = check_snapshot(recovered, partial, partial.available_at)
    assert cleared.ready_for_new_decision and cleared.decision_cash is not None
    assert cleared.decision_cash.settled_cash == 100
    assert cleared.decision_cash.pending == (carried, carried)
    assert cleared.decision_cash.advance(due + timedelta(days=1)).settled_cash == 100

    for disputed in (
        (receipt, receipt),
        (receipt.model_copy(update={"fill_id": "unknown-sale"}),),
        (receipt.model_copy(update={"broker_order_id": "wrong-broker-id"}),),
        (receipt.model_copy(update={"net_amount": Decimal(99)}),),
        (receipt.model_copy(update={"settles_on": due + timedelta(days=1)}),),
        (receipt.model_copy(update={"event_time": receipt.event_time - timedelta(days=1)}),),
        (
            receipt.model_copy(
                update={"available_at": report.available_at + timedelta(microseconds=1)}
            ),
        ),
    ):
        candidate = report.model_copy(update={"sale_settlements": disputed})
        checked = check_snapshot(recovered, candidate, candidate.available_at)
        assert checked.reasons == ("sale_settlement_receipt_mismatch",)
        assert checked.decision_cash is None

    later = morning + timedelta(minutes=1)
    released = report.model_copy(
        update={
            "event_time": later,
            "available_at": later,
            "settled_cash": Decimal(200),
            "pending_sale_credits": (carried,),
            "sale_settlements": (
                receipt,
                receipt.model_copy(update={"fill_id": second_fill.fill_id}),
            ),
        }
    )
    final = check_snapshot(recovered, released, released.available_at)
    assert final.ready_for_new_decision and final.decision_cash is not None
    assert final.decision_cash.settled_cash == 200 and final.decision_cash.pending == (carried,)


def test_carried_sale_cash_funds_an_entry_only_after_an_observed_release(tmp_path, opening):
    day = DECISION.date()
    credit = CashCredit(settles_on=day, amount=100)
    wallet = AllocationAccount(
        ConfirmationRequiredCashAccount(
            session_date=day,
            settled_cash=0,
            pending=(credit,),
            settlement_requires_confirmation=True,
        )
    )
    path = tmp_path / "carried-cash.sqlite3"
    writer = SyntheticOrderJournal.initialize(
        path, RUN, opening.model_copy(update={"opening": wallet})
    )
    assert writer.append(update("activate", 100, 100))
    recovered = SyntheticOrderJournal(path, RUN)
    recovered_wallet, (order,), _ = recovered.replay(DECISION + timedelta(milliseconds=100))
    assert order.status == "cash_denied"
    assert recovered_wallet.cash == wallet.cash
    assert recovered_wallet.cash.advance(day).pending == (credit,)
    halt = HaltJournal.initialize(tmp_path / "halts.sqlite3", RUN)
    statuses = [exchange_status("2", 20, 30), exchange_status("3", 40, 50)]

    before = independent_snapshot(
        DECISION + timedelta(milliseconds=200), held=0, cash=0, reserved=0, orders=()
    ).model_copy(update={"pending_sale_credits": (credit,)})
    pending = resume_check(
        recovered, halt, "cash-pending", at=before.available_at, statuses=statuses, snapshot=before
    )
    assert pending.allowed and pending.decision_cash is not None
    request = EntryRequest(
        shares=1,
        entry_price=100,
        stop_price=99,
        estimated_entry_fees=0,
        estimated_round_trip_fees=0,
    )
    limits = EntryLimits(
        session_open_equity=1000, notional_fraction="0.3", planned_loss_fraction="0.002"
    )
    assert size_entry(pending.decision_cash.advance(day), request, limits).shares == 0

    receipt = independent_snapshot(
        DECISION + timedelta(milliseconds=300), held=0, cash=100, reserved=0, orders=()
    )
    early = resume_check(
        recovered,
        halt,
        "before-release",
        at=receipt.event_time,
        statuses=statuses,
        snapshot=receipt,
    )
    assert early.reasons == ("snapshot_unavailable",) and early.decision_cash is None
    cleared = resume_check(
        recovered,
        halt,
        "cash-released",
        at=receipt.available_at,
        statuses=statuses,
        snapshot=receipt,
    )
    assert cleared.allowed and cleared.decision_cash is not None
    assert cleared.decision_cash.pending == ()
    assert size_entry(cleared.decision_cash, request, limits).shares == 1


def exchange_status(code, event_ms, receipt_ms):
    event = DECISION + timedelta(milliseconds=event_ms)
    received = pd.Timestamp(DECISION + timedelta(milliseconds=receipt_ms))
    return StatusReceipt(
        "sip", received, {"T": "s", "S": "SPY", "z": "B", "sc": code, "t": event.isoformat()}
    )


def resume_check(
    orders,
    halts,
    decision,
    *,
    at,
    statuses,
    snapshot,
    session_date=None,
    subscribed_at=DECISION,
    status_interruptions=(),
):
    sample = HealthSample(at, True, at, at, at)
    return check_synthetic_resume(
        orders,
        halts,
        decision,
        sample,
        statuses,
        snapshot,
        feed="sip",
        subscribed_at=pd.Timestamp(subscribed_at),
        max_data_age=timedelta(seconds=2),
        max_heartbeat_age=timedelta(seconds=2),
        max_snapshot_age=timedelta(seconds=2),
        session_date=session_date,
        status_interruptions=status_interruptions,
    )


@pytest.mark.parametrize("conflict_kind", ["event_id", "broker_order", "cancelled_fill_total"])
def test_conflicting_receipt_blocks_reopened_entry_gate_and_supersedes_flat_shutdown(
    tmp_path, opening, conflict_kind
):
    binding = None
    if conflict_kind != "event_id":
        opening = opening.model_copy(update={"require_broker_order": True})
        binding = broker_order(opening.intent).model_copy(update={"client_order_id": ORDER_ID})
    orders = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite3", RUN, opening)
    readiness = HaltJournal.initialize(tmp_path / "readiness.sqlite3", RUN)
    shutdown = HaltJournal.initialize(tmp_path / "shutdown.sqlite3", RUN)
    receipts = tmp_path / "shutdown-checks"
    shutdown.record_shutdown("daily", at=DECISION + timedelta(milliseconds=150))
    activation = update("activate", 100, 100).model_copy(update={"broker_order": binding})
    assert orders.append(activation)
    cancelled_binding = binding
    if conflict_kind == "cancelled_fill_total":
        cancelled_binding = binding.model_copy(update={"filled_quantity": Decimal(0)})
    cancellation = update("cancel", 200, 250).model_copy(update={"broker_order": cancelled_binding})
    assert orders.append(cancellation)
    snapshot = independent_snapshot(
        cancellation.available_at, held=0, cash=505, reserved=0, orders=()
    )
    cutoff = snapshot.available_at
    inputs = {"statuses": [exchange_status("3", 125, 130)], "snapshot": snapshot}
    assert resume_check(orders, readiness, "before-conflict", at=cutoff, **inputs).allowed
    original_state = orders.replay(cutoff)
    flat = check_synthetic_shutdown(
        shutdown,
        orders,
        "daily",
        snapshot,
        as_of=cutoff,
        max_snapshot_age=timedelta(seconds=2),
        receipt_directory=receipts,
    )
    assert flat.state == "confirmed_flat"

    redelivery = cancellation.model_copy(update={"available_at": cutoff})
    assert not orders.append(redelivery)
    assert orders.evidence_at(cutoff).receipts[-1] == cancellation
    assert orders.evidence_at(cutoff).conflict is None
    if conflict_kind == "broker_order":
        duplicate = binding.model_copy(update={"order_id": "second-broker-order"})
        refused = activation.model_copy(
            update={
                "event_id": "second-broker-acceptance",
                "event_time": activation.event_time + timedelta(microseconds=1),
                "available_at": cutoff,
                "broker_order": duplicate,
            }
        )
        lookalike = refused.model_copy(
            update={
                "broker_order": duplicate.model_copy(update={"client_order_id": "wrong-client"})
            }
        )
        with pytest.raises(ValueError, match="terms disagree"):
            orders.append(lookalike)
        assert orders.evidence_at(cutoff).conflict is None
        expected = "Multiple broker order IDs for the saved client instruction"
    elif conflict_kind == "cancelled_fill_total":
        reported = binding.model_copy(update={"filled_quantity": Decimal(1)})
        refused = cancellation.model_copy(
            update={
                "event_id": "cancel-reported-one-fill",
                "available_at": cutoff,
                "broker_order": reported,
            }
        )
        lookalike = refused.model_copy(
            update={"broker_order": reported.model_copy(update={"order_id": "wrong-broker-order"})}
        )
        with pytest.raises(ValueError, match="Cancellation requires an active instruction"):
            orders.append(lookalike)
        assert orders.evidence_at(cutoff).conflict is None
        expected = "Cancellation filled quantity contradicts"
    else:
        refused = cancellation.model_copy(
            update={
                "event_time": cancellation.event_time + timedelta(microseconds=1),
                "available_at": cutoff,
            }
        )
        expected = "Conflicting receipt requires reconciliation"
    with pytest.raises(ValueError, match=expected):
        orders.append(refused)
    reopened = SyntheticOrderJournal(orders.path, RUN)
    assert reopened.replay(cutoff) == original_state
    assert reopened.evidence_at(cutoff - timedelta(microseconds=1)).conflict is None
    conflict = reopened.evidence_at(cutoff).conflict
    assert conflict is not None and conflict.refused_receipt == refused
    second = refused.model_copy(update={"available_at": cutoff + timedelta(milliseconds=2)})
    with pytest.raises(ValueError, match=expected):
        reopened.append(second)
    assert reopened.evidence_at(second.available_at).conflict == conflict

    latest_snapshot = independent_snapshot(cutoff, held=0, cash=505, reserved=0, orders=())
    blocked = resume_check(
        reopened,
        HaltJournal(readiness.path, RUN),
        "after-conflict",
        at=latest_snapshot.available_at,
        statuses=inputs["statuses"],
        snapshot=latest_snapshot,
    )
    assert not blocked.allowed and blocked.reasons == ("order_receipt_conflict",)
    assert all(verify_synthetic_resume_sources(attempt, reopened) for attempt in readiness.audit())
    assert latest_synthetic_shutdown_check(shutdown, "daily", receipts) == flat
    command = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "scripts/check_synthetic_shutdown_status.py"),
        "--halt-journal",
        str(shutdown.path),
        "--order-journal",
        str(orders.path),
        "--receipt-directory",
        str(receipts),
        "--run-id",
        RUN,
        "--shutdown-id",
        "daily",
    ]
    status = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert status.returncode == 3, status.stdout
    observed = json.loads(status.stdout)
    assert observed["state"] == "account_unverified"
    assert observed["reasons"] == ["order_receipt_conflict"]
    assert cutoff.isoformat() in observed["detail"]
    assert observed["held_shares"] is None and observed["open_order_count"] is None
    current = check_synthetic_shutdown(
        shutdown,
        reopened,
        "daily",
        latest_snapshot,
        as_of=latest_snapshot.available_at,
        max_snapshot_age=timedelta(seconds=2),
    )
    assert current.state == "account_unverified" and current.reasons == ("order_receipt_conflict",)


def test_status_disconnect_latches_across_restart_and_only_enters_evidence_at_its_cutoff(
    tmp_path, opening, partial_fill
):
    orders_path = tmp_path / "orders.sqlite3"
    halt_path = tmp_path / "readiness.sqlite3"
    orders = SyntheticOrderJournal.initialize(orders_path, RUN, opening)
    halts = HaltJournal.initialize(halt_path, RUN)
    assert orders.append(update("activate", 100, 100))
    assert orders.append(partial_fill)
    assert orders.append(update("cancel", 500, 600))
    disconnect = DECISION + timedelta(milliseconds=1000)
    snapshot = independent_snapshot(DECISION + timedelta(milliseconds=800), reserved=0, orders=())
    inputs = dict(statuses=[exchange_status("3", 600, 700)], snapshot=snapshot)

    before = resume_check(
        orders,
        halts,
        "before-disconnect",
        at=disconnect - timedelta(microseconds=1),
        status_interruptions=[disconnect],
        **inputs,
    )
    assert before.allowed and before.decision_cash is not None
    (before_attempt,) = halts.audit("before-disconnect")
    assert "status_interruptions_at_utc" not in before_attempt.source_evidence

    blocked = resume_check(
        orders, halts, "at-disconnect", at=disconnect, status_interruptions=[disconnect], **inputs
    )
    assert blocked.reasons == ("disconnected",) and blocked.decision_cash is None
    reopened = HaltJournal(halt_path, RUN)
    (attempt,) = reopened.audit("at-disconnect")
    assert attempt.outcome == "halted" and not attempt.inputs.connected
    assert attempt.inputs.exchange_blocker == "subscription_interrupted"
    assert attempt.source_evidence["status_interruptions_at_utc"] == [disconnect.isoformat()]
    assert verify_synthetic_resume_sources(attempt, orders)
    changed = replace(attempt, inputs=attempt.inputs.model_copy(update={"connected": True}))
    with pytest.raises(ValueError, match="does not reproduce"):
        verify_synthetic_resume_sources(changed, orders)

    after = resume_check(
        orders,
        reopened,
        "after-reconnect",
        at=disconnect + timedelta(milliseconds=500),
        statuses=[exchange_status("3", 1200, 1300)],
        snapshot=independent_snapshot(
            DECISION + timedelta(milliseconds=1400), reserved=0, orders=()
        ),
        subscribed_at=disconnect + timedelta(milliseconds=100),
    )
    assert after.reasons == ("halt_latched",) and after.decision_cash is None

    command = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "scripts/audit_synthetic_readiness.py"),
        "--halt-journal",
        str(halt_path),
        "--order-journal",
        str(orders_path),
        "--run-id",
        RUN,
    ]
    run_audit = subprocess.run(
        [*command, "--all-decisions"], check=True, capture_output=True, text=True, timeout=10
    )
    report = json.loads(run_audit.stdout)
    assert report["status"] == report["source_status"] == "verified"
    assert report["scope"] == "run"
    assert [
        (row["sequence"], row["decision_id"], row["outcome"]) for row in report["attempts"]
    ] == [
        (1, "before-disconnect", "ready"),
        (2, "at-disconnect", "halted"),
        (3, "after-reconnect", "blocked"),
    ]

    # Preserve the halt inputs while moving their upstream receipt past the check.
    source = dict(attempt.source_evidence)
    source["status_interruptions_at_utc"] = [(disconnect + timedelta(microseconds=1)).isoformat()]
    payload = attempt.inputs.model_copy(update={"source_evidence": source}).model_dump_json()
    digest = _evidence_digest(
        RUN,
        2,
        attempt.decision_id,
        attempt.checked_at_utc,
        attempt.outcome,
        attempt.reasons,
        payload,
    )
    with closing(sqlite3.connect(halt_path)) as connection, connection:
        connection.execute(
            "UPDATE readiness_evidence SET payload = ?, sha256 = ? WHERE sequence = 2",
            (payload, digest),
        )
    targeted = subprocess.run(
        [*command, "--decision-id", "after-reconnect"],
        check=True,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert json.loads(targeted.stdout)["source_status"] == "verified"
    rejected = subprocess.run(
        [*command, "--all-decisions"], capture_output=True, text=True, timeout=10
    )
    assert rejected.returncode == 3
    rejection = json.loads(rejected.stdout)
    assert rejection["status"] == "unverifiable"
    assert "sequence 2" in rejection["detail"]


@pytest.mark.parametrize(
    "ack_ms, interruption_ms, status_ms, allowed, expected",
    [
        (1100, 1000, 900, False, "exchange_status_unverified"),
        (1100, 1000, 1200, True, None),
        (1100, 1100, 1200, False, "disconnected"),
        (1500, 1000, 1200, False, "disconnected"),
        (1100, None, 1200, False, "invalid_exchange_status_evidence"),
    ],
)
def test_status_scope_after_interruption_requires_new_ack_and_new_receipt(
    tmp_path, opening, partial_fill, ack_ms, interruption_ms, status_ms, allowed, expected
):
    orders = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite3", RUN, opening)
    halts = HaltJournal.initialize(tmp_path / "readiness.sqlite3", RUN)
    assert orders.append(update("activate", 100, 100))
    assert orders.append(partial_fill)
    assert orders.append(update("cancel", 500, 600))
    interruption = (
        DECISION.replace(tzinfo=None)
        if interruption_ms is None
        else DECISION + timedelta(milliseconds=interruption_ms)
    )
    check = resume_check(
        orders,
        halts,
        "reconnect",
        at=DECISION + timedelta(milliseconds=1450),
        statuses=[exchange_status("3", status_ms, status_ms)],
        snapshot=independent_snapshot(
            DECISION + timedelta(milliseconds=1350), reserved=0, orders=()
        ),
        subscribed_at=DECISION + timedelta(milliseconds=ack_ms),
        status_interruptions=[interruption],
    )
    assert check.allowed is allowed
    assert check.reasons == ((expected,) if expected else ())
    (attempt,) = halts.audit("reconnect")
    assert verify_synthetic_resume_sources(attempt, orders)


def test_exchange_resume_and_account_recovery_must_both_clear_before_cash_is_exposed(
    tmp_path, opening, partial_fill
):
    orders_path = tmp_path / "orders.sqlite3"
    halts_path = tmp_path / "readiness.sqlite3"
    writer = SyntheticOrderJournal.initialize(orders_path, RUN, opening)
    HaltJournal.initialize(halts_path, RUN)
    assert writer.append(update("activate", 100, 100))
    assert writer.append(partial_fill)
    restored = SyntheticOrderJournal(orders_path, RUN)
    gate = HaltJournal(halts_path, RUN)
    statuses = [exchange_status("2", 500, 600), exchange_status("3", 1000, 1100)]

    open_snapshot = independent_snapshot(DECISION + timedelta(milliseconds=800))
    halted = resume_check(
        restored,
        gate,
        "while-halted",
        at=open_snapshot.available_at,
        statuses=statuses,
        snapshot=open_snapshot,
    )
    assert halted.reasons == ("exchange_halt", "open_order_present")
    assert halted.decision_cash is None

    resumed_snapshot = independent_snapshot(DECISION + timedelta(milliseconds=1200))
    open_order = resume_check(
        restored,
        gate,
        "after-first-resume",
        at=resumed_snapshot.available_at,
        statuses=statuses,
        snapshot=resumed_snapshot,
    )
    assert open_order.reasons == ("open_order_present",)
    assert open_order.decision_cash is None
    assert writer.append(update("cancel", 1500, 1600))

    statuses.extend([exchange_status("2", 1700, 1800), exchange_status("3", 2100, 2300)])
    earlier_snapshot = independent_snapshot(
        DECISION + timedelta(milliseconds=2200), reserved=0, orders=()
    )
    early = resume_check(
        restored,
        gate,
        "early-account-state",
        at=DECISION + timedelta(milliseconds=2400),
        statuses=statuses,
        snapshot=earlier_snapshot,
    )
    assert early.reasons == ("snapshot_precedes_exchange_resume",)
    assert early.decision_cash is None

    confirmed = independent_snapshot(DECISION + timedelta(milliseconds=2500), reserved=0, orders=())
    statuses.append(exchange_status("3", 2100, 2600))
    check_at = DECISION + timedelta(milliseconds=2700)
    allowed = resume_check(
        restored,
        gate,
        "fresh-account-state",
        at=check_at,
        statuses=statuses,
        snapshot=confirmed,
    )
    assert allowed.allowed and allowed.decision_cash is not None
    assert allowed.decision_cash.settled_cash == Decimal(405)
    duplicated = resume_check(
        restored,
        gate,
        "early-account-state",
        at=check_at,
        statuses=statuses,
        snapshot=confirmed,
    )
    assert duplicated.reasons == ("duplicate_decision",)
    assert duplicated.decision_cash is None

    sample = HealthSample(check_at, True, check_at, check_at, check_at)
    assert not gate.check(
        "operator-halt",
        sample,
        max_data_age=timedelta(seconds=2),
        max_heartbeat_age=timedelta(seconds=2),
        operator_halt=True,
    ).allowed
    latched = resume_check(
        restored, gate, "still-latched", at=check_at, statuses=statuses, snapshot=confirmed
    )
    assert latched.reasons == ("halt_latched",)
    assert latched.decision_cash is None

    attempts = HaltJournal(halts_path, RUN).audit("early-account-state")
    assert [item.reasons for item in attempts] == [early.reasons, duplicated.reasons]
    assert attempts[0].inputs is not None
    assert attempts[0].inputs.account_blockers == ("snapshot_precedes_exchange_resume",)
    (ready_attempt,) = HaltJournal(halts_path, RUN).audit("fresh-account-state")
    assert ready_attempt.outcome == "ready" and ready_attempt.preceding_inputs_complete
    (halted_attempt,) = HaltJournal(halts_path, RUN).audit("while-halted")
    assert halted_attempt.inputs is not None and halted_attempt.inputs.source_evidence is not None
    status_rows = halted_attempt.inputs.source_evidence["exchange_receipts"]
    assert [row["message"]["sc"] for row in status_rows] == ["2"]
    assert verify_synthetic_resume_sources(halted_attempt, restored)
    assert all(verify_synthetic_resume_sources(item, restored) for item in attempts)
    assert verify_synthetic_resume_sources(ready_attempt, restored)
    other = SyntheticOrderJournal.initialize(tmp_path / "empty-orders.sqlite3", RUN, opening)
    with pytest.raises(ValueError, match="disagrees with the order journal"):
        verify_synthetic_resume_sources(ready_attempt, other)


def test_receipts_stay_fixed_through_the_durable_readiness_write(tmp_path, opening, monkeypatch):
    path = tmp_path / "orders.sqlite3"
    orders = SyntheticOrderJournal.initialize(path, RUN, opening)
    halts = HaltJournal.initialize(tmp_path / "readiness.sqlite3", RUN)
    normal_check = halts.check

    def probe_lock(*args, **kwargs):
        with closing(sqlite3.connect(path, timeout=0)) as competing_writer:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                competing_writer.execute("BEGIN IMMEDIATE")
        return normal_check(*args, **kwargs)

    monkeypatch.setattr(halts, "check", probe_lock)
    status = exchange_status("3", 100, 100)
    at = DECISION + timedelta(milliseconds=200)
    unavailable = independent_snapshot(at)
    check = resume_check(
        orders, halts, "test-frozen-receipts", at=at, statuses=[status], snapshot=unavailable
    )
    assert check.reasons == ("snapshot_unavailable",)
    (attempt,) = halts.audit("test-frozen-receipts")
    assert attempt.inputs is not None and attempt.inputs.source_evidence is not None
    assert attempt.inputs.source_evidence["snapshot"] is None
    assert verify_synthetic_resume_sources(attempt, orders)
    assert orders.append(update("activate", 100, 100))


def test_readiness_audit_keeps_the_committed_prefix_when_a_later_receipt_shares_the_cutoff(
    tmp_path, opening, partial_fill
):
    orders_path = tmp_path / "orders.sqlite3"
    halt_path = tmp_path / "halts.sqlite3"
    orders = SyntheticOrderJournal.initialize(orders_path, RUN, opening)
    halts = HaltJournal.initialize(halt_path, RUN)
    assert orders.append(update("activate", 100, 100))
    assert orders.append(partial_fill)
    cancellation = update("cancel", 1500, 1600)
    cutoff = cancellation.available_at
    statuses = [exchange_status("3", 100, 120)]
    open_snapshot = independent_snapshot(cutoff - timedelta(milliseconds=10))
    blocked = resume_check(
        orders, halts, "before-commit", at=cutoff, statuses=statuses, snapshot=open_snapshot
    )
    assert blocked.reasons == ("open_order_present",)
    (first,) = halts.audit("before-commit")
    assert verify_synthetic_resume_sources(first, orders)
    assert first.inputs is not None and first.inputs.source_evidence is not None
    legacy_evidence = first.inputs.source_evidence.copy()
    assert legacy_evidence.pop("order_receipt_count") == 2
    legacy = replace(
        first, inputs=first.inputs.model_copy(update={"source_evidence": legacy_evidence})
    )
    assert verify_synthetic_resume_sources(legacy, orders)

    assert orders.append(cancellation)
    changed_evidence = {**legacy_evidence, "order_receipt_count": 3}
    changed = replace(
        first, inputs=first.inputs.model_copy(update={"source_evidence": changed_evidence})
    )
    with pytest.raises(ValueError, match="disagrees with the order journal"):
        verify_synthetic_resume_sources(changed, orders)
    flat_orders = independent_snapshot(cutoff, reserved=0, orders=()).model_copy(
        update={"available_at": cutoff}
    )
    ready = resume_check(
        orders, halts, "after-commit", at=cutoff, statuses=statuses, snapshot=flat_orders
    )
    assert ready.allowed

    command = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "scripts/audit_synthetic_readiness.py"),
        "--halt-journal",
        str(halt_path),
        "--order-journal",
        str(orders_path),
        "--run-id",
        RUN,
    ]
    for identifier, outcome, count in (
        ("before-commit", "blocked", 2),
        ("after-commit", "ready", 3),
    ):
        result = subprocess.run(
            [*command, "--decision-id", identifier], text=True, capture_output=True, timeout=10
        )
        assert result.returncode == 0, result.stdout
        report = json.loads(result.stdout)
        assert report["status"] == report["source_status"] == "verified"
        (attempt,) = report["attempts"]
        assert attempt["outcome"] == outcome
        assert attempt["inputs"]["source_evidence"]["order_receipt_count"] == count


def test_session_scoped_restart_records_one_verdict_across_the_entry_cutoffs(
    tmp_path, opening, partial_fill
):
    orders_path = tmp_path / "orders.sqlite3"
    halt_path = tmp_path / "readiness.sqlite3"
    orders = SyntheticOrderJournal.initialize(orders_path, RUN, opening)
    halts = HaltJournal.initialize(halt_path, RUN)
    assert orders.append(update("activate", 100, 100))
    assert orders.append(partial_fill)
    day = DECISION.date()

    def check(decision_id, at, snapshot):
        received = at - timedelta(seconds=1)
        status = StatusReceipt(
            "sip",
            pd.Timestamp(received),
            {"T": "s", "S": "SPY", "z": "B", "sc": "3", "t": received.isoformat()},
        )
        return resume_check(
            orders,
            halts,
            decision_id,
            at=at,
            statuses=[status],
            snapshot=snapshot,
            session_date=day,
        )

    before = DECISION.replace(hour=14, minute=59)
    pending = independent_snapshot(before - timedelta(milliseconds=10))
    blocked = check("before-entry", before, pending)
    assert blocked.reasons == ("outside_entry_minute", "open_order_present")
    assert blocked.decision_cash is None

    cancelled_at = before + timedelta(seconds=20)
    assert orders.append(
        update("cancel", 1500, 1600).model_copy(
            update={"event_time": cancelled_at, "available_at": cancelled_at}
        )
    )
    first = DECISION.replace(hour=15, minute=0)
    fresh = independent_snapshot(first - timedelta(milliseconds=10), reserved=0, orders=())
    ready = check("first-entry", first, fresh)
    assert ready.allowed and ready.decision_cash is not None
    assert ready.decision_cash.settled_cash == 405

    cutoff = DECISION.replace(hour=20, minute=30)
    refreshed = independent_snapshot(cutoff - timedelta(milliseconds=10), reserved=0, orders=())
    closed = check("entry-cutoff", cutoff, refreshed)
    assert closed.reasons == ("outside_entry_minute",)
    assert closed.decision_cash is None

    late = DECISION.replace(hour=20, minute=54)
    stopped = check("after-deadline", late, None)
    assert stopped.reasons == ("halt_latched",) and stopped.decision_cash is None
    shutdown_id = f"scheduled-{day}"
    assert halts.shutdown_evidence(shutdown_id) == (late, ("session_shutdown",))

    script = Path(__file__).resolve().parents[1] / "scripts/audit_synthetic_readiness.py"
    command = [
        sys.executable,
        str(script),
        "--halt-journal",
        str(halt_path),
        "--order-journal",
        str(orders_path),
        "--run-id",
        RUN,
    ]
    for decision_id, outcome, reasons in (
        ("before-entry", "blocked", blocked.reasons),
        ("first-entry", "ready", ready.reasons),
        ("entry-cutoff", "blocked", closed.reasons),
        ("after-deadline", "blocked", stopped.reasons),
    ):
        audit = subprocess.run(
            [*command, "--decision-id", decision_id],
            check=True,
            text=True,
            capture_output=True,
            timeout=10,
        )
        report = json.loads(audit.stdout)
        assert report["status"] == report["source_status"] == "verified"
        (attempt,) = report["attempts"]
        assert attempt["outcome"] == outcome and tuple(attempt["reasons"]) == reasons
        proof = attempt["inputs"]["source_evidence"]
        assert proof["kind"] == "synthetic_entry_v1"
        assert proof["calendar"]["session_date_et"] == day.isoformat()

    (record,) = halts.audit("first-entry")
    with closing(sqlite3.connect(halt_path)) as connection, connection:
        (raw,) = connection.execute(
            "SELECT payload FROM readiness_evidence WHERE sequence = ?", (record.sequence,)
        ).fetchone()
        inputs = json.loads(raw)
        inputs["source_evidence"]["calendar"]["clock"]["opening"] = "2027-02-01T14:31:00Z"
        payload = json.dumps(inputs)
        digest = _evidence_digest(
            RUN, record.sequence, "first-entry", first.isoformat(), "ready", (), payload
        )
        connection.execute(
            "UPDATE readiness_evidence SET payload = ?, sha256 = ? WHERE sequence = ?",
            (payload, digest, record.sequence),
        )
    changed = subprocess.run(
        [*command, "--decision-id", "first-entry"], text=True, capture_output=True, timeout=10
    )
    assert changed.returncode == 3
    assert "disagrees with the XNYS calendar" in json.loads(changed.stdout)["detail"]


def test_session_scoped_restart_latches_before_reading_an_unavailable_order_journal(tmp_path):
    orders = SyntheticOrderJournal(tmp_path / "absent.sqlite3", RUN)
    halts = HaltJournal.initialize(tmp_path / "readiness.sqlite3", RUN)
    late = DECISION.replace(hour=20, minute=54)
    result = resume_check(
        orders,
        halts,
        "missing-orders",
        at=late,
        statuses=[],
        snapshot=None,
        session_date=DECISION.date(),
    )
    assert result.reasons == ("halt_latched",) and result.decision_cash is None
    assert not orders.path.exists()
    assert halts.shutdown_evidence(f"scheduled-{DECISION.date()}") == (late, ("session_shutdown",))
    (attempt,) = halts.audit("missing-orders")
    assert attempt.inputs is not None
    assert attempt.inputs.account_blockers == ("order_journal_unavailable",)
    assert not verify_synthetic_resume_sources(attempt, orders, halt_journal=halts)


def test_readiness_cli_replays_source_records_and_rejects_rehashed_inputs(
    tmp_path, opening, partial_fill
):
    orders_path = tmp_path / "orders.sqlite3"
    halts_path = tmp_path / "readiness.sqlite3"
    orders = SyntheticOrderJournal.initialize(orders_path, RUN, opening)
    halts = HaltJournal.initialize(halts_path, RUN)
    assert orders.append(update("activate", 100, 100))
    assert orders.append(partial_fill)
    assert orders.append(update("cancel", 1500, 1600))
    snapshot = independent_snapshot(DECISION + timedelta(milliseconds=1800), reserved=0, orders=())
    statuses = [exchange_status("3", 100, 120)]
    check = resume_check(
        orders, halts, "ready", at=snapshot.available_at, statuses=statuses, snapshot=snapshot
    )
    assert check.allowed
    script = Path(__file__).resolve().parents[1] / "scripts/audit_synthetic_readiness.py"
    command = [
        sys.executable,
        str(script),
        "--halt-journal",
        str(halts_path),
        "--run-id",
        RUN,
        "--decision-id",
        "ready",
    ]
    no_orders = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert no_orders.returncode == 3
    assert json.loads(no_orders.stdout)["source_status"] == "order_journal_required"
    command.extend(("--order-journal", str(orders_path)))
    verified = subprocess.run(command, capture_output=True, text=True, timeout=10, check=True)
    assert json.loads(verified.stdout)["source_status"] == "verified"

    with closing(sqlite3.connect(halts_path)) as connection, connection:
        (original,) = connection.execute("SELECT payload FROM readiness_evidence").fetchone()
    for source in ("exchange", "account"):
        inputs = json.loads(original)
        proof = inputs["source_evidence"]
        if source == "exchange":
            proof["exchange_receipts"][0]["message"]["sc"] = "2"
        else:
            proof["snapshot"]["settled_cash"] = "999"
        payload = json.dumps(inputs)
        digest = _evidence_digest(
            RUN, 1, "ready", snapshot.available_at.isoformat(), "ready", (), payload
        )
        with closing(sqlite3.connect(halts_path)) as connection, connection:
            connection.execute(
                "UPDATE readiness_evidence SET payload = ?, sha256 = ?", (payload, digest)
            )
        (unchanged_summary,) = halts.audit("ready")
        assert unchanged_summary.outcome == "ready"
        rejected = subprocess.run(command, capture_output=True, text=True, timeout=10)
        assert rejected.returncode == 3
        report = json.loads(rejected.stdout)
        assert report["status"] == "unverifiable"
        assert "does not reproduce the recorded check" in report["detail"]


def test_shutdown_cancellation_leaves_a_confirmed_position_unresolved(
    tmp_path, opening, partial_fill
):
    orders_path = tmp_path / "orders.sqlite3"
    halt_path = tmp_path / "halt.sqlite3"
    orders = SyntheticOrderJournal.initialize(orders_path, RUN, opening)
    halt = HaltJournal.initialize(halt_path, RUN)
    assert orders.append(update("activate", 100, 100))
    assert orders.append(partial_fill)
    at = DECISION + timedelta(milliseconds=800)
    assert halt.record_shutdown("daily", at=at) == at
    reopened = HaltJournal(halt_path, RUN)
    assert reopened.record_shutdown("daily", at=at + timedelta(milliseconds=100)) == at
    healthy = HealthSample(at, True, at, at, at)
    assert reopened.check(
        "new-buy",
        healthy,
        max_data_age=timedelta(seconds=2),
        max_heartbeat_age=timedelta(seconds=2),
    ).reasons == ("halt_latched",)

    stale = independent_snapshot(at)
    before = check_synthetic_shutdown(
        reopened,
        orders,
        "daily",
        stale,
        as_of=stale.available_at,
        max_snapshot_age=timedelta(seconds=2),
    )
    assert before.reasons == ("snapshot_precedes_shutdown",)
    missing = check_synthetic_shutdown(
        reopened,
        orders,
        "daily",
        None,
        as_of=stale.available_at,
        max_snapshot_age=timedelta(seconds=2),
    )
    assert missing.state == "account_unverified" and missing.held_shares is None

    cancellation = update("cancel", 1500, 1600)
    assert orders.append(cancellation)
    after_cancel = independent_snapshot(cancellation.available_at, reserved=0, orders=())
    evidence = tmp_path / "after-cancellation.json"
    result = check_synthetic_shutdown(
        reopened,
        orders,
        "daily",
        after_cancel,
        as_of=after_cancel.available_at,
        max_snapshot_age=timedelta(seconds=2),
        receipt_path=evidence,
    )
    assert result.state == "exposure_unresolved"
    assert result.held_shares == 1 and result.open_order_count == 0
    assert result.reasons == ("position_still_held",)
    assert json.loads(evidence.read_bytes())["state"] == "exposure_unresolved"


@pytest.mark.parametrize(
    ("quantity", "remaining", "order_status"), [(1, 3, "cancelled"), (4, 0, "filled")]
)
def test_late_receipt_for_pre_cancel_fill_supersedes_flat_shutdown(
    tmp_path, opening, partial_fill, quantity, remaining, order_status
):
    orders = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite3", RUN, opening)
    halt = HaltJournal.initialize(tmp_path / "halt.sqlite3", RUN)
    receipts = tmp_path / "shutdown-checks"
    assert orders.append(update("activate", 100, 100))
    halt.record_shutdown("daily", at=DECISION + timedelta(milliseconds=450))
    cancellation = update("cancel", 500, 650)
    assert orders.append(cancellation)

    def record(snapshot, at=None):
        return check_synthetic_shutdown(
            halt,
            orders,
            "daily",
            snapshot,
            as_of=at or snapshot.available_at,
            max_snapshot_age=timedelta(seconds=2),
            receipt_directory=receipts,
        )

    command = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "scripts/check_synthetic_shutdown_status.py"),
        "--halt-journal",
        str(halt.path),
        "--order-journal",
        str(orders.path),
        "--receipt-directory",
        str(receipts),
        "--run-id",
        RUN,
        "--shutdown-id",
        "daily",
    ]

    flat_snapshot = independent_snapshot(
        cancellation.available_at, held=0, cash=505, reserved=0, orders=()
    )
    flat = record(flat_snapshot)
    assert flat.state == "confirmed_flat"
    assert subprocess.run(command, capture_output=True, timeout=10).returncode == 0

    late = partial_fill.model_copy(
        update={
            "available_at": DECISION + timedelta(milliseconds=800),
            "quantity": Decimal(quantity),
            "remaining_quantity": Decimal(remaining),
        }
    )
    for event_time in (
        cancellation.event_time,
        cancellation.event_time + timedelta(microseconds=1),
    ):
        invalid = late.model_copy(update={"event_time": event_time})
        with pytest.raises(ValueError, match="Fill disagrees"):
            orders.append(invalid)
    assert orders.append(late)
    assert not orders.append(late)

    before = late.available_at - timedelta(microseconds=1)
    earlier, visible = orders.replay_at(before, late.available_at)
    assert earlier[0].shares == 0 and earlier[2] == ()
    wallet, (order,), fills = visible
    cash = 505 - 100 * quantity
    assert wallet.shares == quantity and wallet.cash.settled_cash == cash
    assert (order.status, order.remaining, order.reserved_cash) == (order_status, remaining, 0)
    assert fills == (late,)
    assert latest_synthetic_shutdown_check(halt, "daily", receipts) == flat

    status = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert status.returncode == 3, status.stdout
    alert = json.loads(status.stdout)
    assert alert["state"] == "account_unverified"
    assert alert["reasons"] == ["order_receipts_after_shutdown_check"]
    assert alert["held_shares"] is None and alert["open_order_count"] is None
    assert late.available_at.isoformat() in alert["detail"]

    stale = record(flat_snapshot, late.available_at)
    assert stale.reasons == ("journal_advanced_after_snapshot",)
    exposed = record(
        independent_snapshot(late.available_at, held=quantity, cash=cash, reserved=0, orders=())
    )
    assert exposed.state == "exposure_unresolved" and exposed.held_shares == quantity
    assert exposed.open_order_count == 0 and exposed.reasons == ("position_still_held",)
    status = subprocess.run(command, capture_output=True, text=True, timeout=10)
    assert status.returncode == 3
    latest = json.loads(status.stdout)
    assert latest["held_shares"] == quantity and latest["reasons"] == ["position_still_held"]


def test_shutdown_can_confirm_flat_after_a_documented_synthetic_exit(
    tmp_path, opening, partial_fill
):
    cash = CashAccount(
        session_date=DECISION.date(), settled_cash=0, position=Position(symbol=SYMBOL, shares=1)
    )
    sell = opening.intent.model_copy(
        update={"side": "sell", "quantity": Decimal(1), "price_constraint": Decimal(99)}
    )
    fixture = opening.model_copy(update={"opening": AllocationAccount(cash), "intent": sell})
    orders = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite3", RUN, fixture)
    halt = HaltJournal.initialize(tmp_path / "halt.sqlite3", RUN)
    beginning = DECISION + timedelta(milliseconds=50)
    assert halt.record_shutdown("daily", at=beginning) == beginning
    assert orders.append(update("activate", 100, 100))
    assert orders.append(partial_fill.model_copy(update={"remaining_quantity": Decimal(0)}))
    pending_cash = (CashCredit(settles_on=fixture.settles_on, amount=100),)
    snapshot = independent_snapshot(
        partial_fill.available_at, held=0, cash=0, reserved=0, orders=()
    ).model_copy(update={"pending_sale_credits": pending_cash})
    evidence = tmp_path / "confirmed-flat.json"
    result = check_synthetic_shutdown(
        halt,
        orders,
        "daily",
        snapshot,
        as_of=snapshot.available_at,
        max_snapshot_age=timedelta(seconds=2),
        receipt_path=evidence,
    )
    assert result.state == "confirmed_flat"
    assert result.held_shares == result.open_order_count == 0
    assert json.loads(evidence.read_bytes())["halted_at"] == str(beginning)
    assert (
        check_synthetic_shutdown(
            halt,
            orders,
            "daily",
            snapshot,
            as_of=snapshot.available_at,
            max_snapshot_age=timedelta(seconds=2),
            receipt_path=evidence,
        )
        == result
    )


@pytest.fixture
def closing_fixture(opening):
    exit_at = DECISION + timedelta(seconds=2)
    exit_intent = opening.intent.model_copy(
        update={
            "client_order_id": "fixture-closeout",
            "side": "sell",
            "quantity": Decimal(1),
            "price_constraint": Decimal(99),
            "event_time": exit_at,
            "available_at": exit_at,
        }
    )
    return opening.model_copy(update={"exit_intent": exit_intent})


def test_entry_and_exit_cannot_share_a_broker_order_id(tmp_path, closing_fixture, partial_fill):
    fixture = closing_fixture.model_copy(update={"require_broker_order": True})
    journal = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite3", RUN, fixture)
    entry = broker_order(fixture.intent)
    assert journal.append(update("activate", 100, 100).model_copy(update={"broker_order": entry}))
    assert journal.append(partial_fill.model_copy(update={"broker_order_id": entry.order_id}))
    assert journal.append(update("cancel", 1000, 1100).model_copy(update={"broker_order": entry}))

    closeout = fixture.exit_intent
    actual_exit = broker_order(closeout, "separate-broker-exit")
    activation = update("activate", 2100, 2300).model_copy(
        update={
            "event_id": "exit-activation",
            "client_order_id": closeout.client_order_id,
            "broker_order": actual_exit,
        }
    )
    duplicate = activation.model_copy(
        update={"broker_order": broker_order(closeout, entry.order_id)}
    )
    with pytest.raises(ValueError, match="already bound"):
        journal.append(duplicate)
    assert journal.append(activation)
    sale = partial_fill.model_copy(
        update={
            "fill_id": "exit-fill",
            "broker_order_id": actual_exit.order_id,
            "remaining_quantity": Decimal(0),
            "event_time": DECISION + timedelta(milliseconds=2200),
            "available_at": DECISION + timedelta(milliseconds=2400),
        }
    )
    assert journal.append(sale)
    wallet, orders, fills = journal.replay(sale.available_at)
    assert wallet.shares == 0 and wallet.cash.pending[0].amount == 100
    assert [state.broker_order_id for state in orders] == [entry.order_id, actual_exit.order_id]
    assert [fill.fill_id for fill in fills] == [partial_fill.fill_id, sale.fill_id]


def test_exit_requires_all_entry_fills_reported_by_cancellation(
    tmp_path, closing_fixture, partial_fill
):
    fixture = closing_fixture.model_copy(update={"require_broker_order": True})
    journal = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite3", RUN, fixture)
    binding = broker_order(fixture.intent)
    assert journal.append(update("activate", 100, 100).model_copy(update={"broker_order": binding}))
    assert journal.append(partial_fill.model_copy(update={"broker_order_id": binding.order_id}))
    cancellation = update("cancel", 1000, 1100).model_copy(
        update={"broker_order": binding.model_copy(update={"filled_quantity": Decimal(2)})}
    )
    assert journal.append(cancellation)
    closeout = fixture.exit_intent
    activation = update("activate", 2100, 2300).model_copy(
        update={
            "event_id": "exit-activation",
            "client_order_id": closeout.client_order_id,
            "broker_order": broker_order(closeout, "separate-broker-exit"),
        }
    )
    with pytest.raises(ValueError, match="resolved entry and visible holdings"):
        journal.append(activation)
    assert journal.append(
        partial_fill.model_copy(
            update={
                "fill_id": "delayed-entry-fill",
                "broker_order_id": binding.order_id,
                "remaining_quantity": Decimal(2),
                "event_time": DECISION + timedelta(milliseconds=900),
                "available_at": DECISION + timedelta(milliseconds=1300),
            }
        )
    )
    assert journal.append(activation)
    wallet, (_, sell_order), _ = journal.replay(activation.available_at)
    assert wallet.shares == 2 and sell_order.status == "open"


def test_order_timeline_reconstructs_receipt_time_state_from_a_new_process(
    tmp_path, closing_fixture, partial_fill
):
    path = tmp_path / "timeline.sqlite3"
    journal = SyntheticOrderJournal.initialize(path, RUN, closing_fixture)
    assert journal.append(update("activate", 100, 100))
    quote = Quote(timestamp=partial_fill.event_time, bid=99, ask=100, bid_size=1, ask_size=1)
    quoted_fill = partial_fill.model_copy(update={"quote_at_fill": quote})
    assert journal.append(quoted_fill)
    cancellation_at_fill_receipt = update("cancel", 350, 400)
    assert journal.append(cancellation_at_fill_receipt)
    assert not journal.append(cancellation_at_fill_receipt)

    exit_intent = closing_fixture.exit_intent
    exit_opened = exit_intent.available_at + timedelta(milliseconds=100)
    assert journal.append(
        OrderUpdate(
            event_id="exit-activation",
            client_order_id=exit_intent.client_order_id,
            action="activate",
            event_time=exit_opened,
            available_at=exit_opened,
            session_date=DECISION.date(),
        )
    )
    sale = partial_fill.model_copy(
        update={
            "fill_id": "exit-fill",
            "broker_order_id": exit_intent.client_order_id,
            "remaining_quantity": Decimal(0),
            "event_time": exit_opened + timedelta(milliseconds=100),
            "available_at": exit_opened + timedelta(milliseconds=200),
        }
    )
    assert journal.append(sale)

    before = journal.timeline(quoted_fill.event_time)
    assert before["checkpoints"][-1]["cash"]["position"] is None
    assert before["checkpoints"][-1]["orders"][0]["reserved_cash"] == "404"
    assert before["checkpoints"][-1]["receipts"] == []
    assert exit_intent.client_order_id not in json.dumps(before)

    command = Path(__file__).resolve().parents[1] / "scripts/show_synthetic_order_timeline.py"
    result = subprocess.run(
        [
            sys.executable,
            str(command),
            "--order-journal",
            str(path),
            "--run-id",
            RUN,
            "--as-of",
            sale.available_at.isoformat(),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    report = json.loads(result.stdout)
    assert report["order_journal_sha256"] == journal.evidence_digest(sale.available_at)
    by_cutoff = {row["as_of_utc"]: row for row in report["checkpoints"]}
    during = by_cutoff[quoted_fill.available_at.isoformat()]
    purchase, cancellation = during["receipts"]
    assert purchase["fill_id"] == quoted_fill.fill_id
    assert purchase["quote_at_fill"]["ask"] == "100"
    assert cancellation["action"] == "cancel"
    assert during["orders"][0]["status"] == "cancelled"
    assert during["orders"][0]["reserved_cash"] == "0"
    assert during["cash"]["position"]["shares"] == 1
    assert by_cutoff[exit_intent.available_at.isoformat()]["orders"][1]["status"] == "planned"
    closed = by_cutoff[sale.available_at.isoformat()]
    assert closed["cash"]["position"] is None
    assert closed["cash"]["settled_cash"] == "405"
    assert closed["cash"]["pending"] == [
        {"amount": "100", "settles_on": closing_fixture.settles_on.isoformat()}
    ]


def test_order_timeline_checks_quotes_against_each_stage_clock(tmp_path, opening, partial_fill):
    path = tmp_path / "quote-evidence.sqlite3"
    journal = SyntheticOrderJournal.initialize(path, RUN, opening)
    activation = update("activate", 100, 150)
    assert journal.append(activation)
    decision = Quote(timestamp=DECISION, bid=99, ask=101, bid_size=4, ask_size=4)
    submission = decision.model_copy(update={"timestamp": activation.event_time})
    at_fill = decision.model_copy(update={"timestamp": partial_fill.event_time})
    assert journal.append(
        partial_fill.model_copy(
            update={
                "quote_at_decision": decision,
                "quote_at_submission": submission,
                "quote_at_fill": at_fill,
            }
        )
    )

    def observation(quote, available, identifier):
        return MarketObservation(
            event_time=quote.timestamp,
            available_at=available,
            session_date=DECISION.date(),
            instrument_id=SYMBOL,
            symbol=SYMBOL,
            feed="synthetic",
            adjustment="raw",
            exchange_timestamp=quote.timestamp,
            received_time=available,
            retrieval_time=available,
            availability_basis="observed_receipt",
            vendor_response_hash=identifier,
            quote=quote,
        )

    late = partial_fill.available_at + timedelta(microseconds=1)
    late_submission = observation(submission, activation.available_at, "late-submission-book")
    earlier_receipt = activation.available_at - timedelta(microseconds=1)
    different_fill = observation(
        at_fill.model_copy(update={"bid_size": Decimal(1)}),
        at_fill.timestamp,
        "different-fill-size",
    )
    tape = (
        observation(decision, activation.available_at, "repeated-decision-book"),
        observation(decision, DECISION, "decision-book"),
        late_submission,
        late_submission.model_copy(update={"received_time": earlier_receipt}),
        different_fill,
        observation(at_fill, late, "late-fill-book"),
    )
    at_receipt_report = journal.timeline(partial_fill.available_at, quote_tape=tape)
    assert at_receipt_report == journal.timeline(partial_fill.available_at, quote_tape=tape[:-1])
    assert at_receipt_report["quote_tape_evidence"]["receipt_count"] == 5
    (at_receipt,) = at_receipt_report["fill_quote_evidence"]
    assert at_receipt["decision_quote"]["status"] == "observed_by_stage"
    assert at_receipt["decision_quote"]["vendor_response_hash"] == "decision-book"
    assert at_receipt["submission_quote"]["status"] == "observed_after_stage"
    assert at_receipt["submission_quote"]["stage_at_utc"] == activation.event_time.isoformat()
    assert at_receipt["submission_quote"]["received_at_utc"] == earlier_receipt.isoformat()
    assert at_receipt["fill_quote"]["status"] == "matching_receipt_not_observed"
    assert "late-fill-book" not in json.dumps(at_receipt)

    archive = tmp_path / "quotes.jsonl"
    archive.write_text("\n".join(row.model_dump_json() for row in tape) + "\n")
    command = Path(__file__).resolve().parents[1] / "scripts/show_synthetic_order_timeline.py"
    result = subprocess.run(
        [
            sys.executable,
            str(command),
            "--order-journal",
            str(path),
            "--run-id",
            RUN,
            "--as-of",
            late.isoformat(),
            "--quote-tape",
            str(archive),
        ],
        check=True,
        capture_output=True,
        text=True,
    )
    report = json.loads(result.stdout)
    assert report == journal.timeline(late, quote_tape=reversed(tape))
    tape_evidence = report["quote_tape_evidence"]
    assert tape_evidence["schema"] == "synthetic_quote_receipts_v1"
    assert tape_evidence["receipt_count"] == 6
    assert tape_evidence["sha256"] != at_receipt_report["quote_tape_evidence"]["sha256"]
    assert len(tape_evidence["sha256"]) == 64
    assert report["order_journal_sha256"] == at_receipt_report["order_journal_sha256"]

    changed = tuple(
        row.model_copy(update={"vendor_response_hash": "revised"}) if row == different_fill else row
        for row in tape
    )
    changed_report = journal.timeline(late, quote_tape=changed)
    assert changed_report["fill_quote_evidence"] == report["fill_quote_evidence"]
    assert changed_report["quote_tape_evidence"]["sha256"] != tape_evidence["sha256"]

    (checked,) = report["fill_quote_evidence"]
    assert checked["fill_quote"]["status"] == "observed_after_stage"
    assert checked["fill_quote"]["stage_at_utc"] == partial_fill.event_time.isoformat()
    assert checked["fill_quote"]["available_at_utc"] == late.isoformat()
    assert report["order_journal_sha256"] == journal.evidence_digest(late)


def test_html_timeline_preserves_the_snapshot_and_keeps_journal_text_inert(tmp_path, opening):
    path = tmp_path / "timeline.sqlite3"
    run_id = "synthetic</script><script>unexpected()</script>"
    journal = SyntheticOrderJournal.initialize(path, run_id, opening)
    command = Path(__file__).resolve().parents[1] / "scripts/show_synthetic_order_timeline.py"
    result = subprocess.run(
        [
            sys.executable,
            str(command),
            "--order-journal",
            str(path),
            "--run-id",
            run_id,
            "--as-of",
            DECISION.isoformat(),
            "--format",
            "html",
        ],
        check=True,
        capture_output=True,
        text=True,
    )

    assert result.stdout.startswith("<!doctype html>\n")
    assert run_id not in result.stdout
    _, marker, script = result.stdout.partition(
        '<script type="application/json" id="timeline-data">'
    )
    assert marker
    assert json.loads(script.split("</script>", 1)[0]) == journal.timeline(DECISION)


def test_fresh_process_confirms_shutdown_from_the_same_entry_and_exit_history(
    tmp_path, closing_fixture, partial_fill
):
    orders_path = tmp_path / "orders.sqlite3"
    halt_path = tmp_path / "halt.sqlite3"
    receipts = tmp_path / "shutdown-receipts"
    orders = SyntheticOrderJournal.initialize(orders_path, RUN, closing_fixture)
    halt = HaltJournal.initialize(halt_path, RUN)
    assert orders.append(update("activate", 100, 100))
    assert orders.append(partial_fill)
    halted_at = DECISION + timedelta(milliseconds=800)
    assert halt.record_shutdown("daily", at=halted_at) == halted_at
    assert latest_synthetic_shutdown_check(halt, "daily", receipts) is None
    missing_at = halted_at + timedelta(milliseconds=1)
    before_cancellation = orders.evidence_digest(missing_at)
    missing = check_synthetic_shutdown(
        halt,
        orders,
        "daily",
        None,
        as_of=missing_at,
        max_snapshot_age=timedelta(seconds=2),
        receipt_directory=receipts,
    )
    assert latest_synthetic_shutdown_check(halt, "daily", receipts) == missing
    assert missing.reasons == ("snapshot_unavailable",)
    assert missing.held_shares is None and missing.open_order_count is None
    cancellation = update("cancel", 1500, 1600)
    assert orders.append(cancellation)
    assert orders.evidence_digest(missing_at) == before_cancellation
    assert orders.evidence_digest(cancellation.available_at) != before_cancellation

    after_cancel = independent_snapshot(cancellation.available_at, reserved=0, orders=())
    unresolved = check_synthetic_shutdown(
        halt,
        orders,
        "daily",
        after_cancel,
        as_of=after_cancel.available_at,
        max_snapshot_age=timedelta(seconds=2),
        receipt_directory=receipts,
    )
    assert (unresolved.state, unresolved.held_shares, unresolved.open_order_count) == (
        "exposure_unresolved",
        1,
        0,
    )
    command = [
        sys.executable,
        str(Path(__file__).resolve().parents[1] / "scripts/check_synthetic_shutdown_status.py"),
        "--halt-journal",
        str(halt_path),
        "--receipt-directory",
        str(receipts),
        "--run-id",
        RUN,
        "--shutdown-id",
        "daily",
        "--order-journal",
        str(orders_path),
    ]
    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 3, status.stderr
    alert = json.loads(status.stdout)
    assert alert["operator_attention_required"] is True
    assert alert["reasons"] == ["position_still_held"]
    assert (alert["held_shares"], alert["open_order_count"]) == (1, 0)

    unresolved_path = receipts / _receipt_name(RUN, "daily", after_cancel.available_at)
    unresolved_account = receipts / f"account-evidence-{unresolved_path.name}"
    retained_unresolved = unresolved_path.read_bytes()
    retained_unresolved_account = unresolved_account.read_bytes()
    altered = json.loads(retained_unresolved)
    unresolved_path.write_text(json.dumps({**altered, "held_shares": 5}))
    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 3, status.stderr
    alert = json.loads(status.stdout)
    assert alert["state"] == "account_unverified"
    assert alert["held_shares"] is None and alert["open_order_count"] is None
    assert "does not match the retained check" in alert["detail"]
    unresolved_path.write_bytes(retained_unresolved)

    # An older unresolved check needs its original account evidence to expose quantities.
    unresolved_account.unlink()
    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 3, status.stderr
    alert = json.loads(status.stdout)
    assert alert["state"] == "account_unverified"
    assert alert["held_shares"] is None and alert["open_order_count"] is None
    assert "snapshot and age limit were not retained" in alert["detail"]
    assert (
        check_synthetic_shutdown(
            halt,
            orders,
            "daily",
            after_cancel,
            as_of=after_cancel.available_at,
            max_snapshot_age=timedelta(seconds=2),
            receipt_directory=receipts,
        )
        == unresolved
    )
    assert unresolved_path.read_bytes() == retained_unresolved
    assert unresolved_account.read_bytes() == retained_unresolved_account

    premature = check_synthetic_shutdown(
        halt,
        orders,
        "daily",
        after_cancel.model_copy(update={"held_shares": 0}),
        as_of=after_cancel.available_at,
        max_snapshot_age=timedelta(seconds=2),
    )
    assert premature.reasons == ("holdings_mismatch",)
    with pytest.raises(ValueError, match="Changed inputs or result"):
        check_synthetic_shutdown(
            halt,
            orders,
            "daily",
            after_cancel.model_copy(update={"held_shares": 0}),
            as_of=after_cancel.available_at,
            max_snapshot_age=timedelta(seconds=2),
            receipt_directory=receipts,
        )

    exit_id = closing_fixture.exit_intent.client_order_id
    exit_activation = update("activate", 2100, 2100).model_copy(
        update={"event_id": "exit-active", "client_order_id": exit_id}
    )
    exit_fill = partial_fill.model_copy(
        update={
            "fill_id": "exit-fill",
            "broker_order_id": exit_id,
            "remaining_quantity": Decimal(0),
            "event_time": DECISION + timedelta(milliseconds=2200),
            "available_at": DECISION + timedelta(milliseconds=2300),
        }
    )
    reopened = SyntheticOrderJournal(orders_path, RUN)
    assert reopened.append(exit_activation)
    assert reopened.append(exit_fill)
    assert not reopened.append(exit_fill)
    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 3, status.stderr
    assert json.loads(status.stdout) == json.loads(
        json.dumps({**asdict(unresolved), "operator_attention_required": True}, default=str)
    )
    snapshot = independent_snapshot(
        exit_fill.available_at, held=0, reserved=0, orders=()
    ).model_copy(
        update={
            "pending_sale_credits": (CashCredit(settles_on=closing_fixture.settles_on, amount=100),)
        }
    )

    reader = subprocess.run(
        [
            sys.executable,
            "-c",
            """
import sys
from datetime import timedelta
from pathlib import Path
from buddycore.halt import HaltJournal
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal
from tradingbuddy.research.synthetic_order_reconciliation import SyntheticAccountSnapshot
from tradingbuddy.research.synthetic_shutdown import (
    check_synthetic_shutdown, latest_synthetic_shutdown_check,
)

order_path, halt_path, receipt_directory, run_id = sys.argv[1:]
halt = HaltJournal(Path(halt_path), run_id)
receipts = Path(receipt_directory)
orders = SyntheticOrderJournal(Path(order_path), run_id)
snapshot = SyntheticAccountSnapshot.model_validate_json(sys.stdin.read())
unresolved = latest_synthetic_shutdown_check(halt, 'daily', receipts)
assert (unresolved.state, unresolved.held_shares, unresolved.open_order_count) == (
    'exposure_unresolved', 1, 0,
)
before_fill = snapshot.event_time - timedelta(milliseconds=1)
prior, final = orders.replay_at(before_fill, snapshot.event_time)
assert (prior[0].shares, tuple(order.status for order in prior[1])) == (1, ('cancelled', 'open'))
assert (final[0].shares, tuple(order.status for order in final[1])) == (0, ('cancelled', 'filled'))
assert len(final[2]) == 2
report = check_synthetic_shutdown(
    halt, orders, 'daily', snapshot,
    as_of=snapshot.available_at, max_snapshot_age=timedelta(seconds=2),
    receipt_directory=receipts,
)
assert latest_synthetic_shutdown_check(halt, 'daily', receipts) == report
""",
            str(orders_path),
            str(halt_path),
            str(receipts),
            RUN,
        ],
        input=snapshot.model_dump_json(),
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert reader.returncode == 0, reader.stderr
    confirmed = latest_synthetic_shutdown_check(halt, "daily", receipts)
    assert confirmed.state == "confirmed_flat"
    assert confirmed.halted_at == halted_at == halt.shutdown_evidence("daily")[0]
    assert confirmed.held_shares == confirmed.open_order_count == 0
    # A newly recorded check with an older fixture cutoff leaves the latest receipt in place.
    check_synthetic_shutdown(
        halt,
        orders,
        "daily",
        None,
        as_of=missing_at + timedelta(milliseconds=1),
        max_snapshot_age=timedelta(seconds=2),
        receipt_directory=receipts,
    )
    assert latest_synthetic_shutdown_check(halt, "daily", receipts) == confirmed
    assert latest_synthetic_shutdown_check(halt, "different", receipts) is None

    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 0, status.stderr
    assert json.loads(status.stdout)["operator_attention_required"] is False

    for unavailable in (command[:-2], command[:-1] + [str(tmp_path / "absent.sqlite3")]):
        status = subprocess.run(unavailable, text=True, capture_output=True, timeout=10)
        assert status.returncode == 3, status.stdout
        alert = json.loads(status.stdout)
        assert alert["reasons"] == ["shutdown_order_evidence_unverifiable"]
        assert alert["held_shares"] is None and alert["open_order_count"] is None

    # A different journal carrying the same run ID cannot clear the flag.
    moved_orders = tmp_path / "moved-orders.sqlite3"
    orders_path.rename(moved_orders)
    try:
        SyntheticOrderJournal.initialize(orders_path, RUN, closing_fixture)
        status = subprocess.run(command, text=True, capture_output=True, timeout=10)
        assert status.returncode == 3, status.stdout
        assert (
            json.loads(status.stdout)["detail"]
            == "Shutdown order evidence disagrees with the journal"
        )
    finally:
        moved_orders.rename(orders_path)

    # A legacy order-only receipt needs its original account evidence before it clears.
    newest = max(receipts.glob("shutdown-*.json"))
    proof = receipts / f"order-evidence-{newest.name}"
    account_proof = receipts / f"account-evidence-{newest.name}"
    retained_confirmation = newest.read_bytes()
    retained_account_proof = account_proof.read_bytes()
    payload = json.loads(retained_account_proof)
    assert payload["snapshot"] == snapshot.model_dump(mode="json")
    assert payload["snapshot_age_limit_microseconds"] == 2_000_000
    account_proof.write_text(json.dumps({**payload, "snapshot_age_limit_microseconds": 2_000_001}))
    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 3, status.stdout
    assert "does not match the retained check" in json.loads(status.stdout)["detail"]

    stale_inputs = {key: value for key, value in payload.items() if key != "evidence_sha256"}
    stale_inputs["snapshot_age_limit_microseconds"] = 1
    account_proof.write_text(
        json.dumps({**stale_inputs, "evidence_sha256": _payload_sha256(stale_inputs)})
    )
    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 3, status.stdout
    assert "does not reproduce the retained account state" in json.loads(status.stdout)["detail"]

    account_proof.unlink()
    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 3, status.stdout
    assert "snapshot and age limit were not retained" in json.loads(status.stdout)["detail"]
    proof.unlink()
    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 3, status.stdout
    check_synthetic_shutdown(
        halt,
        orders,
        "daily",
        snapshot,
        as_of=snapshot.available_at,
        max_snapshot_age=timedelta(seconds=2),
        receipt_directory=receipts,
    )
    assert newest.read_bytes() == retained_confirmation
    assert account_proof.read_bytes() == retained_account_proof
    assert subprocess.run(command, text=True, capture_output=True, timeout=10).returncode == 0

    # A receipt cannot independently clear a shutdown whose journal is unavailable.
    absent_halt = HaltJournal(tmp_path / "missing-halt.sqlite3", RUN)
    with pytest.raises(sqlite3.Error):
        latest_synthetic_shutdown_check(absent_halt, "daily", receipts)
    assert not absent_halt.path.exists()

    payload = json.loads(newest.read_bytes())
    newest.write_text(json.dumps({**payload, "held_shares": 1}))
    status = subprocess.run(command, text=True, capture_output=True, timeout=10)
    assert status.returncode == 3, status.stderr
    alert = json.loads(status.stdout)
    assert alert["operator_attention_required"] is True
    assert alert["reasons"] == ["shutdown_receipt_unverifiable"]
    assert alert["held_shares"] is None and alert["open_order_count"] is None


def test_operator_replays_account_evidence_before_clearing_flat_claim(
    tmp_path, opening, partial_fill
):
    orders = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite", RUN, opening)
    halt = HaltJournal.initialize(tmp_path / "halt.sqlite", RUN)
    assert orders.append(update("activate", 100, 100))
    assert orders.append(partial_fill)
    halted_at = DECISION + timedelta(milliseconds=800)
    assert halt.record_shutdown("daily", at=halted_at) == halted_at
    checked = DECISION + timedelta(seconds=1)
    report = SyntheticShutdownCheck(RUN, "daily", checked, halted_at, "confirmed_flat", (), 0, 0)
    receipt = tmp_path / _receipt_name(RUN, "daily", checked)
    receipt.write_text(json.dumps(asdict(report), default=str))
    order_digest = orders.evidence_digest(checked)
    (tmp_path / f"order-evidence-{receipt.name}").write_text(
        json.dumps({"order_journal_sha256": order_digest})
    )
    snapshot = independent_snapshot(
        checked - timedelta(milliseconds=10), held=0, reserved=0, orders=()
    )
    inputs = {
        "shutdown_receipt_sha256": _payload_sha256(asdict(report)),
        "order_journal_sha256": order_digest,
        "snapshot_age_limit_microseconds": 2_000_000,
        "snapshot": snapshot.model_dump(mode="json"),
    }
    (tmp_path / f"account-evidence-{receipt.name}").write_text(
        json.dumps({**inputs, "evidence_sha256": _payload_sha256(inputs)})
    )

    status = subprocess.run(
        [
            sys.executable,
            str(Path(__file__).resolve().parents[1] / "scripts/check_synthetic_shutdown_status.py"),
            "--halt-journal",
            str(halt.path),
            "--order-journal",
            str(orders.path),
            "--receipt-directory",
            str(tmp_path),
            "--run-id",
            RUN,
            "--shutdown-id",
            "daily",
        ],
        text=True,
        capture_output=True,
        timeout=10,
    )
    assert status.returncode == 3, status.stderr
    result = json.loads(status.stdout)
    assert result["state"] == "account_unverified"
    assert result["operator_attention_required"] is True
    assert result["held_shares"] is None and result["open_order_count"] is None
    assert "does not reproduce the retained account state" in result["detail"]


def test_exit_rejects_cancellation_received_after_its_decision(
    tmp_path, closing_fixture, partial_fill
):
    journal = SyntheticOrderJournal.initialize(tmp_path / "orders.sqlite3", RUN, closing_fixture)
    assert journal.append(update("activate", 100, 100))
    assert journal.append(partial_fill)
    activation = update("activate", 2100, 2100).model_copy(
        update={
            "event_id": "exit-active",
            "client_order_id": closing_fixture.exit_intent.client_order_id,
        }
    )
    with pytest.raises(ValueError, match="resolved entry and visible holdings"):
        journal.append(activation)
    assert journal.append(update("cancel", 1500, 2050))
    with pytest.raises(ValueError, match="resolved entry and visible holdings"):
        journal.append(activation)
    account, (entry,), fills = journal.replay(activation.available_at)
    assert (account.shares, entry.status, fills) == (1, "cancelled", (partial_fill,))
