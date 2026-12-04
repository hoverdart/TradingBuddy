import sys
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from buddycore.contracts import Bar, MarketObservation
from buddycore.execution.sim import SubsequentMinuteSimulator
from tradingbuddy.data.approved_replay import check_historical_bar_clock
from tradingbuddy.data.calendar import schedule
from tradingbuddy.strategies import synthetic_runner

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_approved_replay_clock as audit  # noqa: E402


def test_normalized_fields_preserve_assumed_availability_and_new_york_session():
    start = pd.DatetimeIndex(["2024-11-29T14:30:00Z"])
    end = start + timedelta(minutes=1)
    frame = pd.DataFrame(
        {
            "event_time": start,
            "bar_start": start,
            "bar_end": end,
            "available_at": end,
            "availability_basis": "historical_bar_end_assumption",
            "received_time": None,
            "regular_session": True,
            "session_date": "2024-11-29",
        }
    )
    check_historical_bar_clock(frame)
    with pytest.raises(ValueError, match="historical bar-end availability assumption"):
        check_historical_bar_clock(frame.assign(received_time=end))
    with pytest.raises(ValueError, match="historical bar-end availability assumption"):
        check_historical_bar_clock(frame.assign(available_at=end + timedelta(microseconds=1)))
    with pytest.raises(ValueError, match="session date disagree"):
        check_historical_bar_clock(frame.assign(session_date="2024-11-30"))
    with pytest.raises(ValueError, match="timezone-aware UTC"):
        check_historical_bar_clock(frame.assign(event_time=start.tz_convert("America/New_York")))


def fixture_session(day):
    session = schedule(day, day).iloc[0]
    opening, closing = session.open.to_pydatetime(), session.close.to_pydatetime()
    bars = []
    for offset in range((closing - opening) // audit.MINUTE):
        start = opening + offset * audit.MINUTE
        end = start + audit.MINUTE
        bars.append(
            MarketObservation(
                event_time=start,
                available_at=end,
                session_date=start.date(),
                instrument_id="XLF",
                symbol="XLF",
                feed="synthetic",
                exchange_timestamp=start,
                received_time=None,
                retrieval_time=closing,
                availability_basis="historical_bar_end_assumption",
                vendor_response_hash="fixture",
                adjustment="raw",
                bar=Bar(start=start, end=end, open=10, high=11, low=9, close=10, volume=1),
            )
        )
    return opening, closing, bars


def test_visibility_audit_covers_exact_cutoffs_without_accepting_late_data():
    opening, closing, bars = fixture_session("2024-11-29")
    assert audit.check_session(bars, opening, closing) == (211, 10)
    bars[-1] = bars[-1].model_copy(update={"available_at": closing + timedelta(microseconds=1)})
    with pytest.raises(ValueError, match="Wrong replay clock prefix at 2024-11-29T18:00:00"):
        audit.check_session(bars, opening, closing)


def test_decision_loop_only_passes_observations_available_at_the_cutoff(monkeypatch):
    opening, _, bars = fixture_session("2024-12-02")
    first_decision = opening + 30 * audit.MINUTE
    received = first_decision + audit.BEFORE
    bars[28] = MarketObservation.model_validate(
        {
            **bars[28].model_dump(),
            "available_at": received,
            "received_time": received,
            "availability_basis": "observed_receipt",
        }
    )
    delayed = bars[28].bar
    seen = {}

    def observe_inputs(hypothesis, minutes, *, opening, cutoff):
        seen[cutoff] = dict(minutes)

    monkeypatch.setattr(synthetic_runner, "strategy_stop", observe_inputs)
    (result,) = synthetic_runner.run_synthetic_mandate(
        [(opening.date(), bars)],
        hypothesis="H1",
        simulator=SubsequentMinuteSimulator(spread_bps=Decimal(0), slippage_bps=Decimal(0)),
    )
    assert delayed.start not in seen[first_decision]
    assert seen[first_decision + audit.MINUTE][delayed.start] is delayed
    assert all(bar.end <= cutoff for cutoff, minutes in seen.items() for bar in minutes.values())
    assert not result.postings
