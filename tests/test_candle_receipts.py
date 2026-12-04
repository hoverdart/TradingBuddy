from datetime import UTC, datetime, timedelta

import pytest

from buddycore.contracts import Bar, MarketObservation
from tradingbuddy.features import FIVE_MINUTES, MINUTE
from tradingbuddy.research.alpaca_trade_window import DELAYED_SIP_LAG
from tradingbuddy.research.candle_receipts import assemble_five_minute_receipt

OPEN = datetime(2026, 12, 4, 14, 30, tzinfo=UTC)
START = OPEN + FIVE_MINUTES
CUTOFF = START + FIVE_MINUTES + DELAYED_SIP_LAG
TICK = timedelta(microseconds=1)


def minute(index, *, received=None, volume=10, feed="delayed_sip", instrument="XLF"):
    start = START + index * MINUTE
    end = start + MINUTE
    stamp = end + DELAYED_SIP_LAG if received is None else received
    price = 100 + index
    return MarketObservation(
        event_time=start,
        available_at=stamp,
        session_date=OPEN.date(),
        instrument_id=instrument,
        symbol="XLF",
        feed=feed,
        exchange_timestamp=start,
        received_time=stamp,
        retrieval_time=stamp,
        availability_basis="observed_receipt",
        vendor_response_hash=f"minute-{index}",
        adjustment="raw",
        bar=Bar(
            start=start,
            end=end,
            open=price,
            high=price + 1,
            low=price - 1,
            close=price,
            volume=volume,
        ),
    )


def assemble(observations, cutoff):
    return assemble_five_minute_receipt(observations, session_open=OPEN, start=START, as_of=cutoff)


def test_complete_candle_uses_latest_receipt_and_keeps_the_market_interval():
    rows = [minute(i) for i in range(5)]
    rows[1] = minute(1, received=CUTOFF + TICK)
    before = assemble(rows, CUTOFF)
    assert before.observation is None
    assert before.missing_minute_starts == (START + MINUTE,)

    ready = assemble(reversed(rows), CUTOFF + TICK).observation
    assert ready.bar == Bar(
        start=START, end=START + FIVE_MINUTES, open=100, high=105, low=99, close=104, volume=50
    )
    assert ready.event_time == START
    assert ready.session_date == OPEN.date()
    assert ready.available_at == ready.received_time == CUTOFF + TICK
    assert assemble(rows, CUTOFF + 2 * TICK).observation == ready


def test_visible_duplicates_or_zero_volume_block_candle_assembly():
    rows = [minute(i, volume=0 if i == 2 else 10) for i in range(5)]
    rows.append(minute(1, received=CUTOFF + TICK))
    before = assemble(rows, CUTOFF)
    assert before.observation is None
    assert before.missing_minute_starts == (START + 2 * MINUTE,)
    assert before.duplicate_minute_starts == ()
    after = assemble(rows, CUTOFF + TICK)
    assert after.missing_minute_starts == before.missing_minute_starts
    assert after.duplicate_minute_starts == (START + MINUTE,)


@pytest.mark.parametrize("different", [{"feed": "iex"}, {"instrument": "OTHER-XLF"}])
def test_future_mixed_series_receipt_is_invisible_until_it_arrives(different):
    rows = [minute(i) for i in range(5)]
    rows[0] = minute(0, received=CUTOFF + TICK, **different)
    assert assemble(rows, CUTOFF).observation is None
    with pytest.raises(ValueError, match="one aligned raw series"):
        assemble(rows, CUTOFF + TICK)
