import json
import select
import signal
import sqlite3
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.accounting import CashAccount
from buddycore.contracts import Fill, MarketObservation, Quote
from tradingbuddy.data.access import RestrictedDataError
from tradingbuddy.research.limit_rehearsal import OrderUpdate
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

DECISION = datetime(2027, 2, 1, 14, 32, tzinfo=UTC)
ORDER_ID = "synthetic-spy:2027-02-01:variable"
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


def test_fresh_process_rebuilds_partial_fill_and_reservation_after_writer_is_killed(
    tmp_path, opening, partial_fill
):
    path = tmp_path / "rehearsal.sqlite3"
    activation = update("activate", 100, 100)
    cancellation = update("cancel", 5000, 5300)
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
from pathlib import Path
from buddycore.contracts import Fill
from tradingbuddy.research.limit_rehearsal import OrderUpdate
from tradingbuddy.research.synthetic_order_journal import SyntheticOrderJournal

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

before = view(fill.event_time)
recovered = view(fill.available_at)
deduplicated = not journal.append(fill)
assert journal.append(cancel)
cancel_in_flight = view(cancel.event_time)
after = view(cancel.available_at)
print(json.dumps([before, recovered, deduplicated, cancel_in_flight, after]))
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
        [0, "505", "404", 0, "open"],
        [1, "405", "303", 1, "open"],
        True,
        [1, "405", "303", 1, "open"],
        [1, "405", "0", 1, "cancelled"],
    ]
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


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
