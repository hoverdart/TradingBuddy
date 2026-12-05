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

## Input coverage on the approved exploration and validation dates

The coverage audit examines 10:01 through 10:05 a.m. Eastern, the
first five completed-minute boundaries after H1's 30-minute opening
range. H1 needs the full opening range and the last two completed
minutes. A C5 lookback of `N` needs the last `N + 2` contiguous
minutes. The audit records the maximum supported lookback at each
boundary by counting the contiguous suffix and subtracting two. A
suffix shorter than three minutes supports no positive lookback. This
is input coverage under the historical bar-end assumption, with no
original receipt times for the historical bars.

The rows below use XLF only, as H1's market filter is disabled.
The C5 column counts days with capacity for at least one positive
lookback. The common column additionally requires H1's inputs. The
receipt retains the full capacity distribution, so any future fixed
lookback can be checked against the same common cohort.

| IEX cutoff (Eastern) | Exploration H1 / C5 / common, out of 334 | Validation H1 / C5 / common, out of 83 |
| --- | ---: | ---: |
| 10:01 a.m. | 298 / 326 / 298 | 80 / 82 / 80 |
| 10:02 a.m. | 297 / 328 / 297 | 80 / 83 / 80 |
| 10:03 a.m. | 298 / 331 / 297 | 80 / 83 / 80 |
| 10:04 a.m. | 299 / 332 / 298 | 80 / 82 / 80 |
| 10:05 a.m. | 298 / 332 / 298 | 80 / 82 / 80 |

At 10:01, 28 exploration sessions supported a positive C5 lookback
but lacked H1's full opening range. At 10:03 and 10:04, one
exploration session at each checkpoint had H1's range and candidate
pair but lacked the third contiguous minute C5 needs. Separate
coverage counts would therefore admit different dates for the two
arms. SIP covered every approved XLF session for both definitions
at every checkpoint. Its supported lookback spans the entire
available opening prefix after reserving the two test closes.

The audit also records separate SPY and paired XLF/SPY coverage on
each feed as data diagnostics. The private receipt
`approved-feed-coverage-v1/both-opening-references.json` has SHA-256
`904017d02d8fb32ae9847446fb0358188702f91c8ff70e07fea170b55d46215c`.
[Coverage audit](../../scripts/audit_approved_feed_coverage.py)

```sh
uv run --no-sync python scripts/audit_approved_feed_coverage.py --opening-reference-windows
```
