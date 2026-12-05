from dataclasses import replace
from datetime import timedelta

import pandas as pd

from buddycore.halt import HaltJournal, HealthSample
from tradingbuddy.research.alpaca_status_projection import visible_resume_after_halt
from tradingbuddy.research.alpaca_trading_status import (
    StatusReceipt,
    check_exchange_status,
    visible_trading_status,
)

START = pd.Timestamp("2026-12-04T14:35:00Z")
NS = pd.Timedelta(nanoseconds=1)
SECOND = pd.Timedelta(seconds=1)
SCOPE = {"feed": "sip", "symbol": "XLF", "session": START.date(), "subscribed_at": START}
AGES = {"max_data_age": timedelta(seconds=2), "max_heartbeat_age": timedelta(seconds=5)}


def status(code, event, received, *, tape="B"):
    return StatusReceipt(
        "sip", received, {"T": "s", "S": "XLF", "z": tape, "sc": code, "t": event.isoformat()}
    )


def state(receipts, cutoff, **changes):
    return visible_trading_status(receipts, as_of=cutoff, **{**SCOPE, **changes}).state


def test_delayed_halt_or_resume_changes_only_the_receipt_time_view():
    resume_start = status("3", START, START)
    halt = status("2", START + 2 * NS, START + 10 * NS)
    resume = status("3", START + 20 * NS, START + 30 * NS)
    receipts = [resume_start, halt, resume]
    assert state(receipts, halt.available_at - NS) == "resumed"
    assert state(receipts, halt.available_at) == "exchange_halt"
    assert state(receipts, resume.available_at - NS) == "exchange_halt"
    assert state(receipts, resume.available_at) == "resumed"


def test_quotation_resumption_and_unresolved_statuses_never_clear_a_halt():
    paused = status("P", START, START, tape="C")
    quote = status("Q", START + NS, START + 2 * NS, tape="C")
    resume = status("T", START + 3 * NS, START + 4 * NS, tape="C")
    contradictory = status("H", START + 3 * NS, START + 5 * NS, tape="C")
    assert state([paused, quote, resume], quote.available_at) == "quotation_only"
    assert state([paused, quote, resume], resume.available_at) == "resumed"
    assert (
        state([paused, quote, resume, contradictory], contradictory.available_at)
        == "exchange_status_conflict"
    )

    halt = status("2", START, START)
    indication = status("5", START + NS, START + NS)
    assert state([halt, indication], indication.available_at) == "exchange_halt"
    assert state([indication], indication.available_at) == "exchange_status_unverified"
    old_halt = status("2", START, START + 3 * NS)
    newer_resume = status("3", START + NS, START + 2 * NS)
    assert state([newer_resume, old_halt], old_halt.available_at) == "resumed"
    limit = status("F", START + 4 * NS, START + 4 * NS)
    assert state([newer_resume, limit], limit.available_at) == "exchange_limit_status"
    unknown = status("?", START + 5 * NS, START + 5 * NS)
    assert (
        state([newer_resume, limit, unknown], unknown.available_at)
        == "unrecognized_exchange_status"
    )


def test_post_halt_interval_requires_trade_resumption_on_the_current_subscription():
    halt = status("P", START, START, tape="C")
    quote = status("Q", START + SECOND, START + SECOND, tape="C")
    resume = status("T", START + 2 * SECOND, START + 3 * SECOND, tape="C")
    conflict = status("P", resume.available_at - SECOND, START + 4 * SECOND, tape="C")
    receipts = [halt, quote, resume, conflict]

    assert visible_resume_after_halt(receipts, as_of=resume.available_at - NS, **SCOPE) is None
    window = visible_resume_after_halt(receipts, as_of=resume.available_at, **SCOPE)
    assert window.event_at == START + 2 * SECOND
    assert window.available_at == resume.available_at
    assert visible_resume_after_halt(receipts, as_of=conflict.available_at, **SCOPE) is None

    restarted = {**SCOPE, "subscribed_at": quote.available_at}
    assert visible_resume_after_halt(receipts, as_of=resume.available_at, **restarted) is None
    delayed = {**SCOPE, "feed": "delayed_sip"}
    copies = [replace(receipt, feed="delayed_sip") for receipt in receipts]
    assert visible_resume_after_halt(copies, as_of=resume.available_at, **delayed) is None


def test_exchange_state_blocks_entries_and_restarts_require_new_receipts(tmp_path):
    path = tmp_path / "market-status.sqlite3"
    journal = HaltJournal.initialize(path, "synthetic-status")
    halt = status("2", START, START)
    resume = status("3", START + SECOND, START + 2 * SECOND)

    def check(decision, cutoff, evidence, **changes):
        sample = HealthSample(cutoff.to_pydatetime(), True, cutoff, cutoff, cutoff)
        return check_exchange_status(
            journal,
            decision,
            sample,
            evidence,
            **{**SCOPE, **changes},
            **AGES,
        )

    before = check("during-halt", START + SECOND, [halt, resume])
    assert not before.allowed and before.reasons == ("exchange_halt",)
    journal = HaltJournal(path, "synthetic-status")
    at_resume = check("resume", resume.available_at, [halt, resume])
    assert at_resume.allowed
    assert check("during-halt", resume.available_at, [halt, resume]).reasons == (
        "duplicate_decision",
    )
    after_reconnect = check(
        "after-reconnect", START + 4 * SECOND, [halt, resume], subscribed_at=START + 3 * SECOND
    )
    assert after_reconnect.reasons == ("exchange_status_unverified",)
    assert check(
        "late-feed", START + 4 * SECOND, [replace(resume, feed="delayed_sip")], feed="delayed_sip"
    ).reasons == ("delayed_exchange_status",)
    assert check("operator", START + 5 * SECOND, [resume], operator_halt=True).reasons == (
        "operator_halt",
    )
    assert check("later-resume", START + 6 * SECOND, [resume]).reasons == ("halt_latched",)
