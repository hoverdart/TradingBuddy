"""Persist synthetic SPY execution receipts for an offline restart rehearsal."""

import json
import sqlite3
from collections import defaultdict
from collections.abc import Iterable, Sequence
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field, model_validator

from buddycore.contracts import Fill, MarketObservation, OrderIntent, UTCDateTime, utc
from buddycore.sqlite_recovery import committed_snapshot, stage_new_journal
from tradingbuddy.data.access import _check
from tradingbuddy.research.limit_rehearsal import (
    OrderState,
    OrderStateConflict,
    OrderUpdate,
    replay_limit_evidence,
)
from tradingbuddy.research.settlement_calendar import (
    PublishedSettlementDate,
    published_settlement_date,
)
from tradingbuddy.research.spy_allocation_rehearsal import SYMBOL, AllocationAccount
from tradingbuddy.research.synthetic_quote_evidence import check_fill_quotes

Receipt = Fill | OrderUpdate


class SyntheticLimitFixture(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    opening: AllocationAccount
    intent: OrderIntent
    close_at: UTCDateTime
    settles_on: date
    exit_intent: OrderIntent | None = None
    settlement_notice: PublishedSettlementDate | None = Field(
        default=None, exclude_if=lambda notice: notice is None
    )
    require_broker_order: bool = Field(
        default=False, strict=True, exclude_if=lambda required: not required
    )
    require_settlement_receipts: bool = Field(
        default=False, strict=True, exclude_if=lambda required: not required
    )

    @model_validator(mode="after")
    def check_settlement_notice(self) -> "SyntheticLimitFixture":
        if self.require_settlement_receipts and not self.require_broker_order:
            raise ValueError("Exact settlement receipts require broker-bound orders")
        notice = self.settlement_notice
        if notice is not None and (
            notice.settles_on != self.settles_on
            or notice.settles_on <= self.intent.session_date
            or utc(notice.available_at) > self.intent.available_at
            or not notice.source_url.strip()
        ):
            raise ValueError("Invalid published settlement notice for the synthetic decision")
        return self

    def _replay_order(
        self,
        wallet: AllocationAccount,
        intent: OrderIntent,
        evidence: Sequence[Receipt],
        cutoff: datetime,
    ) -> tuple[AllocationAccount, tuple[OrderState, ...], tuple[Fill, ...]]:
        return replay_limit_evidence(
            wallet,
            symbols=(SYMBOL,),
            intents=(intent,),
            evidence=evidence,
            decision_at=intent.available_at,
            as_of=cutoff,
            close_at=self.close_at,
            settles_on=self.settles_on,
            require_broker_order=self.require_broker_order,
        )

    def replay(
        self, evidence: tuple[Receipt, ...], as_of: datetime
    ) -> tuple[AllocationAccount, tuple[OrderState, ...], tuple[Fill, ...]]:
        cutoff = utc(as_of)
        account, decision = self.opening.cash, self.intent.available_at
        if (
            cutoff < decision
            or self.settles_on <= account.session_date
            or (account.position is not None and account.position.symbol != SYMBOL)
        ):
            raise ValueError("Invalid synthetic opening balance, cutoff, or settlement date")
        exit_intent = self.exit_intent
        if exit_intent is None:
            return self._replay_order(self.opening, self.intent, evidence, cutoff)

        exit_at = exit_intent.available_at
        if (
            self.intent.side != "buy"
            or exit_intent.side != "sell"
            or exit_intent.client_order_id == self.intent.client_order_id
            or exit_at <= decision
        ):
            raise ValueError("Synthetic exit requires a distinct sell instruction after the entry")
        self._replay_order(self.opening, exit_intent, (), exit_at)

        entry_receipts, exit_receipts = [], []
        broker_bindings = {}
        for event in evidence:
            if event.available_at > cutoff:
                continue
            if isinstance(event, Fill):
                order_id = (
                    broker_bindings.get(event.broker_order_id)
                    if self.require_broker_order
                    else event.broker_order_id
                )
            else:
                order_id = event.client_order_id
                if event.binds_broker_order:
                    prior = broker_bindings.setdefault(event.broker_order.order_id, order_id)
                    if prior != order_id:
                        raise ValueError("Broker order ID is already bound to an instruction")
            if order_id == exit_intent.client_order_id:
                exit_receipts.append(event)
            else:
                entry_receipts.append(event)

        entry = self._replay_order(self.opening, self.intent, entry_receipts, cutoff)
        wallet, (entry_order,), entry_fills = entry
        # The terminal entry and resulting holdings must be knowable at the exit decision.
        if (
            cutoff < exit_at
            or entry_order.status not in ("cancelled", "filled")
            or entry_order.cancellation_fills_incomplete
            or not wallet.shares
            or any(event.available_at > exit_at for event in entry_receipts)
        ):
            if exit_receipts:
                raise ValueError("Synthetic exit requires a resolved entry and visible holdings")
            return entry

        wallet, exit_orders, exit_fills = self._replay_order(
            wallet, exit_intent, exit_receipts, cutoff
        )
        return wallet, (entry_order, *exit_orders), (*entry_fills, *exit_fills)


def digest(payload: str) -> str:
    return sha256(payload.encode()).hexdigest()


def receipt_key(event: Receipt) -> tuple[str, str]:
    if isinstance(event, Fill):
        return "fill", event.fill_id
    return "update", event.event_id


def same_event(committed: Receipt, delivered: Receipt) -> bool:
    return committed == delivered.model_copy(update={"available_at": committed.available_at})


class OrderReceiptConflict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    available_at_utc: UTCDateTime
    refused_receipt: Receipt
    admitted_receipt_count: int | None = Field(
        default=None, gt=0, exclude_if=lambda count: count is None
    )


@dataclass(frozen=True)
class OrderJournalEvidence:
    run_id: str
    cutoff: datetime
    fixture: SyntheticLimitFixture
    receipts: tuple[Receipt, ...]
    conflict: OrderReceiptConflict | None = None

    @property
    def sha256(self) -> str:
        payload = {
            "fixture": self.fixture.model_dump(mode="json"),
            "receipts": [receipt.model_dump(mode="json") for receipt in self.receipts],
        }
        if self.conflict is not None:
            payload["receipt_conflict"] = self.conflict.model_dump(mode="json")
        return digest(json.dumps(payload, sort_keys=True, separators=(",", ":")))

    def replay_at(self, *cutoffs: datetime):
        if any(utc(cutoff) > self.cutoff for cutoff in cutoffs):
            raise ValueError("Replay exceeds the order evidence cutoff")
        return tuple(self.fixture.replay(self.receipts, cutoff) for cutoff in cutoffs)


@dataclass(frozen=True)
class SubsequentOrderEvidence:
    newest_receipt_at: datetime | None
    conflict: OrderReceiptConflict | None


class SyntheticOrderJournal:
    """Rebuild the fixture wallet from its opening state and committed receipts."""

    def __init__(self, path: Path, run_id: str):
        if not run_id.strip():
            raise ValueError("A synthetic journal run identifier is required")
        self.path = _check(path, collection=True)
        self.run_id = run_id

    @classmethod
    def initialize_with_published_settlement(
        cls,
        path: Path,
        run_id: str,
        *,
        opening: AllocationAccount,
        intent: OrderIntent,
        close_at: datetime,
        exit_intent: OrderIntent | None = None,
        require_broker_order: bool = False,
        require_settlement_receipts: bool = False,
    ):
        """Pin a published settlement date at the opening decision for offline replay."""
        settlement = published_settlement_date(opening.cash.session_date, as_of=intent.available_at)
        if settlement is None:
            raise ValueError("No published settlement date available at the synthetic decision")
        return cls.initialize(
            path,
            run_id,
            SyntheticLimitFixture(
                opening=opening,
                intent=intent,
                close_at=close_at,
                settles_on=settlement.settles_on,
                exit_intent=exit_intent,
                settlement_notice=settlement,
                require_broker_order=require_broker_order,
                require_settlement_receipts=require_settlement_receipts,
            ),
        )

    @classmethod
    def initialize(cls, path: Path, run_id: str, fixture: SyntheticLimitFixture):
        fixture.check_settlement_notice()
        fixture.replay((), fixture.intent.available_at)
        journal = cls(path, run_id)
        with (
            stage_new_journal(journal.path) as staged,
            closing(cls(staged, run_id)._connect()) as connection,
            connection,
        ):
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """CREATE TABLE fixture (
                    singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                    run_id TEXT NOT NULL, payload TEXT NOT NULL, sha256 TEXT NOT NULL
                )"""
            )
            connection.execute(
                """CREATE TABLE receipts (
                    sequence INTEGER PRIMARY KEY,
                    kind TEXT NOT NULL CHECK (kind IN ('fill', 'update')),
                    event_id TEXT NOT NULL, payload TEXT NOT NULL, sha256 TEXT NOT NULL,
                    UNIQUE (kind, event_id)
                )"""
            )
            payload = fixture.model_dump_json(
                exclude={"exit_intent"} if fixture.exit_intent is None else None
            )
            connection.execute(
                "INSERT INTO fixture VALUES (1, ?, ?, ?)", (run_id, payload, digest(payload))
            )
        return journal

    def _connect(self, mode: str = "rw"):
        connection = sqlite3.connect(f"{self.path.as_uri()}?mode={mode}", uri=True, timeout=5)
        try:
            if mode == "rw":
                connection.execute("PRAGMA synchronous=FULL")
        except sqlite3.Error:
            connection.close()
            raise
        return connection

    def _load(self, connection) -> tuple[SyntheticLimitFixture, tuple[Receipt, ...]]:
        row = connection.execute(
            "SELECT run_id, payload, sha256 FROM fixture WHERE singleton = 1"
        ).fetchone()
        if row is None or row[0] != self.run_id or digest(row[1]) != row[2]:
            raise ValueError("Synthetic journal identity or fixture digest disagrees")
        fixture = SyntheticLimitFixture.model_validate_json(row[1])
        receipts = []
        for kind, identifier, payload, expected in connection.execute(
            "SELECT kind, event_id, payload, sha256 FROM receipts ORDER BY sequence"
        ):
            if kind not in {"fill", "update"} or digest(payload) != expected:
                raise ValueError("Synthetic journal receipt digest or type disagrees")
            event = (Fill if kind == "fill" else OrderUpdate).model_validate_json(payload)
            if receipt_key(event) != (kind, identifier):
                raise ValueError("Synthetic journal receipt identifier disagrees")
            receipts.append(event)
        return fixture, tuple(receipts)

    def _load_conflict(self, connection, fixture, receipts) -> OrderReceiptConflict | None:
        # Older journals have no conflict table until their first conflicting delivery.
        if not connection.execute(
            "SELECT 1 FROM sqlite_schema WHERE type = 'table' AND name = 'receipt_conflict'"
        ).fetchone():
            return None
        row = connection.execute(
            "SELECT payload, sha256 FROM receipt_conflict WHERE singleton = 1"
        ).fetchone()
        if row is None or digest(row[0]) != row[1]:
            raise ValueError("Synthetic receipt conflict digest disagrees")
        conflict = OrderReceiptConflict.model_validate_json(row[0])
        refused = conflict.refused_receipt
        if conflict.admitted_receipt_count is not None:
            prefix = receipts[: conflict.admitted_receipt_count]
            if len(prefix) != conflict.admitted_receipt_count or (
                conflict.available_at_utc != refused.available_at
                or refused.available_at < prefix[-1].available_at
            ):
                raise ValueError("Order state conflict disagrees with the admitted receipt prefix")
            try:
                fixture.replay((*prefix, refused), refused.available_at)
            except OrderStateConflict:
                return conflict
            raise ValueError("Retained order state conflict does not reproduce")
        committed = next(
            (item for item in receipts if receipt_key(item) == receipt_key(refused)), None
        )
        if (
            committed is None
            or same_event(committed, refused)
            or conflict.available_at_utc < max(committed.available_at, refused.available_at)
        ):
            raise ValueError("Synthetic receipt conflict disagrees with the committed receipt")
        return conflict

    def _record_conflict(self, connection, fixture, receipts, event, *, state_conflict=False):
        if self._load_conflict(connection, fixture, receipts) is not None:
            return
        connection.execute(
            """CREATE TABLE receipt_conflict (
                singleton INTEGER PRIMARY KEY CHECK (singleton = 1),
                payload TEXT NOT NULL, sha256 TEXT NOT NULL
            )"""
        )
        conflict = OrderReceiptConflict(
            available_at_utc=max(event.available_at, receipts[-1].available_at),
            refused_receipt=event,
            admitted_receipt_count=len(receipts) if state_conflict else None,
        )
        payload = conflict.model_dump_json()
        connection.execute(
            "INSERT INTO receipt_conflict VALUES (1, ?, ?)", (payload, digest(payload))
        )

    def append(self, event: Receipt) -> bool:
        """Commit a new receipt or keep the first availability time for a redelivery."""
        key = receipt_key(event)
        conflict = None
        with closing(self._connect()) as connection, connection:
            connection.execute("BEGIN IMMEDIATE")
            fixture, receipts = self._load(connection)
            previous = next((item for item in receipts if receipt_key(item) == key), None)
            if previous is not None:
                if same_event(previous, event):
                    return False
                self._record_conflict(connection, fixture, receipts, event)
                conflict = ValueError("Conflicting receipt requires reconciliation")
            else:
                if receipts and event.available_at < receipts[-1].available_at:
                    raise ValueError("Receipt predates the committed journal cutoff")
                try:
                    fixture.replay((*receipts, event), event.available_at)
                except OrderStateConflict as error:
                    self._record_conflict(connection, fixture, receipts, event, state_conflict=True)
                    conflict = error
                else:
                    payload = event.model_dump_json()
                    connection.execute(
                        "INSERT INTO receipts (kind, event_id, payload, sha256) "
                        "VALUES (?, ?, ?, ?)",
                        (*key, payload, digest(payload)),
                    )
        if conflict is not None:
            raise conflict
        return True

    def _snapshot(self) -> tuple[SyntheticLimitFixture, tuple[Receipt, ...]]:
        with committed_snapshot(self._connect) as connection:
            return self._load(connection)

    def replay_at(self, *cutoffs: datetime):
        """Project every cutoff from the same committed journal snapshot."""
        fixture, receipts = self._snapshot()
        return tuple(fixture.replay(receipts, cutoff) for cutoff in cutoffs)

    def replay(self, as_of: datetime):
        (state,) = self.replay_at(as_of)
        return state

    def evidence_digest(self, as_of: datetime) -> str:
        """Bind a verification to the opening fixture and receipts visible at its cutoff."""
        return self.evidence_at(as_of).sha256

    def subsequent_evidence(self, evidence: OrderJournalEvidence) -> SubsequentOrderEvidence:
        """Check for receipts or a conflict outside a previously verified snapshot."""
        with committed_snapshot(self._connect) as connection:
            fixture, receipts = self._load(connection)
            conflict = self._load_conflict(connection, fixture, receipts)
        visible = tuple(receipt for receipt in receipts if receipt.available_at <= evidence.cutoff)
        original = OrderJournalEvidence(
            self.run_id, evidence.cutoff, fixture, visible, conflict if evidence.conflict else None
        )
        if evidence.run_id != self.run_id or original.sha256 != evidence.sha256:
            raise ValueError("Shutdown order evidence changed during account verification")
        return SubsequentOrderEvidence(
            newest_receipt_at=receipts[-1].available_at if len(receipts) > len(visible) else None,
            conflict=conflict if evidence.conflict is None else None,
        )

    def evidence_at(
        self,
        as_of: datetime,
        *,
        receipt_count: int | None = None,
        conflict_seen: bool | None = None,
    ) -> OrderJournalEvidence:
        """Read the visible receipts, optionally bounded by a previously retained prefix."""
        cutoff = utc(as_of)
        with committed_snapshot(self._connect) as connection:
            fixture, receipts = self._load(connection)
            conflict = self._load_conflict(connection, fixture, receipts)
        if receipt_count is None:
            visible = tuple(receipt for receipt in receipts if receipt.available_at <= cutoff)
        else:
            visible = receipts[:receipt_count]
            if len(visible) != receipt_count or any(row.available_at > cutoff for row in visible):
                raise ValueError("Retained receipt count disagrees with the order journal cutoff")
        if conflict_seen is False or (conflict is not None and conflict.available_at_utc > cutoff):
            conflict = None
        if conflict_seen is True and conflict is None:
            raise ValueError("Retained receipt conflict is missing from the visible order journal")
        return OrderJournalEvidence(self.run_id, cutoff, fixture, visible, conflict)

    def timeline(
        self, as_of: datetime, *, quote_tape: Iterable[MarketObservation] | None = None
    ) -> dict:
        """Show the states and newly visible receipts at each cutoff in one journal snapshot."""
        cutoff = utc(as_of)
        evidence = self.evidence_at(cutoff)
        fixture, visible = evidence.fixture, evidence.receipts
        opening = fixture.intent.available_at
        if cutoff < opening:
            raise ValueError("The synthetic opening decision is after the timeline cutoff")
        by_cutoff = defaultdict(list)
        for receipt in visible:
            by_cutoff[receipt.available_at].append(receipt.model_dump(mode="json"))

        checkpoints = {opening, cutoff, *by_cutoff}
        if fixture.exit_intent is not None and fixture.exit_intent.available_at <= cutoff:
            checkpoints.add(fixture.exit_intent.available_at)
        states = []
        for at in sorted(checkpoints):
            wallet, orders, _ = fixture.replay(visible, at)
            states.append(
                {
                    "as_of_utc": at.isoformat(),
                    "cash": wallet.cash.model_dump(mode="json"),
                    "orders": [
                        {
                            "intent": order.intent.model_dump(mode="json"),
                            "status": order.status,
                            "remaining": str(order.remaining),
                            "reserved_cash": str(order.reserved_cash),
                            **(
                                {"broker_order_id": order.broker_order_id}
                                if order.broker_order_id
                                else {}
                            ),
                        }
                        for order in orders
                    ],
                    "receipts": by_cutoff.get(at, []),
                }
            )
        report = {
            "scope": "synthetic_order_journal_timeline",
            "run_id": self.run_id,
            "as_of_utc": cutoff.isoformat(),
            "order_journal_sha256": evidence.sha256,
            "checkpoints": states,
        }
        if evidence.conflict is not None:
            report["receipt_conflict"] = evidence.conflict.model_dump(mode="json")
        report.update(
            fixture.model_dump(
                mode="json",
                include={
                    "settlement_notice",
                    "require_broker_order",
                    "require_settlement_receipts",
                },
            )
        )
        if quote_tape is not None:
            intents = (
                (fixture.intent, fixture.exit_intent) if fixture.exit_intent else (fixture.intent,)
            )
            report.update(
                check_fill_quotes(
                    quote_tape,
                    intents,
                    visible,
                    session=fixture.opening.cash.session_date,
                    cutoff=cutoff,
                )
            )
        return report

    @contextmanager
    def hold_receipts(self):
        """Keep committed receipts fixed through a separate readiness check."""
        with closing(self._connect()) as connection:
            connection.execute("BEGIN IMMEDIATE")
            yield
