# XLF opening continuation on CPI release days

Register before computing. Use official BLS Consumer Price Index
release dates, including only releases observable before the
regular session. At 10:00 enter XLF on a release date if XLF
and SPY have both risen from their regular opening prices.
Match against other eligible, nonrelease sessions of the same
weekday and calendar month with the same price condition.

Use the existing XLF one-share resting entry over 10:02–10:30,
original cap, 5 bps per-side modeled slippage and spread, and
adverse 15:55 exit with fees. Require positive net and a lead over
matched expected net in both approved splits. The earlier window
is descriptive. Report eligible releases without controls.
[BLS CPI release archive](https://www.bls.gov/bls/news-release/cpi.htm)

## Results

| Window | Release sessions | Aligned | Matched | Filled | Net after costs | Matched control expected net |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Earlier | 24 | 7 | 5 | 5 | +$0.257927 | −$0.207082 |
| Exploration | 15 | 5 | 2 | 1 | −$0.091773 | +$0.020717 |
| Validation | 4 | 0 | 0 | 0 | — | — |

Two aligned releases in the earlier window and three in exploration had
no eligible control. Totals use matched opportunities, counting an
unfilled entry as zero. Four of the five earlier fills lost money.
The sole exploration fill also lost money, and validation produced no
eligible signals. The rule failed the promotion criteria.

## Follow-up diagnostic protocol

Keep the original signal, entry window, costs, and exit. Count every
aligned release, including those without a control, to check how much
matching reduced coverage. For each filled order, record the gross
10:00-to-15:55 close move, the effect of using the cap and the exit bar
low, and the remaining spread, slippage, and fee drag. Record the gross
move on unfilled signals separately. This is a descriptive decomposition
of the existing rule and has no promotion gate.

| Window | Filled | Gross on fills | Cap and exit low | Spread, slippage, fees | Net | Gross on unfilled signals |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Earlier | 7 | +1.4150 | -0.3350 | -0.2840 | +0.7960 | +0.0000 |
| Exploration | 4 | -0.2150 | -0.2150 | -0.2046 | -0.6346 | +0.4350 |
| Validation | 0 | — | — | — | — | — |

Dollar amounts sum one-share opportunities. Removing the matching filter
adds three exploration fills. The four exploration fills lost money in
aggregate even at the decision and exit closes, before modeled trading
costs. The only unfilled exploration signal later rose by $0.435. This
sample gives no basis to promote the rule or change the entry.

## Broad-market comparison protocol

On the same aligned release dates, compare each ETF's percentage move
from its 10:00 close to its 15:55 close. Use XLF minus SPY as a descriptive
relative move and summarize fills and misses independently. This
comparison uses neither a fitted hedge ratio nor hypothetical SPY fills.

| Window | Entry | Complete pairs | Mean XLF (bps) | Mean SPY (bps) | Mean XLF minus SPY (bps) |
| --- | --- | ---: | ---: | ---: | ---: |
| Earlier | Filled | 7/7 | +68.02 | +63.61 | +4.41 |
| Exploration | Filled | 4/4 | -8.95 | +11.65 | -20.60 |
| Exploration | Missed | 1/1 | +81.13 | +39.20 | +41.92 |
