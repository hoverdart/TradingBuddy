"""Project received Alpaca minute-bar updates at a single cutoff."""

from collections.abc import Iterable
from datetime import datetime

from buddycore.bars import has_completed_bar_receipt
from buddycore.contracts import MarketObservation


def project_bar_revisions(
    observations: Iterable[MarketObservation],
    revisions: Iterable[MarketObservation],
    cutoff: datetime,
):
    """Apply receipt-ordered updates only after the original bar is visible."""
    originals = {
        (item.symbol, item.event_time): item
        for item in observations
        if item.available_at <= cutoff and has_completed_bar_receipt(item)
    }
    latest, unresolved = {}, set()
    for item in revisions:
        if item.available_at > cutoff:
            continue
        key = (item.symbol, item.event_time)
        prior = latest.get(key, originals.get(key))
        if (
            prior is None
            or not has_completed_bar_receipt(item)
            or item.available_at <= prior.available_at
        ):
            unresolved.add(key)
        else:
            latest[key] = item
    return (
        originals,
        {key: item for key, item in latest.items() if key not in unresolved},
        unresolved,
    )
