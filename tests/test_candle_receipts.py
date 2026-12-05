import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pandas as pd
import pytest

from buddycore.contracts import Bar, MarketObservation
from tradingbuddy.features import FIVE_MINUTES, MINUTE
from tradingbuddy.research.alpaca_status_projection import StatusReceipt
from tradingbuddy.research.alpaca_trade_window import DELAYED_SIP_LAG
from tradingbuddy.research.candle_receipts import assemble_five_minute_receipt
from tradingbuddy.research.resumed_wick_warmup import wick_warmup_after_resume

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_iex_opening_candles as opening_candles  # noqa: E402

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


def status(code, event, received):
    return StatusReceipt(
        "sip", pd.Timestamp(received), {"T": "s", "S": "XLF", "z": "B", "sc": code, "t": event}
    )


def test_wick_warmup_starts_after_confirmed_resume_and_needs_each_complete_candle():
    prior_boundary = START + 2 * FIVE_MINUTES
    next_boundary = prior_boundary + FIVE_MINUTES
    end = next_boundary + 7 * FIVE_MINUTES
    halt = status("2", START + FIVE_MINUTES, pd.Timestamp(prior_boundary) + pd.Timedelta(1, "ns"))
    resume = status("3", prior_boundary - MINUTE, prior_boundary)
    rows = [
        minute(
            i,
            received=end + TICK if i == 24 else START + (i + 1) * MINUTE,
            feed="sip",
        )
        for i in range(50)
    ]

    def warmup(cutoff, statuses):
        return wick_warmup_after_resume(
            rows,
            statuses,
            feed="sip",
            symbol="XLF",
            session_open=OPEN,
            session_close=OPEN + 390 * MINUTE,
            subscribed_at=pd.Timestamp(OPEN),
            as_of=cutoff,
        )

    assert warmup(prior_boundary, [halt, resume]) is None
    first = warmup(end, [halt, resume])
    assert first.start == next_boundary and first.end == end
    assert first.resumption.available_at == halt.available_at
    assert first.candles[1].missing_minute_starts == (START + 24 * MINUTE,)
    assert first.available_at is None

    later_resume = status("3", next_boundary + MINUTE, next_boundary + MINUTE)
    ready = warmup(end + TICK, [halt, resume, later_resume])
    assert ready.start == next_boundary
    assert ready.available_at == end + TICK
    assert [receipt.observation.bar.start for receipt in ready.candles] == [
        next_boundary + offset * FIVE_MINUTES for offset in range(7)
    ]
    assert warmup(end, [halt, resume, later_resume]) == first

    second_halt = status("2", end + MINUTE, end + MINUTE)
    assert warmup(end + MINUTE, [halt, resume, second_halt]) is None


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


def test_opening_candle_clock_keeps_first_receipt_and_later_revision_separate():
    end = START + FIVE_MINUTES
    rows = [
        minute(index, received=START + (index + 1) * MINUTE + TICK, feed="iex")
        for index in range(5)
    ]
    before_close = minute(1, received=end - TICK, volume=12, feed="iex")
    later = minute(1, received=end + 2 * TICK, volume=15, feed="iex")
    revised = [before_close, later]
    at_close = opening_candles.candle_at(rows, revised, OPEN, START, end)
    assert at_close["initial"]["status"] == at_close["with_updates"]["status"] == "unavailable"
    assert at_close["initial"]["missing_minute_starts_utc"] == [(end - MINUTE).isoformat()]

    first = opening_candles.candle_at(rows, revised, OPEN, START, end + TICK)
    assert first["initial"]["delay_from_close_ms"] == 0.001
    assert first["with_updates"]["changed_fields"] == ["volume"]
    assert first["with_updates"]["available_at_utc"] == (end + TICK).isoformat()
    after = opening_candles.candle_at(rows, revised, OPEN, START, end + 2 * TICK)
    assert after["initial"] == first["initial"]
    assert after["with_updates"]["available_at_utc"] == (end + 2 * TICK).isoformat()
    assert after["with_updates"]["component_sha256"] != first["with_updates"]["component_sha256"]

    conflict = minute(1, received=end + 2 * TICK, volume=16, feed="iex")
    blocked = opening_candles.candle_at(rows, [*revised, conflict], OPEN, START, end + 2 * TICK)
    assert blocked["initial"] == first["initial"]
    assert blocked["with_updates"] == {
        "status": "unresolved_minute_updates",
        "minute_starts_utc": [(START + MINUTE).isoformat()],
    }


def test_candle_requires_all_frame_commits_on_the_disk_clock():
    end = START + FIVE_MINUTES
    received = [minute(i, received=START + (i + 1) * MINUTE, feed="iex") for i in range(5)]
    entries = [
        {
            "frame_sha256": item.vendor_response_hash,
            "received_at_utc": item.received_time.isoformat(),
            "committed_at_utc": (item.received_time + TICK).isoformat(),
        }
        for item in received
    ]
    committed, updates = opening_candles.committed_observations(received, None, entries)
    assert (
        opening_candles.candle_at(received, None, OPEN, START, end)["initial"]["status"] == "ready"
    )
    at_close = opening_candles.candle_at(committed, updates, OPEN, START, end)
    assert at_close["initial"]["missing_minute_starts_utc"] == [(end - MINUTE).isoformat()]
    after_sync = opening_candles.candle_at(committed, updates, OPEN, START, end + TICK)
    assert after_sync["initial"]["delay_from_close_ms"] == 0.001
