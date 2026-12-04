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
The fill model and broker behavior still need their own evidence.
[Sector partial-fill rehearsal](2026-12-03-sector-partial-fills.md)

```bash
uv run pytest tests/test_spy_allocation_rehearsal.py tests/test_distribution_rehearsal.py tests/test_sector_rebalance.py
```
