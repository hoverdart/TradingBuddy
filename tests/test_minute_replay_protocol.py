from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest

from buddycore.contracts import Bar, MarketObservation, OrderIntent
from buddycore.execution.sim import SubsequentMinuteSimulator
from tradingbuddy.features import visible_minutes
from tradingbuddy.strategies.replay import entry_stop, execution_minute, exit_reason

OPEN = datetime(2024, 5, 24, 13, 30, tzinfo=UTC)
CLOSE = OPEN + timedelta(hours=6, minutes=30)
MINUTE = timedelta(minutes=1)


def minute(index, *, low="99", high="101", close="100", volume=100):
    start = OPEN + index * MINUTE
    end = start + MINUTE
    return MarketObservation(
        event_time=start,
        available_at=end,
        session_date=OPEN.date(),
        instrument_id="TEST",
        symbol="TEST",
        feed="synthetic",
        exchange_timestamp=start,
        received_time=None,
        retrieval_time=end,
        availability_basis="historical_bar_end_assumption",
        vendor_response_hash="fixture",
        adjustment="raw",
        bar=Bar(start=start, end=end, open="100", low=low, high=high, close=close, volume=volume),
    )


def test_h1_ignores_future_bar_and_rejects_missing_opening_minute():
    observations = [minute(i) for i in range(30)]
    trigger = minute(30, high="103", close="102")
    observations.append(trigger)
    args = {"session_open": OPEN, "session_close": CLOSE}

    assert entry_stop("H1", observations, as_of=trigger.event_time, **args) is None
    assert entry_stop("H1", observations, as_of=trigger.available_at, **args) == Decimal(99)
    assert entry_stop("H1", observations[1:], as_of=trigger.available_at, **args) is None
    args["session_close"] = OPEN + timedelta(hours=3, minutes=30)
    assert entry_stop("H1", observations, as_of=trigger.available_at, **args) is None


def test_h2_needs_six_prior_complete_candles_and_candidate_close():
    observations = [minute(i) for i in range(35)]
    observations[30] = minute(30, low="95")
    args = {"session_open": OPEN, "session_close": CLOSE}

    assert entry_stop("H2", observations, as_of=OPEN + 34 * MINUTE, **args) is None
    assert entry_stop("H2", observations, as_of=OPEN + 35 * MINUTE, **args) == Decimal("94.99")
    assert entry_stop("H2", observations[1:], as_of=OPEN + 35 * MINUTE, **args) is None


@pytest.mark.parametrize(("hypothesis", "completed"), [("H1", 31), ("H2", 35)])
def test_entry_requires_positive_volume_in_the_latest_completed_minute(hypothesis, completed):
    observations = [minute(i) for i in range(completed)]
    if hypothesis == "H1":
        observations[30] = minute(30, high="103", close="102")
    else:
        observations[30] = minute(30, low="95")
    current = observations[-1]
    args = {"session_open": OPEN, "session_close": CLOSE, "as_of": current.available_at}

    assert entry_stop(hypothesis, observations, **args) is not None
    observations[-1] = current.model_copy(
        update={"bar": current.bar.model_copy(update={"volume": 0})}
    )
    assert entry_stop(hypothesis, observations, **args) is None


def test_minute_visibility_waits_for_completion_and_honors_a_later_receipt():
    first, second = minute(0), minute(1)
    cutoff = first.available_at
    early_second = second.model_copy(update={"available_at": cutoff})
    late_first = first.model_copy(update={"available_at": cutoff + timedelta(microseconds=1)})

    assert visible_minutes([first, early_second], as_of=cutoff, session_open=OPEN) == {
        first.bar.start: first.bar
    }
    assert visible_minutes([late_first], as_of=cutoff, session_open=OPEN) == {}
    assert visible_minutes([late_first], as_of=late_first.available_at, session_open=OPEN) == {
        first.bar.start: first.bar
    }
    with pytest.raises(ValueError, match="available before completion"):
        visible_minutes([early_second], as_of=second.available_at, session_open=OPEN)


