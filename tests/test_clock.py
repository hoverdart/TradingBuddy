from datetime import datetime

import pytest

from buddycore.clock import ReplayClock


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
