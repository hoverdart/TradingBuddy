# Quoted spreads in cents and basis points

C12 asks whether a future spread filter would admit different decisions
when it measures the same quote in effective ticks or in basis points of
midpoint. Both are measures of the displayed spread. An increment measures
distance on the quote grid. Basis points measure that distance relative to
the ETF's price.

## December 4 IEX receipt pilot

The audit reused the two previously selected December 4 archive windows.
At each of 60 one-second boundaries per symbol and window, it took the
latest event strictly before the boundary that was locally received by that
boundary. Eligible books had positive integer size and strictly ordered
prices on both sides from IEX. When the latest event had multiple books,
every book had to qualify and both prices had to agree. The latest visible event
could carry forward across boundaries. The audit counted those uses.
[Previous receipt checks](2026-12-04-iex-displayed-size.md)

| Window Eastern | ETF | Usable boundaries | Median spread in cents | Median midpoint spread in bp | Both prices on penny grid | Earlier-second quote | Size conflict with price agreement |
|---|---|---:|---:|---:|---:|---:|---:|
| 11:10–11:11 a.m. | XLF | 60/60 | 1 | 1.762580 | 60 | 1 | 2 |
| 11:10–11:11 a.m. | SPY | 60/60 | 5 | 0.684397 | 60 | 0 | 1 |
| 3:29–3:30 p.m. | SPY | 60/60 | 4 | 0.550445 | 60 | 0 | 1 |

XLF's late-morning spread was 1 cent at 57 boundaries and 2 cents at 3.
SPY's spreads ranged from 2 to 29 cents in the late morning and 2 to 22 cents
in the afternoon. XLF had the smaller late-morning median in cents. SPY had
the smaller median in basis points. The basis-point statistic is the median
of `20,000 × (ask − bid) / (ask + bid)` across the eligible boundaries.
All 180 price pairs sat on the penny grid. These fixed, single-venue windows
provide a receipt audit with no order, fill, or strategy outcome evidence.

Reproduce the audit with `uv run python scripts/audit_iex_spread_units.py`.
The script re-verifies the retained captures and prints the frame hashes,
archive availability clocks, coverage counts, and width distributions.
[Receipt audit script](../../scripts/audit_iex_spread_units.py)

## Effective tick assignments

The June 11, 2026 SEC order extends temporary relief from compliance with
amended Rule 612 until the first business day of November 2027. The amended
rule describes a half-cent or one-cent minimum increment for covered NMS
quotes at $1 or above. The assignment depends on the prior evaluation
period's time-weighted average quoted spread measured by the primary
listing exchange, with a half-cent increment at or below 1.5 cents. The
guide describes that calculation. The later order supplies the compliance
date used here. [SEC June 2026 order](https://www.sec.gov/files/rules/exorders/2026/34-105656.pdf)
[SEC tick-size guide](https://www.sec.gov/resources-small-businesses/small-business-compliance-guides/tick-sizes)

The pilot establishes observed cent widths. The effective tick for a future
comparison needs its own dated exchange assignment, applicable price band,
and observed publication time. For an eligible quote, dividing dollar width
by that increment makes a one-cent width one tick under a penny assignment
and two ticks under a half-cent assignment. The thresholds and observation
schedule for that comparison remain unresolved.
