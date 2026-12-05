"""Validate reception clocks for completed bar evidence."""

from buddycore.contracts import MarketObservation


def has_completed_bar_receipt(observation: MarketObservation) -> bool:
    """Check that a bar was received after completion and by its availability time."""
    bar = observation.bar
    received = observation.received_time
    return (
        bar is not None
        and observation.availability_basis == "observed_receipt"
        and received is not None
        and bar.end <= received <= observation.available_at
    )
