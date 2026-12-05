"""Source clock validation for raw quote evidence."""

from buddycore.contracts import MarketObservation, Quote


def observed_raw_quote(observation: MarketObservation) -> Quote | None:
    """Return a raw quote with consistent event, receipt and availability clocks."""
    quote = observation.quote
    received_at = observation.received_time
    if (
        quote is None
        or observation.adjustment != "raw"
        or observation.availability_basis != "observed_receipt"
        or quote.timestamp != observation.event_time
        or quote.timestamp != observation.exchange_timestamp
        or received_at is None
        or not quote.timestamp <= received_at <= observation.available_at
    ):
        return None
    return quote