def test_later_designated_minute_fills_and_exit_precedence():
    decision = OPEN + 31 * MINUTE
    expected = execution_minute(decision, additional_delay=timedelta(0))
    order = OrderIntent(
        event_time=decision,
        available_at=decision,
        session_date=OPEN.date(),
        client_order_id="synthetic-buy",
        decision_id="synthetic",
        risk_id="synthetic",
        mode="replay",
        symbol="TEST",
        side="buy",
        notional=None,
        quantity=1,
        order_type="market",
        price_constraint="103",
        status="proposed",
        submission_deadline=decision + 3 * MINUTE,
    )
    simulator = SubsequentMinuteSimulator(spread_bps=Decimal(2), slippage_bps=Decimal(5))
    kwargs = {"fees": Decimal(0), "execution_start": expected}
    execution = minute(32)
    assert expected == execution.event_time
    assert simulator.fill(order, execution, as_of=expected, **kwargs) is None
    made_available_early = execution.model_copy(update={"available_at": expected})
    assert simulator.fill(order, made_available_early, as_of=expected, **kwargs) is None
    assert (
        simulator.fill(order, made_available_early, as_of=execution.available_at, **kwargs) is None
    )
    assert simulator.fill(order, minute(31), as_of=expected, **kwargs) is None
    assert (
        simulator.fill(order, minute(32, volume=0), as_of=execution.available_at, **kwargs) is None
    )
    assert (
        simulator.fill(order, minute(33), as_of=execution.available_at + MINUTE, **kwargs) is None
    )
    for corrupt in (
        {"event_time": expected - MINUTE},
        {"exchange_timestamp": expected - MINUTE},
        {"availability_basis": "observed_receipt", "received_time": expected},
    ):
        result = simulator.evaluate(
            order, execution.model_copy(update=corrupt), as_of=execution.available_at, **kwargs
        )
        assert result.status == "invalid_execution_bar" and result.fill is None
    reported_after_cutoff = execution.model_copy(
        update={
            "availability_basis": "observed_receipt",
            "received_time": execution.available_at + timedelta(microseconds=1),
        }
    )
    result = simulator.evaluate(
        order, reported_after_cutoff, as_of=execution.available_at, **kwargs
    )
    assert result.status == "execution_bar_unavailable" and result.observation is None
    fill = simulator.fill(order, execution, as_of=execution.available_at, **kwargs)
    assert fill is not None
    assert fill.price == Decimal("101.0606")
    assert fill.available_at == execution.available_at
    assert (
        exit_reason(fill, Decimal(99), execution, as_of=fill.available_at, session_close=CLOSE)
        is None
    )
    delayed_fill = fill.model_copy(
        update={"available_at": fill.available_at + timedelta(microseconds=1)}
    )
    spanning_bar = minute(33, low="98")
    assert (
        exit_reason(
            delayed_fill,
            Decimal(99),
            spanning_bar,
            as_of=spanning_bar.available_at,
            session_close=CLOSE,
        )
        is None
    )
    after_fill = minute(34, low="98")
    assert (
        exit_reason(
            delayed_fill,
            Decimal(99),
            after_fill,
            as_of=after_fill.available_at,
            session_close=CLOSE,
        )
        == "stop"
    )
    horizon = fill.available_at + 20 * MINUTE
    stop = minute(52)
    assert exit_reason(fill, Decimal(99), stop, as_of=horizon, session_close=CLOSE) == "stop"
    incomplete = minute(53).model_copy(update={"available_at": horizon})
    assert (
        exit_reason(fill, Decimal(99), incomplete, as_of=horizon, session_close=CLOSE) == "horizon"
    )
    assert exit_reason(fill, Decimal(99), None, as_of=horizon, session_close=CLOSE) == "horizon"
    flatten = CLOSE - 7 * MINUTE
    late_fill = fill.model_copy(update={"available_at": flatten - MINUTE})
    assert (
        exit_reason(late_fill, Decimal(99), None, as_of=flatten, session_close=CLOSE) == "flatten"
    )

    sell = order.model_copy(
        update={
            "client_order_id": "synthetic-sell",
            "side": "sell",
            "event_time": horizon,
            "available_at": horizon,
            "submission_deadline": horizon + 3 * MINUTE,
            "price_constraint": None,
        }
    )
    sell_minute = minute(54)
    sale = simulator.fill(
        sell,
        sell_minute,
        as_of=sell_minute.available_at,
        fees=Decimal(0),
        execution_start=execution_minute(horizon, additional_delay=timedelta(0)),
    )
    assert sale is not None and sale.price == Decimal("98.9406")


