# Opening entry capped at the displayed bid

Register before replay. On the examined exploration and validation
dates, use the two frozen XLF opening signals. For each signal,
retrieve the verified bid in the existing 250 ms decision spread
audit. Cap the resting order at the lower of the original cap or
the bid rounded down to cents. Skip if a qualified quote is absent.
Keep the original bar trade-through, expiry, stop, modeled costs,
and sizing. Compare the original and new caps on the same quote-
eligible signals, and reconcile the complete original replay first.
This tests entry price sensitivity and does not establish queue
position, liquidity at execution, or actual fills.

| Window and model | Original net | Bid-cap net | Closed trades under either cap |
|---|---:|---:|---:|
| Exploration, combined | +$0.12 | +$3.02 | 8 |
| Exploration, signed volume | +$4.86 | +$7.23 | 9 |
| Validation, both | +$1.82 | +$2.02 | 1 shared |

Every signal had a qualified decision quote. The original accounts
reproduced exactly. The bid cap retained the same closed dates in all
four comparisons and caused no terminal halts. The validation result
is still one shared trade. The improved bar replay motivates
checking displayed asks at the modeled fill times before relying on
the entry assumption.

Reproduce with
`uv run --no-sync python data/v1-opening-at-mark-entry/bid_cap.py`.

## Displayed ask support

Register before collecting. For each distinct bid-cap modeled
fill minute, archive the raw XLF SIP top of book. Count valid
asks at or below the cap with enough displayed size. For tied
timestamps, require all quotes to qualify. Measure total and
longest continuous display duration through the minute end,
without filling time before the first update. This checks displayed
price and size, leaving execution and queue priority unmeasured.

All 12 distinct cap-and-size records across 11 fill minutes had
a qualifying displayed ask. Every case had at least 25.15 seconds
of total qualifying display and at least 2.55 seconds of continuous
qualifying display. The repeat audit reused verified archives and
reproduced the result. This supports the quoted price and displayed
size assumptions on those dates. Queue priority, routing and
actual fills remain unmeasured.

Reproduce with
`uv run --no-sync --env-file .env python data/quarantine/opening-decision-bid-entry-audit/audit.py`.

## Later historical bid-cap replay

Register before collection. Keep the examined September–November
2026 replay signals exactly as saved. Collect XLF decision quotes
for their union of signal dates, independent of trade outcomes.
Use the same 250 ms delay, freshness, validity and lower-cap rules.
Reconcile the two original accounts, then report bid-cap net,
closed trades, and terminal risk on the same quote-eligible dates.

All seven unique signal dates had qualified decision quotes.
Both models reproduced +$5.18 on six original closes and earned
+$6.36 on the same five bid-cap closes. Neither halted. The
removed November 12 fill lost $0.42 under the original cap.
On November 20 the lower cap increased size from four to five
shares, worsening the realized budget overrun from $2.23 to
$2.49. The two account results share the same closes.

Reproduce with
`uv run --no-sync --env-file .env python data/v1-opening-at-mark-entry/bid_cap_later.py`.

## Displayed ask support for the later closes

Register before collecting. Apply the same fill-minute quote
validity, size and persistence audit to all later bid-cap closes.
Deduplicate identical model records. Report absence of a
qualifying quote if observed. No orders are sent.

All five later fills had qualifying displayed asks. Each had
at least 39.19 seconds of total qualifying display, including
at least 34.31 continuous seconds. The audit deduplicated the
two models' identical fills. Actual routing and fills remain
unmeasured.

Reproduce with the same quote audit command and `--later`.

## Bid-cap replay sized from the original cap

Register before replay. Keep entry decisions, lower execution
cap and order handling as in the bid-cap test. Size using the
original higher cap, including the existing fee estimate and
affordability calculation. Recompute that original-cap size
using the sensitivity account's current equity and settled cash.
Compare with the same bid cap using ordinary sizing. Report on
the same examined dates and track budget overruns. Keep the
actual stop and realized execution model unchanged.

