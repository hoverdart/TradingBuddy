from datetime import datetime, timedelta

import pytest

from buddycore.clock import ReplayClock
from buddycore.contracts import MarketObservation
from tradingbuddy.features import visible_minutes


def test_early_close_last_bar_and_future_invisible(observation):
    clock = ReplayClock([observation()])
    assert not clock.visible_bars(datetime.fromisoformat("2026-11-27T17:59:59+00:00"))
    assert len(clock.visible_bars(datetime.fromisoformat("2026-11-27T18:00:00+00:00"))) == 1
    with pytest.raises(ValueError, match="outside"):
        ReplayClock([observation("2026-11-27T18:00:00+00:00")])


def test_holiday(observation):
    with pytest.raises(ValueError, match="outside"):
        ReplayClock([observation("2026-11-26T15:00:00+00:00")])


def test_dst_boundary(observation):
    for start in ("2026-03-06T14:30:00+00:00", "2026-03-09T13:30:00+00:00"):
        assert ReplayClock([observation(start)])
    with pytest.raises(ValueError):
        ReplayClock([observation("2026-03-06T13:30:00+00:00")])


def test_delayed_availability(observation):
    clock = ReplayClock([observation(delay=20)])
    assert not clock.visible_bars(datetime.fromisoformat("2026-11-27T18:00:00+00:00"))
    assert len(clock.visible_bars(datetime.fromisoformat("2026-11-27T18:00:20+00:00"))) == 1


def test_shared_receipt_cutoff_keeps_original_event_order(observation):
    earlier = observation("2026-03-09T13:30:00+00:00", delay=60)
    later = observation("2026-03-09T13:31:00+00:00")
    assert earlier.available_at == later.available_at
    clock = ReplayClock([later, earlier])
    assert clock.visible_bars(datetime.fromisoformat("2026-03-09T13:31:59.999999+00:00")) == ()
    assert clock.visible_bars(later.available_at) == (earlier, later)


@pytest.mark.parametrize("field,value", [("feed", "sip"), ("adjustment", "split")])
def test_one_symbol_cannot_mix_series_but_paired_symbols_can_share_the_clock(
    observation, field, value
):
    first = observation("2026-03-09T13:30:00+00:00")
    second = observation("2026-03-09T13:31:00+00:00")
    changes = {field: value}
    different_series = second.model_copy(update=changes)
    with pytest.raises(ValueError, match="Replay clock cannot mix"):
        ReplayClock([first, different_series])

    paired = different_series.model_copy(update={"symbol": "SECOND", "instrument_id": "SECOND"})
    clock = ReplayClock([first, paired])
    assert clock.visible_bars(first.available_at) == (first,)
    assert clock.visible_bars(second.available_at) == (first, paired)


def test_completed_bar_boundary_applies_even_to_an_out_of_order_release(observation):
    earlier = observation("2026-03-09T13:30:00+00:00")
    later = observation("2026-03-09T13:32:00+00:00").model_copy(
        update={"available_at": earlier.event_time}
    )
    # model_copy can inject an early clock without invoking the record validator.
    clock = ReplayClock([earlier, later])
    assert clock.visible_bars(earlier.available_at) == (earlier,)
    assert clock.visible_bars(later.bar.end) == (later, earlier)


def test_future_modification_cannot_change_visible_bars(observation):
    earlier = observation("2026-03-09T13:30:00+00:00")
    future = observation("2026-03-09T13:32:00+00:00")
    modified = future.model_copy(update={"bar": future.bar.model_copy(update={"volume": 999})})
    as_of = datetime.fromisoformat("2026-03-09T13:31:00+00:00")
    assert ReplayClock([earlier, future]).visible_bars(as_of) == ReplayClock(
        [earlier, modified]
    ).visible_bars(as_of)


def test_naive_asof_rejected(observation):
    with pytest.raises(ValueError, match="timezone"):
        ReplayClock([observation()]).visible_bars(datetime(2026, 11, 27, 18))


def session_observation(observation, opened, closed, *, delay=0):
    record = observation(opened)
    return record.model_copy(
        update={
            "bar": record.bar.model_copy(update={"end": datetime.fromisoformat(closed)}),
            "available_at": datetime.fromisoformat(closed) + timedelta(seconds=delay),
            "retrieval_time": datetime.fromisoformat(closed) + timedelta(seconds=delay),
        }
    )


def test_session_bars_share_one_clock_across_dst_and_an_early_close(observation):
    winter = session_observation(observation, "2026-03-06T14:30Z", "2026-03-06T21:00Z")
    spring = session_observation(observation, "2026-03-09T13:30Z", "2026-03-09T20:00Z")
    early_close = session_observation(
        observation, "2026-11-27T14:30Z", "2026-11-27T18:00Z", delay=30
    )
    clock = ReplayClock([early_close, spring, winter], bar_interval="session")
    assert clock.visible_bars(winter.available_at - timedelta(microseconds=1)) == ()
    assert clock.visible_bars(winter.available_at) == (winter,)
    assert clock.visible_bars(spring.available_at) == (winter, spring)
    assert clock.visible_bars(early_close.bar.end) == (winter, spring)
    assert clock.visible_bars(early_close.available_at) == (winter, spring, early_close)


@pytest.mark.parametrize(
    ("opened", "closed"),
    [
        ("2026-11-27T14:31Z", "2026-11-27T18:00Z"),
        ("2026-11-27T14:30Z", "2026-11-27T17:59Z"),
        ("2026-11-27T14:30Z", "2026-11-27T21:00Z"),
    ],
)
def test_session_bars_must_match_both_exchange_boundaries(observation, opened, closed):
    record = session_observation(observation, opened, closed)
    with pytest.raises(ValueError, match="must span the scheduled session"):
        ReplayClock([record], bar_interval="session")


@pytest.mark.parametrize("interval", [timedelta(minutes=1), "session"])
def test_replay_rejects_observed_bar_received_before_completion(observation, interval):
    if interval == "session":
        original = session_observation(
            observation, "2026-11-27T14:30Z", "2026-11-27T18:00Z", delay=20
        )
    else:
        original = observation(delay=20)
    end = original.bar.end
    payload = {**original.model_dump(), "availability_basis": "observed_receipt"}
    early = MarketObservation.model_validate(
        {**payload, "received_time": end - timedelta(microseconds=1)}
    )
    valid = MarketObservation.model_validate({**payload, "received_time": end})

    with pytest.raises(ValueError, match="receipt.*completion"):
        ReplayClock([early], bar_interval=interval)
    clock = ReplayClock([valid], bar_interval=interval)
    assert not clock.visible_bars(valid.available_at - timedelta(microseconds=1))
    assert clock.visible_bars(valid.available_at) == (valid,)
    if interval != "session":
        with pytest.raises(ValueError, match="receipt.*completion"):
            visible_minutes([early], as_of=early.available_at, session_open=early.bar.start)


def test_fixed_interval_calendar_does_not_need_a_session_open_method(observation):
    source = ReplayClock([]).calendar

    class MinuteCalendar:
        is_open_on_minute = source.is_open_on_minute
        minute_to_session = source.minute_to_session
        session_close = source.session_close

    calendar = MinuteCalendar()
    bar = observation()
    assert ReplayClock([bar], calendar=calendar).visible_bars(bar.available_at) == (bar,)
    with pytest.raises(ValueError, match="calendar with scheduled opens and closes"):
        ReplayClock([], calendar=calendar, bar_interval="session")