def test_synthetic_runner_settles_complete_exit_and_halts_on_missing_exit():
    from buddycore.accounting import CashAccount
    from buddycore.risk import EntryLimits
    from tradingbuddy.strategies.synthetic_runner import run_synthetic_session

    bars = [minute(i, low="99.80", high="100") for i in range(390)]
    bars[30] = minute(30, low="99.75", high="101", close="101")
    bars[32] = bars[32].model_copy(update={"vendor_response_hash": "fixture-open-fill-page"})
    bars[40] = minute(40, low="99")
    bars[60] = minute(60, high="101", close="101")
    kwargs = {
        "hypothesis": "H1",
        "account": CashAccount(session_date=OPEN.date(), settled_cash="1000"),
        "symbol": "TEST",
        "limits": EntryLimits(
            session_open_equity="1000", notional_fraction="0.30", planned_loss_fraction="0.002"
        ),
        "entry_cap": Decimal("100.50"),
        "fee_per_fill": Decimal(0),
        "simulator": SubsequentMinuteSimulator(spread_bps=Decimal(2), slippage_bps=Decimal(5)),
    }
    normal = run_synthetic_session(bars, **kwargs)
    assert [p.intent.side for p in normal.postings] == ["buy", "sell", "buy", "sell"]
    attempt = normal.execution_attempts[0]
    assert attempt.status == "filled"
    assert attempt.fill_id == normal.postings[0].fill.fill_id
    assert attempt.intent == normal.postings[0].intent
    assert attempt.execution_start == bars[32].bar.start
    assert attempt.checked_at == bars[32].available_at
    assert attempt.observation.vendor_response_hash == "fixture-open-fill-page"
    assert normal.account.position is None and len(normal.account.pending) == 2
    assert not normal.halted
    assert normal == run_synthetic_session(reversed(bars), **kwargs)
    arrived = OPEN + 31 * MINUTE + timedelta(microseconds=1)
    delayed_open = bars[0].model_copy(
        update={
            "available_at": arrived,
            "received_time": arrived,
            "retrieval_time": arrived,
            "availability_basis": "observed_receipt",
        }
    )
    delayed_session = run_synthetic_session([delayed_open, *bars[1:]], **kwargs)
    (later_entry,) = delayed_session.entry_evidence
    assert later_entry.observations == (delayed_open, *bars[1:30], bars[59], bars[60])
    assert delayed_session.postings[0].intent.available_at == OPEN + 61 * MINUTE

    missing_exit = run_synthetic_session([bar for i, bar in enumerate(bars) if i != 42], **kwargs)
    assert [p.intent.side for p in missing_exit.postings] == ["buy"]
    assert missing_exit.halted and missing_exit.account.position is not None
    assert [event.reason for event in missing_exit.events] == [
        "stop",
        "exit_unfilled",
        "unresolved_position",
    ]
    assert missing_exit.execution_attempts[-1].status == "execution_bar_unavailable"
    assert missing_exit.execution_attempts[-1].intent.side == "sell"
    missing_entry = run_synthetic_session([bar for i, bar in enumerate(bars) if i != 32], **kwargs)
    assert missing_entry.events[0].reason == "entry_expired"
    assert not missing_entry.halted
    assert len(missing_entry.postings) == 2
    absent = missing_entry.execution_attempts[0]
    late_bar = bars[32].model_copy(
        update={"available_at": bars[32].available_at + timedelta(microseconds=1)}
    )
    late = run_synthetic_session([*bars[:32], late_bar, *bars[33:]], **kwargs)
    assert late.execution_attempts[0] == absent
    assert absent.status == "execution_bar_unavailable" and absent.observation is None
    assert absent.fill_id is None

    for variant, status in (
        (minute(32, volume=0), "zero_volume"),
        (minute(32, high="101"), "price_constraint"),
    ):
        declined = run_synthetic_session([*bars[:32], variant, *bars[33:]], **kwargs)
        attempt = declined.execution_attempts[0]
        assert attempt.status == status
        assert attempt.observation == variant and attempt.fill_id is None
    future = bars[30].model_copy(update={"available_at": bars[30].event_time})
    with pytest.raises(ValueError, match="available before completion"):
        run_synthetic_session([*bars[:30], future, *bars[31:]], **kwargs)