| Window and model | Bid cap with ordinary sizing | Bid cap with original-cap sizing | Closes under either sizing rule |
|---|---:|---:|---:|
| Exploration, combined | +$3.02 | +$1.47 | 8 |
| Exploration, signed volume | +$7.23 | +$6.68 | 9 |
| Validation, both | +$2.02 | +$2.02 | 1 shared |
| Later, both | +$6.36 | +$6.86 | 5 shared |

All accounts stayed above cash and had no terminal halt. Using
original-cap sizing reduced later November 20 exposure enough
that no closed trade exceeded its entry budget in these
accounts. It reduced exploration net compared with ordinary
bid-cap sizing. The later and validation closes remain shared,
and this is evidence on already examined dates. Reproduce with
`--original-sizing` on the two bid-cap replay commands.

## 2018–2020 chronological test

Register before collecting. Use the two previously fitted
2018–2020 evaluation recipes and all their existing signal dates.
Collect the same one-minute decision quote window and apply the
same 250 ms delay, freshness and validity requirements. Keep
original-cap sizing and the existing spread, slippage, fees and
protective stop. Compare against the original replay on the same
quote-eligible dates and report unqualified signals separately.

| Recipe | Original net | Bid cap with original sizing | Closed trades under either cap |
|---|---:|---:|---:|
| Combined | −$10.14 | −$5.82 | 21 |
| Signed volume | −$10.39 | −$6.45 | 19 |

Both recipes shared one unqualified signal on May 17, 2019.
Removing the unqualified date from the comparison did not remove
an original close. The bid-cap variant retained the same closed
dates and share counts, reduced losses by $4.32 and $3.94, and
left both earlier accounts negative. Neither halted.

Reproduce with
`uv run --no-sync --env-file .env python data/v1-opening-at-mark-entry/bid_cap_later.py --earliest --original-sizing`.

Realized budget overruns fell from three to one in each account.
The remaining trade lost $2.69 on March 18, 2020.

## Contribution of changed fills

Use saved original-sized traces to decompose bid-cap changes by
matched, removed, and added close dates. Keep differences in
position size and exit timing in the matched contribution.

| Window | Combined / signed-volume gain on retained trades | Original net of removed trades, shared by both |
|---|---:|---:|
| Exploration | +$1.35 / +$1.82 | $0.00 |
| Validation | +$0.20 / +$0.20 | $0.00 |
| Later | +$1.26 / +$1.26 | −$0.42 |
| 2018–2020 | +$4.32 / +$3.94 | $0.00 |
| 2020–2022 older fits | +$4.37 / +$5.22 | +$2.76 |
| 2020–2022 refits | +$0.95 / +$1.33 | +$1.38 |

The lower cap improved retained-trade net in every examined
account and added no closes. The trades it removed were net
losers later and net winners in both 2020–2022 tests. This
explains why cheaper entries did not consistently improve
the portfolio result.

Reproduce with
`uv run --no-sync python data/v1-opening-at-mark-entry/bid_contribution.py`.

## Displayed prices on expired 2020–2022 bid attempts

Register before collection. Include every matched original close
whose bid-cap version recorded an expired entry in either
2020–2022 test. Look for valid displayed asks at or below the
bid cap with enough size for one share between 10:01 and 10:30 ET,
the bar replay's eligible execution intervals. Check all events
at tied timestamps. Measure supported dates and display duration.
This tests whether bar trade-through and displayed-price evidence
differ. One-share quote support does not imply a modeled position
of a larger size could execute or that any order would have filled.

Five of seven distinct expired dates never showed a qualifying
ask. Two showed one. November 4, 2020 had 14.746 seconds of
qualifying display in aggregate, and March 9, 2021 had 5.964.
The observed asks support the test price briefly on those two
dates. The existing replay's trade-through requirement was
stricter than a displayed ask touching the cap. The replay
results remain as recorded.

Reproduce with
`uv run --no-sync --env-file .env python data/quarantine/opening-bid-cap-expiry-audit/audit.py`.
