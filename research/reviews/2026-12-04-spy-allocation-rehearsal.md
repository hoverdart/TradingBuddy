# Synthetic SPY allocation comparison

December 4, 2026. The variable and fixed SPY/cash arms receive explicit
synthetic target weights. Both use the first exchange session's 9:32 a.m.
Eastern decision cutoff, the same quote checks and identical funding
rules. These are examples of the mechanics for the proposed comparison.
[2019 SPY sizing diagnostic](2026-12-03-spy-whole-share-sizing.md)

The shared quote midpoint marks held shares for sizing. The sizing base
consists of those marked holdings, settled cash, unsettled sale proceeds,
and known distribution receivables at face value. Target share counts
round down. Additions use only settled cash and are capped by the ask
size. Reductions are capped by the bid size. A usable later quote within
the decision's price and time limits is required for a simulated fill.
The fixture assumes one later quote, zero fees, and next-session sale
settlement. Each arm has its own hypothetical execution against the same
displayed depth. [Distribution receipt rehearsal](2026-12-04-spy-distribution-rehearsal.md)

## Results

**Buying with a late distribution.** The variable arm requested three
shares and already held two. Its $81 settled balance could fund zero
additional shares at the $101 ask. The sizing base also included $100
in pending sale proceeds and a $20 receivable. The synthetic 9:33
receipt left the 9:32 decision unchanged. In the alternate fixture, a
matching receipt just before 9:32 raised settled cash to $101 and a
later quote filled one share. The fixed arm requested its existing two
shares in both cases. Reapplying the same distribution receipt leaves
the settled balance unchanged.

**Selling against displayed depth.** Both arms began with five shares.
Their target holdings were two and one shares, respectively. A bid
showing two shares capped each plan at a sale of two. The later fixture
quote filled both hypothetical sales. Each arm retained three shares,
and the $198 sale proceeds stayed pending until the next session. A later
quote showing just one share left both sales unfilled. Replaying after
the deadline retained the earlier eligible fill and excluded a quote
received exactly at the deadline.

A missing target and a visible unmatched distribution each blocked both
arms. The tests show why a later comparison needs to retain target shares,
planned changes and filled shares. Historical eligibility, live account
terms, the choice of partial-fill policy, and the actual strategy targets
remain open.

## Partial fills and cancellation receipts

The synthetic limit-order path reuses the event rules from the sector
rehearsal. A four-share buy at a $101 limit originally reserved $404.
One share filled for $100. Once the fill receipt became visible, $303
remained reserved for the three open shares. The reservation stayed open
when the cancellation happened and cleared when the cancellation receipt
arrived. In a second run it stayed open past the submission deadline
until that receipt. The account retained the one filled share and $405
in settled cash. Repeating the fill receipt left the same balance.

In the sale fixture, one share filled before the remaining two were
cancelled. The account retained four shares and recorded $100 as sale
proceeds due the next exchange session. A distinct fill after the
cancellation was reported as inconsistent evidence. The rehearsal uses
explicit synthetic fill and cancellation receipts to verify accounting.
[Sector partial-fill rehearsal](2026-12-03-sector-partial-fills.md)

## Published sale settlement dates

The synthetic comparison can require a published settlement date whenever
either arm plans a sale. It looks up the notice at the shared decision
cutoff and records that notice with any sale plan. An unavailable date
blocks the pair even if one arm could buy. When neither arm plans a sale,
the comparison can proceed using only the settled cash in each account.
The original next-session fixtures still use their explicit synthetic
assumption. [Historical settlement evidence](2026-12-04-equity-settlement-calendar.md#settlement-on-the-2019-monthly-spy-grid)

For a synthetic July 1, 2019 sale, both the later-quote fill and the
partial-fill receipt path assigned the proceeds to July 3. In either
case the cash remained pending on July 2. A separate cutoff fixture
admitted a notice available exactly at the decision and blocked one
arriving a microsecond later. Replaying after the later notice arrived
still left the original decision blocked. This is day-level accounting.
Actual broker cash release times remain unverified.
[Synthetic allocation tests](../../tests/test_spy_allocation_rehearsal.py)

The published-settlement journal initializer also retains the notice
date, availability time and source in the hashed opening record. A
restart can show the original notice and reconstruct pending sale
proceeds from the stored fills.
[Journal settlement evidence](2026-12-04-equity-settlement-calendar.md#published-dates-in-the-synthetic-order-journal)

## Local restart rehearsal

The synthetic journal stores the planned instruction and opening account
along with its run identity and a digest. Receipt appends use an immediate
SQLite transaction and full synchronous commits. The journal checks the
receipt against the existing replay before committing. Identical retries
reuse the existing record. A changed payload under the same identifier
requires reconciliation. Reopening verifies the stored fixture and receipt
digests and rebuilds the state at the requested cutoff.

The test generated a four-share limit instruction with the SPY fixture,
started a child process, and committed an activation and one partial
fill. It sent `SIGKILL` after the child reported the commit. A fresh
process recovered one share, $405 of settled cash, and a $303 reservation
for the three open shares. A cutoff before the fill receipt recovered the
original $404 reservation. The restarted process retried the fill,
committed a late cancellation receipt, and released the reservation only
when that receipt became visible. The share and settled balance stayed
in the rebuilt account.

Separate tests exercised concurrent identical deliveries, a conflicting
receipt, an out-of-order receipt, a missing file, a mismatched run, and a
changed stored payload. This establishes local recovery from committed
synthetic receipts. The separate supervised broker drill and real broker
reconciliation still need evidence.

### Reconciliation after restart

The fresh process compared the recovered journal with a separately
supplied synthetic snapshot. The snapshot reported one share held, $405
settled cash, and a three-share buy still open with $303 reserved. All
fields matched. The next decision stayed blocked while the order was open.
After the cancellation receipt changed the journal, the older snapshot
could no longer clear the check. A fresh snapshot with one held share,
$405 settled cash, zero reserved cash, and an empty open-order list
cleared the synthetic readiness check.

The check compares holdings, settled and reserved cash, unsettled sale
credits by settlement date, and open-order identifiers, sides, prices
and quantities. The replay at snapshot time and the replay at decision
time come from one consistent journal read. Future, stale, incomplete,
wrong-run, or missing snapshots block readiness, as does a planned order
with an unresolved lifecycle. This implements the comparison for the
synthetic fixture, with broker reconciliation remaining a separate gate.
[TradingBuddy risk policy](../../TradingBuddy_Implementation_Plan.md#4-non-negotiable-risk-and-execution-behavior)

```bash
uv run pytest tests/test_spy_allocation_rehearsal.py tests/test_distribution_rehearsal.py tests/test_sector_rebalance.py
uv run pytest tests/test_synthetic_order_journal.py
```