def test_delayed_stop_bar_triggers_at_first_visible_cutoff_after_entry():
    from buddycore.accounting import CashAccount
    from buddycore.risk import EntryLimits
    from tradingbuddy.strategies.synthetic_runner import run_synthetic_session

    bars = [minute(i, low="99.80", high="100") for i in range(390)]
    bars[30] = minute(30, low="99.75", high="101", close="101")
    # A pre-entry low arrives after the fill. Two eligible lows arrive together later.
    for index, delay in ((31, 35), (34, 36), (35, 36)):
        received = OPEN + delay * MINUTE + timedelta(microseconds=1)
        bars[index] = minute(index, low="98").model_copy(
            update={
                "available_at": received,
                "received_time": received,
                "retrieval_time": received,
                "availability_basis": "observed_receipt",
                "vendor_response_hash": f"delayed-bar-{index}",
            }
        )
    args = {
        "hypothesis": "H1",
        "account": CashAccount(session_date=OPEN.date(), settled_cash="1000"),
        "symbol": "TEST",
        "limits": EntryLimits(
            session_open_equity="1000", notional_fraction="0.30", planned_loss_fraction="0.002"
        ),
        "entry_cap": Decimal("100.50"),
        "fee_per_fill": Decimal(0),
        "simulator": SubsequentMinuteSimulator(spread_bps=Decimal(2), slippage_bps=Decimal(5)),
    }
    result = run_synthetic_session(bars, **args)
    buy, sell = result.postings
    assert buy.fill.available_at == OPEN + 33 * MINUTE
    assert [(event.at, event.reason) for event in result.events] == [(OPEN + 37 * MINUTE, "stop")]
    assert sell.intent.available_at == OPEN + 37 * MINUTE
    assert sell.fill.available_at == OPEN + 39 * MINUTE
    assert result.account.position is None
    assert run_synthetic_session(reversed(bars), **args) == result
    (event,) = result.events
    evidence = event.exit_evidence
    assert evidence is not None
    assert evidence.entry_fill_id == buy.fill.fill_id
    assert evidence.exit_order_id == sell.intent.client_order_id
    assert evidence.stop_price == bars[30].bar.low
    assert evidence.stop_observation == bars[34]
    assert evidence.stop_observation.received_time < event.at

    current_breach = minute(36, low="97")
    simultaneous = run_synthetic_session([*bars[:36], current_breach, *bars[37:]], **args)
    assert simultaneous.events[0].exit_evidence.stop_observation == current_breach

    missing = run_synthetic_session([*bars[:38], *bars[39:]], **args)
    assert [event.reason for event in missing.events] == [
        "stop",
        "exit_unfilled",
        "unresolved_position",
    ]
    assert missing.halted and missing.account.position is not None
    assert missing.events[0].exit_evidence == evidence
    assert missing.execution_attempts[-1].intent.client_order_id == evidence.exit_order_id


