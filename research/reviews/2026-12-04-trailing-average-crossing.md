# Trailing-average crossing clocks

C5 asks whether a simple price reference could serve as a comparison
for the opening-range high in H1. A trailing arithmetic mean gives equal
weight to successive earlier observations. The crossing definitions
below are TradingBuddy's own research design.
[NIST moving-average explanation](https://www.itl.nist.gov/div898/handbook/pmc/section4/pmc421.htm) · [C5 research question](../working-notebook.md#c5-a-simpler-continuation-reference)

## Synthetic comparison

Both arms inspect the same two adjacent, completed closes. The first
close must be at or below the mean of the preceding `N` closes. The
second close must be strictly above its reference. The fixed arm keeps
the first mean for both closes. The rolling arm advances the window
by one bar for the second close. Each mean excludes the close being
tested against it.

| Two prior closes | First tested close | Second tested close | Fixed reference | Updated reference | Fixed crossing | Rolling crossing |
| --- | ---: | ---: | ---: | ---: | --- | --- |
| 20, 10 | 14 | 13 | 15 | 12 | No | Yes |
| 10, 20 | 14 | 16 | 15 | 17 | Yes | No |

In the first synthetic pair the second close falls, while the rolling
reference falls further. A future protocol would need to say whether
that behavior satisfies its continuation premise. The second pair shows
how a rising reference can keep a higher close below the rolling mean.
Two bars are used for the fixture's lookback.
[Crossing rehearsal](../../src/tradingbuddy/research/trailing_average_crossing.py) · [Synthetic checks](../../tests/test_trailing_average_crossing.py)

## Availability and comparison design

Both arms use the same `N + 2` contiguous minutes from one instrument,
feed, adjustment and Eastern session date. The replay records when all
inputs were available for each reference and for the comparison. In the
delayed-input fixture the comparison remained incomplete at the cutoff
even though both tested closes were visible. The late lookback bar
completed the evidence one microsecond later.
Replaying the original cutoff preserved the missing input.

A prospective comparison with H1 would first define a common evaluation
clock and require enough visible data to construct both references on
that clock. That gives both arms comparable eligibility while retaining
each arm's own reference. A later decision would also require its
ordinary quote, execution, and risk checks. The lookback, reference
convention, decision and repeat-entry policy, and exits remain open.
