"""Synthetic visibility demonstration; no signals, decisions, or performance metrics."""

from datetime import UTC, datetime, timedelta

from buddycore.clock import ReplayClock
from buddycore.contracts import Bar, MarketObservation


def main() -> None:
    start = datetime(2026, 3, 9, 13, 30, tzinfo=UTC)
    bars = []
    for index in range(4):
        begin = start + timedelta(minutes=index)
        end = begin + timedelta(minutes=1)
        bars.append(
            MarketObservation(
                event_time=begin,
                available_at=end,
                session_date=begin.date(),
                instrument_id="SYNTHETIC",
                symbol="SYNTHETIC",
                feed="synthetic",
                exchange_timestamp=begin,
                received_time=None,
                retrieval_time=end,
                availability_basis="historical_bar_end_assumption",
                vendor_response_hash="fixture",
                adjustment="raw",
                bar=Bar(start=begin, end=end, open=10, high=11, low=9, close=10, volume=1),
            )
        )
    visible = ReplayClock(bars).visible_bars(start + timedelta(minutes=2))
    print(
        f"Synthetic fixture: {len(visible)}/4 bars visible after two minutes. Execution disabled."
    )


if __name__ == "__main__":
    main()
