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

The late-morning sample had 60 matched boundaries. XLF was narrower in
cents at all 60. SPY was narrower in basis points at 54 boundaries and XLF
at 6. Both ETFs had a quote event from the current second at 59 of the 60
boundaries. The comparison uses the exact same time boundaries for both units.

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

Both dated CTA Symbol File editions for December 7 reported a one-cent
increment for XLF and SPY. TradingBuddy received the first edition on
December 4 at 8:17 p.m. Eastern and the revised edition at 8:42 p.m.
Eastern. The December 4 pilot reports observed cent widths.
[Dated CTA symbol assignments](2026-12-04-odd-lot-quote-fields.md#dated-lot-sizes-and-quote-increments)

## December 7 to 10 opening study

The next study uses the existing 9:30–10:00 a.m. Eastern IEX captures on
December 7, 8, 9, and 10. Each session has 1,800 fixed second boundaries.
The audit retains the separate XLF and SPY distributions. It also counts
which ETF is narrower in each unit at boundaries with a usable quote for
both ETFs. It counts ties, strict reversals, and the subset where both
events occurred in the second being measured. Missing quotes stay out of
the matched comparison. The archived stream must pass the original
capture verification before the audit can retain a receipt.
[Existing opening captures](2026-12-04-iex-displayed-size.md#december-7-to-10-opening-observations)

The tick comparison uses the previous trading day's CTA file for the
opening session. It selects the latest edition listed by the opening bell
and requires its body to have arrived by that same clock. It withholds
tick widths when that edition or a symbol's increment is unresolved. It
also withholds prices below one dollar and rejects prices off the assigned
grid for the tick comparison. The paired ranking uses midpoint basis
points at the same boundaries as the tick ranking. The cents and
basis-point summaries retain their original coverage.
[CTA next-session file and increment fields](https://www.ctaplan.com/publicdocs/ctaplan/CTA_Symbol_File_Specification_ETH.pdf#page=3)

```sh
uv run --no-sync python scripts/audit_iex_spread_units.py \
  --opening-session 2026-12-07 --retain
```

All four sessions were pending at the December 4 check. The December 4
opening was labeled `quotes_not_subscribed`. A synthetic opening replay
checked all 1,800 boundaries and exercised an ETF with no usable quote.
A separate fixture verified that an edition arriving after the opening
bell leaves the tick result unresolved. The deployed December 7 preflight
verified the revised CTA receipt and reported the quote capture as pending.

The archive-only LaunchAgent `org.tradingbuddy.iex-spread-opening-dec07-10`
is loaded for 11:10 a.m. Eastern on the four dates. It reads the existing
opening captures and writes verified audits under
`data/quarantine/iex-spread-units-v1` in the private forward runtime. A
manual launch outside the sample window exited 0. The deployed auditor
reproduced and retained the December 4 pilot with SHA-256
`b10c8543175156a34140e4180d156afc1ad0e14a1ad7ff1733c531ecd315ead0`.
The CTA capture job is loaded for 8:42 p.m. Eastern on December 7, 8
and 9, covering the December 8, 9 and 10 opening reference files. Its
manual launch outside those dates exited 0 at the date guard.