def test_approved_mandate_applies_fee_cap_and_protective_exit():
    from tradingbuddy.strategies.mandate import entry_price_cap, sell_fee
    from tradingbuddy.strategies.synthetic_runner import run_synthetic_mandate

    assert entry_price_cap(Decimal("100.009")) == Decimal("100.10")
    assert sell_fee(Decimal(100), 1) == Decimal("0.02")
    assert sell_fee(Decimal(1), 100_000) == Decimal("11.85")

    def fixture():
        bars = [minute(i, low="99.90", high="100") for i in range(390)]
        bars[30] = minute(30, low="99.80", high="101", close="101")
        bars[40] = minute(40, low="95", close="95")
        return [bar.model_copy(update={"symbol": "XLF"}) for bar in bars]

    simulator = SubsequentMinuteSimulator(spread_bps=Decimal(2), slippage_bps=Decimal(5))
    (result,) = run_synthetic_mandate(
        [(OPEN.date(), fixture())], hypothesis="H1", simulator=simulator
    )
    buy, sell = result.postings
    assert buy.intent.price_constraint == Decimal("101.10")
    assert buy.fill.fees == 0 and sell.fill.fees == Decimal("0.02")
    assert result.account.position is None
    assert [event.reason for event in result.events] == ["daily_halt", "protective_exit"]
    assert result.events[0].exit_evidence is None
    protective = result.events[1].exit_evidence
    assert protective is not None
    assert protective.entry_fill_id == buy.fill.fill_id
    assert protective.exit_order_id == sell.intent.client_order_id
    assert protective.stop_price is None and protective.stop_observation is None

    for arm in ("cash", "random", "buy_and_hold"):

        def replay(arm=arm):
            return run_synthetic_mandate(
                [(OPEN.date(), fixture())], hypothesis="H1", simulator=simulator, arm=arm
            )

        (control,) = replay()
        assert (control,) == replay()
        if arm == "cash":
            assert not control.postings and control.account.settled_cash == Decimal(1000)
        else:
            assert control.postings[0].intent.side == "buy"


def test_seeded_control_grid_and_risk_carry():
    from tradingbuddy.strategies.mandate import SessionRisk, random_slot

    for hypothesis in ("H1", "H2"):
        for bucket in range(11):
            slot = random_slot(OPEN.date(), hypothesis, bucket)
            assert slot == random_slot(OPEN.date(), hypothesis, bucket)
            assert bucket * 30 <= slot < (bucket + 1) * 30
            if hypothesis == "H2":
                assert slot % 5 == 0

    risk = SessionRisk.start(OPEN.date(), Decimal(1000), None, True)
    risk.attempts = 3
    risk.last_attempt = OPEN
    assert not risk.entry_allowed(OPEN + 4 * MINUTE)
    assert risk.entry_allowed(OPEN + 5 * MINUTE)
    risk.attempts = 4
    assert not risk.entry_allowed(OPEN + 5 * MINUTE)
    risk.mark(Decimal(1010))
    assert risk.profit_reached
    risk.mark(Decimal(995))
    assert risk.halt == "daily_halt"
    risk.mark(Decimal(985))
    assert risk.halt == "weekly_halt"
    risk.mark(Decimal(975))
    assert risk.halt == "drawdown_halt"
    next_week = SessionRisk.start(OPEN.date() + timedelta(days=4), Decimal(990), risk.carry, False)
    assert next_week.carry.week_equity == Decimal(990)
    assert next_week.carry.peak_equity == Decimal(1010)


def test_slower_trend_uses_only_complete_first_hour_and_exits_after_sixty_minutes():
    from tradingbuddy.strategies.synthetic_runner import run_synthetic_mandate

    bars = [minute(i, low="99.90", high="100.03") for i in range(390)]
    for i in range(30, 60):
        bars[i] = minute(i, low="99.90", high="100.03", close="100.02")
    decision = OPEN + 60 * MINUTE
    params = {"session_open": OPEN, "session_close": CLOSE}
    assert entry_stop("H3", bars, as_of=decision - MINUTE, **params) is None
    assert entry_stop("H3", bars[1:], as_of=decision, **params) is None
    assert entry_stop("H3", bars, as_of=decision, **params) == Decimal("99.769950")
    assert entry_stop("H3", bars, as_of=decision + MINUTE, **params) is None

    simulator = SubsequentMinuteSimulator(spread_bps=Decimal(2), slippage_bps=Decimal(5))
    (result,) = run_synthetic_mandate(
        [(OPEN.date(), [bar.model_copy(update={"symbol": "XLF"}) for bar in bars])],
        hypothesis="H3",
        simulator=simulator,
    )
    buy, sell = result.postings
    assert buy.intent.available_at == decision
    assert sell.intent.available_at == buy.fill.available_at + 60 * MINUTE
    assert [event.reason for event in result.events] == ["horizon"]
    horizon = result.events[0].exit_evidence
    assert horizon is not None and horizon.exit_order_id == sell.intent.client_order_id
    assert horizon.stop_price is None and horizon.stop_observation is None
