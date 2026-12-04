# Failed breakout recovery and its information clock

Candidate C2 asks whether a later recovery above the opening range
contains information beyond an initial breakout. Holmberg, Lönnbark
and Lundström study thresholds above and below the opening price.
Their working paper's rule concerns the first crossing. The completed
breakout, return and recovery sequence is TradingBuddy's research
proposal. [Umeå working paper, sections 1 and 2](https://www.usbe.umu.se/digitalAssets/102/102002_ues845.pdf#page=3) · [Published article](https://www.sciencedirect.com/science/article/pii/S1544612312000438)

## Synthetic sequence rehearsal

The caller supplies a window of completed opening bars. After that
window is visible, the first completed close strictly above its high
establishes the initial breakout. A later close within both range
bounds establishes the return. A subsequent completed close strictly
above the high establishes the recovery. The rehearsal records a
close below the low as a separate end to the first path. It uses a
two-minute opening window in the fixtures. The eventual definition
of the window, the allowable recovery time and repeat attempts are
open protocol choices.

The path requires every preceding minute, with one symbol, feed,
adjustment and Eastern session date. Each stage records its bar end
and the latest availability time among the bars needed to establish
that stage. The fixture exposed a later recovery bar while the
preceding inside-range close was still missing. The path stopped
at the gap. Both the return and the recovery became knowable when
the inside-range close arrived one microsecond after the cutoff.
Replaying the original cutoff reproduced the earlier state. Fixtures
also covered closes equal to either range boundary, intrabar highs
above the range, a missing range minute and mixed or duplicate inputs.
[Path rehearsal](../../src/tradingbuddy/research/breakout_path.py) · [Synthetic checks](../../tests/test_breakout_path.py)

### First-published versus updated minute bars

The same synthetic path can be read from first-published bars or
from the latest valid updates visible at one cutoff. An update
requires a visible original for that minute and a later receipt.
Updates with a tied receipt time leave the revised arm unresolved.
Both arms use the same opening window and path rules.

In one fixture, a revision raised the range high from 12 to 13.
The first-published path had already recorded a recovery at the
earlier cutoff. The revised path at the later cutoff had no first
breakout because its highest later close equaled the revised high.
In a second fixture, an update supplied an inside-range close and
made both the return and the recovery knowable at the update's
receipt time. Replaying the earlier cutoff retained its original
evidence. [Revision rehearsal and tests](../../tests/test_breakout_path.py)

The same receipt selection code reproduced the retained December 2
and December 4 stream verifications exactly. In the December 4
receipt, one bar update was visible at both verification checkpoints.
The original 10:00 opening-bar result remained blocked by late bars.
The path comparisons above used only synthetic bars. A prospective
protocol still needs to choose a revision policy. [Updated IEX bar receipts](../../reports/v1-forward-observer-operations.md#receipt-timing-for-updated-iex-bars)

## Prospective comparison design

An initial-breakout control can follow the first completed crossing
at its own receipt-time clock. A second comparison can isolate the
recovery condition at a common later clock by requiring a first
breakout known by that clock in both arms. Both arms would need the
same observable execution opportunities, costs, risk gates and exit
policy. The control's eligibility must come from the path available at
its decision time. A later recovery cannot decide which earlier
breakouts belong in the control. Revision handling, range window,
decision schedule, and exits remain open before registration.

The December 2 IEX opening audit supplies an observed timing constraint.
At 10:00 a.m. Eastern, the collector had 29 of the 30 required minute
bars for both XLF and SPY. The 9:59 bars were the missing minutes.
Re-running the retained receipt produced the same blocked result.
This checks a possible opening-range input window. The path rehearsal
was run on synthetic bars only.
[Opening receipt audit](../../reports/v1-forward-observer-operations.md#first-30-minutes-on-iex) · [30-minute cutoff verifier](../../scripts/verify_alpaca_stream.py)

The checked stream verification SHA-256 is
`15c1b1c6c92b8427284b24f321dab9dc28da23695edf9f3d8bb1bfeb90871d56`.

On the frozen historical dates, IEX supplied the first 30 minutes for
both XLF and SPY on 290 of 334 exploration sessions and 80 of 83
validation sessions. The March 10, 2025, recheck returned no IEX
bars for either ETF even though IEX historical trades included
regular sales at the open. Under the C2 path rehearsal's input
contract, that date has an incomplete opening range. A trade- or
quote-defined path would require its own preregistered rules and
observable clock.
[Historical opening coverage and gap rechecks](../../reports/phase-1-approved-replay-clock.md#trade-evidence-at-missing-iex-opening-minutes)

## Quote-sampled comparison

IEX historical quotes contained at least one unambiguous two-sided
book in all 53 sampled bar gaps. The longest observed time from
the last qualifying book to minute end was 3.844 seconds. This
establishes that a quote can be present inside a missing-bar minute.
An opening range derived from quotes needs its own full-window
coverage and original receipt-time checks.
[Quote coverage in the same bar gaps](../../reports/phase-1-approved-replay-clock.md#quote-coverage-in-the-same-iex-bar-gaps)

One comparison to preregister would sample the midpoint of the
latest eligible book at each completed minute boundary. The sample
would require the quote event to precede the boundary and the
quote to have been received by that boundary. If the newest visible
book has competing observations, is one-sided, or exceeds the
registered freshness limit, the path stops. The opening range and
the later crossing, return and recovery would each use these
scheduled same-feed midpoint observations. Both arms would use
the same input definition and compare at the same later decision
clock. The sampling rule, age limit, windows and execution
conventions remain open for registration.

The synthetic boundary rehearsal admitted a quote whose event
preceded the boundary and whose availability equaled it. A newer
event received one microsecond afterward stayed outside the sample.
An event received before the boundary also stayed outside when it
became available afterward. Competing books and zero size at the
latest visible timestamp blocked the sample. The fixtures supplied
their own quote age. [Boundary rehearsal](../../src/tradingbuddy/research/breakout_path.py) · [Synthetic receipt checks](../../tests/test_breakout_path.py)

The December 4 regular-session transport check verified both ETFs'
quotes at one actual minute boundary, with original local receipt
times and nanosecond event clocks. The next four scheduled opening
captures will measure the entire 30-minute grid on the same feed.
[Opening quote receipt checks](../../reports/v1-forward-observer-operations.md#iex-quote-receipts-at-opening-minute-boundaries)

The historical IEX comparison selected the same two books as the
live receipt cutoff on December 4. The comparison tracks repeated
records, late matching receipts, and historical books absent from
the stream separately. This lets the full-opening follow-up check
whether the historical event clock would have supplied a different
input at any scheduled boundary.
[Same-feed reconciliation](../../reports/v1-forward-observer-operations.md#comparing-original-receipts-with-later-iex-quote-history)

### Post-range quote observation

The 30-minute opening capture stops before the first post-range
minute boundary. A path that uses all 30 opening samples needs at
least three later boundaries to observe a breakout, a return and
a recovery. A separate December 11 capture will keep one IEX
connection through 10:15 a.m. Eastern and report coverage for the
first 30 boundaries and the 15 later ones separately. Historical
IEX pages will be compared against the same original boundaries.
The scheduled capture is pending. The extra coverage will show
which inputs were visible. The decision cutoff and quote age limit
still need a prospective protocol.
[December 11 collection times](../../reports/v1-forward-observer-operations.md#post-range-iex-quote-receipts-on-december-11)

The March 10, 2025, IEX history supplied a two-sided quote in every
opening minute for both ETFs. Its latest XLF timestamp before
9:59 a.m. Eastern carried two bids with the same price and different
sizes. Both prices agreed across the two books. A strict full-book
path would block at that boundary even though both 10:00 books
were unambiguous. A prospective midpoint-only comparison can
specify how to handle size-only disagreements before registration.
The historical archive leaves receipt times unknown.
[Full-opening quote grid](../../reports/phase-1-approved-replay-clock.md#opening-quote-coverage-on-the-full-session-iex-bar-gap)

### Synthetic comparison of quote agreement rules

Both paths use the same minute boundaries, opening window, supplied
quote age, and breakout sequence. The full-book path requires one
distinct book at the latest visible timestamp. The price-only path
requires each visible book at that timestamp to show positive size
on both sides and to agree on the bid and ask prices. Equal
midpoints alone are insufficient when the actual bid or ask prices
differ.

The synthetic sequence used an initial breakout, a return inside
the range, and a later recovery. Competing sizes on the return
minute blocked the full-book path. Agreeing prices let the
price-only path record the return and then the recovery. In a
second fixture the competing size arrived one microsecond after
the scheduled cutoff. The original sample stayed the same, and
both paths later recorded the recovery. When the first quote in
the opening range was itself late, the later replay still showed
the original missing minute for both paths.

This comparison isolates the definition of an eligible research
input. The prospective quote freshness limit and the treatment of
size uncertainty for execution remain open.
[Synthetic quote comparison](../../src/tradingbuddy/research/breakout_path.py) · [Original-cutoff tests](../../tests/test_breakout_path.py)

### Quote agreement in recorded data

The coverage audit applies both rules to the same latest visible
timestamp. The price-only rule requires every visible book at that
time to be two-sided and to agree on both prices. In the synthetic
receipt check, two sizes passed the price-only rule at the first
boundary. A zero-size book that arrived one microsecond later left
the earlier boundary intact and blocked the next one. Different bid
and ask prices also blocked a later sample with equal midpoints.

| Historical IEX session | Both ETFs had usable latest books under full-book agreement | Both ETFs had usable latest books under price agreement |
| --- | ---: | ---: |
| March 7, 2025 | 29 of 30 | 30 of 30 |
| March 10, 2025 | 29 of 30 | 30 of 30 |
| March 11, 2025 | 30 of 30 | 30 of 30 |

Each added boundary came from XLF. The counts above use the
historical event clock and reproduce the retained full-book grid.
The December 4 regular-session capture from 12:42 to 12:47 p.m.
Eastern verified the original receipt times. Both rules admitted
the latest quote from the completed minute for both ETFs at all
five boundaries. The forward opening checks are scheduled from
December 7 through December 11.
[Quote coverage audit](../../scripts/audit_iex_quote_agreement.py)

## Common-clock control rehearsal

The caller supplies one scheduled comparison boundary, one quote
rule, an opening range, and a quote age limit. Both arms use the
same receipt-timed samples. Every scheduled sample through the
comparison boundary must be available. Once an initial breakout is
known, it satisfies the control condition. Recovery adds its own
condition at that same boundary, so a recovered path can appear in
both arms.

On the synthetic sequence, the earlier checkpoint admitted the
initial-breakout control. At that point the recovery condition
was false. Replaying the earlier checkpoint with the later quotes
present produced the same result. At a later checkpoint both
conditions were true.

The fixture also kept an earlier recovery in the recorded path
while blocking both arms at a later cutoff with a stale quote.
A fresh quote at the following cutoff left the prior sample gap
intact, even after the late message was visible. A breach below the
range before recovery ended the first path and left both arms unavailable.
The matched decision
schedule, freshness limit, execution gates and exit rules remain
open for registration.
[Comparison code](../../src/tradingbuddy/research/breakout_path.py) · [Common-clock fixtures](../../tests/test_breakout_path.py)

### Recovery history and price at the comparison cutoff

The initial-breakout control and recovery arm can both use an
additional requirement that the sampled midpoint is strictly above
the opening range at the comparison cutoff. Another recovery check
requires every scheduled sample after the first recovery to stay
strictly above the range high. The rehearsal retains the first
boundary at which this condition failed.

| Sample after a first recovery, with range high at 12 | Recovery recorded by cutoff | Recovery and current sample above range | Recovery held at every sampled boundary |
| --- | --- | --- | --- |
| The recovery sample is 14 | Yes | Yes | Yes |
| The next sample is 12 | Yes | No | No |
| A subsequent sample is 15 | Yes | Yes | No |

The fixture also covered a move inside and below the range after
recovery. A reversal quote arriving after a cutoff left that
cutoff's result intact. A missing or stale sample blocked the
matched comparison, even when the recorded path included a recovery.
The checks use scheduled samples. The eventual recovery policy,
reset and repeat-entry rules remain open. [Cutoff fixtures](../../tests/test_breakout_path.py)
