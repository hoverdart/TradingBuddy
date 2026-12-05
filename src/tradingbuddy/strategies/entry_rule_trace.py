"""Optional explanation emitted by the same entry rule that chooses the stop."""

from dataclasses import dataclass, field
from decimal import Decimal


@dataclass
class EntryRuleTrace:
    reason: str = "not_evaluated"
    values: dict[str, Decimal | int] = field(default_factory=dict)


def rule_result(
    trace: EntryRuleTrace | None,
    reason: str,
    stop: Decimal | None = None,
    **values: Decimal | int,
) -> Decimal | None:
    if trace is not None:
        trace.reason = reason
        trace.values = values
    return stop
