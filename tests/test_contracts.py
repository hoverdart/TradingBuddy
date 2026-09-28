import pytest
from pydantic import ValidationError

from buddycore.contracts import (
    BrokerOrderEvent,
    Decision,
    Experiment,
    Fill,
    OrderIntent,
    PortfolioSnapshot,
    RiskResult,
)


@pytest.mark.parametrize(
    "model,fields",
    [
        (
            Decision,
            dict(
                decision_id="d",
                as_of="2026-01-02T15:00:00Z",
                run_id="r",
                strategy_version="v",
                code_version="c",
                config_version="c",
                visible_data_cutoff="2026-01-02T15:00:00Z",
                visible_data_hash="h",
                features={},
                hypothesis_id="H1",
                proposed_side="none",
                proposed_notional=None,
                proposed_limit=None,
                proposed_expiry=None,
                no_trade_reason="disabled",
            ),
        ),
        (
            RiskResult,
            dict(
                risk_id="r",
                decision_id="d",
                policy_version="v",
                checks={},
                values={},
                outcome="denied",
                broker_cash_exposure_snapshot={},
                reason="disabled",
            ),
        ),
        (
            OrderIntent,
            dict(
                client_order_id="i",
                decision_id="d",
                risk_id="r",
                mode="replay",
                symbol="TEST",
                side="buy",
                notional=None,
                quantity="1",
                order_type="limit",
                price_constraint="1",
                status="proposed",
                submission_deadline="2026-01-02T16:00:00Z",
            ),
        ),
        (
            BrokerOrderEvent,
            dict(
                broker_order_id="b",
                client_order_id="i",
                broker_timestamp="2026-01-02T15:00:00Z",
                received_time="2026-01-02T15:00:00Z",
                status="rejected",
                raw_event={},
                sequence=1,
            ),
        ),
        (
            Fill,
            dict(
                fill_id="f",
                broker_order_id="b",
                symbol="TEST",
                quantity="1",
                price="1",
                fees="0",
                quote_at_decision=None,
                quote_at_submission=None,
                quote_at_fill=None,
                slippage=None,
                remaining_quantity="0",
            ),
        ),
        (
            PortfolioSnapshot,
            dict(
                snapshot_id="s",
                settled_cash="1000",
                unsettled_cash="0",
                reserved_cash="0",
                positions={},
                realized_pnl=None,
                unrealized_pnl=None,
                mark_source=None,
                mark_age_seconds=None,
                peak_equity=None,
                kill_state="disabled",
            ),
        ),
        (
            Experiment,
            dict(
                experiment_id="e",
                hypothesis="H1",
                symbol_universe=[],
                start=None,
                end=None,
                training=None,
                validation=None,
                holdout=None,
                code_commit="c",
                dataset_hashes={},
                feed_hashes={},
                parameter_attempts=[],
                cost_model={},
                latency_model={},
                metrics={},
            ),
        ),
    ],
)
def test_contract_round_trip(model, fields):
    value = model(event_time="2026-01-02T15:00:00Z", available_at="2026-01-02T15:00:00Z", **fields)
    assert model.model_validate_json(value.model_dump_json()) == value
    with pytest.raises(ValidationError):
        model(event_time="2026-01-02T15:00:00", available_at="2026-01-02T15:00:00Z", **fields)


def test_observation_roundtrip_and_availability(observation):
    value = observation()
    assert type(value).model_validate_json(value.model_dump_json()) == value
    payload = value.model_dump()
    payload["available_at"] = value.event_time
    with pytest.raises(ValidationError):
        type(value).model_validate(payload)
