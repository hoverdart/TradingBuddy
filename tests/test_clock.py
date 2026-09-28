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
