"""Assign reviewed whole-share replacement ranges within one classified lot batch."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from itertools import pairwise
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from buddycore.accounting import WholeShares
from buddycore.contracts import Record, utc
from buddycore.wash_sale_review import (
    ClassifiedDisposition,
    Identifier,
    LotPurchase,
    PurchaseHistoryCoverage,
    review_wash_sale_window,
)


class ReplacementRange(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    first_share: Annotated[int, Field(strict=True, ge=0)]
    shares: WholeShares

    @property
    def stop(self) -> int:
        return self.first_share + self.shares


class ReviewedAcquisition(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    acquisition_id: Identifier
    eligible_ranges: tuple[ReplacementRange, ...]


class ReplacementEligibility(Record):
    account_id: Identifier
    instrument_id: Identifier
    disposition_id: Identifier
    acquisitions: tuple[ReviewedAcquisition, ...]


@dataclass(frozen=True)
class ReplacementMatch:
    disposition_id: str
    acquisition_id: str
    first_share: int
    shares: int


@dataclass(frozen=True)
class BatchMatchResult:
    status: str
    matches: tuple[ReplacementMatch, ...] = ()
    unmatched_shares: tuple[tuple[str, int], ...] = ()


def visible_by_id(records, key, cutoff):
    visible = {}
    for record in records:
        if record.available_at <= cutoff:
            identity = getattr(record, key)
            previous = visible.setdefault(identity, record)
            if previous != record:
                raise ValueError("Conflicting lot matching evidence")
    return visible


def in_disposition_order(losses, purchases):
    """Use original acquisition order only when disposition timestamps tie."""
    by_time = defaultdict(list)
    for loss in losses:
        by_time[loss.event_time].append(loss)
    ordered = []
    for stamp in sorted(by_time):
        group = by_time[stamp]
        if len(group) > 1:
            originals = [purchases.get(loss.acquisition_id) for loss in group]
            if any(lot is None for lot in originals) or len(
                {lot.event_time for lot in originals}
            ) != len(group):
                return None
            group.sort(key=lambda loss: purchases[loss.acquisition_id].event_time)
        ordered.extend(group)
    return ordered


def ranges_for_loss(loss, eligibility, flagged, purchases):
    by_id = {row.acquisition_id: row for row in eligibility.acquisitions}
    if len(by_id) != len(eligibility.acquisitions) or by_id.keys() != flagged.keys():
        raise ValueError("Eligibility review must account for each flagged purchase exactly once")
    timed = []
    for acquisition_id, review in by_id.items():
        lot = purchases[acquisition_id]
        ranges = sorted(review.eligible_ranges, key=lambda span: span.first_share)
        if (
            eligibility.event_time < max(loss.event_time, lot.event_time)
            or any(span.stop > lot.shares for span in ranges)
            or any(left.stop > right.first_share for left, right in pairwise(ranges))
            or sum(span.shares for span in ranges) > flagged[acquisition_id]
        ):
            raise ValueError("Eligible ranges conflict with purchase or disposition evidence")
        if ranges:
            timed.append((lot.event_time, acquisition_id, ranges))
    if any(total > 1 for total in Counter(stamp for stamp, _, _ in timed).values()):
        return None
    return sorted(timed)


def unassigned_ranges(span, assigned):
    first = span.first_share
    for start, stop in sorted(assigned):
        if start >= span.stop:
            break
        if start > first:
            yield first, start
        first = max(first, stop)
        if first >= span.stop:
            break
    if first < span.stop:
        yield first, span.stop


def match_reviewed_replacements(
    dispositions: Iterable[ClassifiedDisposition],
    purchases: Iterable[LotPurchase],
    eligibility: Iterable[ReplacementEligibility],
    *,
    coverage: PurchaseHistoryCoverage | None,
    as_of: datetime,
) -> BatchMatchResult:
    """Allocate confirmed share ranges once, in disposition and acquisition order."""
    cutoff = utc(as_of)
    visible = list(visible_by_id(dispositions, "disposition_id", cutoff).values())
    scopes = {(item.account_id, item.instrument_id) for item in visible}
    if len(scopes) > 1:
        raise ValueError("A reviewed batch requires one account and instrument")
    if any(item.loss_classification == "unknown" for item in visible):
        return BatchMatchResult("loss_classification_unresolved")
    losses = [item for item in visible if item.loss_classification == "loss"]
    if not losses:
        return BatchMatchResult("no_visible_classified_losses")
    lots = visible_by_id(
        (item for item in purchases if (item.account_id, item.instrument_id) in scopes),
        "acquisition_id",
        cutoff,
    )
    disposed = Counter()
    for item in visible:
        disposed[item.acquisition_id] += item.shares
    if any(
        identity in lots and shares > lots[identity].shares for identity, shares in disposed.items()
    ):
        raise ValueError("Dispositions exceed the shares in an original purchase lot")
    reviews = visible_by_id(
        (item for item in eligibility if (item.account_id, item.instrument_id) in scopes),
        "disposition_id",
        cutoff,
    )
    ordered = in_disposition_order(losses, lots)
    if ordered is None:
        return BatchMatchResult("disposition_order_unresolved")

    work = []
    for loss in ordered:
        screen = review_wash_sale_window(loss, lots.values(), as_of=cutoff, coverage=coverage)
        if screen.history_evidence != "covered":
            return BatchMatchResult(screen.history_evidence)
        review = reviews.get(loss.disposition_id)
        flagged = {flag.acquisition_id: flag.shares_to_review for flag in screen.purchases}
        if not flagged and review is None:
            work.append((loss, []))
            continue
        if review is None:
            return BatchMatchResult("replacement_eligibility_unavailable")
        eligible = ranges_for_loss(loss, review, flagged, lots)
        if eligible is None:
            return BatchMatchResult("acquisition_order_unresolved")
        work.append((loss, eligible))

    assigned = defaultdict(list)
    matches, unmatched = [], []
    for loss, eligible in work:
        remaining = loss.shares
        for _, acquisition_id, ranges in eligible:
            previously_assigned = assigned[acquisition_id]
            for span in ranges:
                for start, stop in unassigned_ranges(span, previously_assigned):
                    shares = min(remaining, stop - start)
                    if shares:
                        matches.append(
                            ReplacementMatch(loss.disposition_id, acquisition_id, start, shares)
                        )
                        previously_assigned.append((start, start + shares))
                        remaining -= shares
        unmatched.append((loss.disposition_id, remaining))
    return BatchMatchResult("reviewed_batch_projected", tuple(matches), tuple(unmatched))
