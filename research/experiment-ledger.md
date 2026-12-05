# Experiment ledger · November 28, 2026

| Registration | Reason and primary comparison | Reservation | Status and next decision |
|---|---|---|---|
| [Huber account v1](registrations/huber-account-v1/protocol.md) | One-share evidence cannot resolve account fills or risk. Compare Huber net per close with unconditional, also require positive net, sufficient closes and risk survival. | 126 XNYS sessions, 2026-11-30 to 2027-06-01. First session supplies context. | Registered and deployed before collection. Verify 2 bar snapshots and 3 original quote windows after November 30. Score once the endpoint is due. [Code, config and protocol hashes](registrations/huber-account-v1/bindings.json) |
| [IEX Huber quote fit v1](registrations/iex-huber-quote-fit-v1/protocol.md) | Fit the existing quote-model recipe on the feed available for real-time use. | Earlier IEX training archive, September 2022 to September 2024, with 187 complete 250 ms quote pairs. | Reproduced the same training receipt twice. |
| [IEX Huber quote validation v1](registrations/iex-huber-quote-validation-v1/protocol.md) | Compare the fixed IEX fit with unconditional entry and cash under the original quote rules. | January 30–May 29, 2026. 79 bar-eligible days and 75 quote-covered days. | **Inconclusive.** One selection before quote coverage, zero covered selections. Candidate remains offline. |
| [Monthly trend v1](registrations/monthly-trend-v1/protocol.md) | Test one 12-month long-or-cash rule after matching development exposure, funding cash, and charging turnover. | June 2016 warmup, July 2017–December 2021 development, January 2022–December 2025 reserved. SPY history overlaps earlier research. January 2027–December 2029 reserved prospectively. | **Inconclusive on data eligibility.** No calibrated exposure weights. Archive the historical attempt. Future confirmation requires eligible calibration and evidence available by its first decision. [Code, config and protocol hashes](registrations/monthly-trend-v1/bindings.json) |
| [XLF attribution v1](registrations/xlf-attribution-v1/protocol.md) | Explain the published Huber sign reversal in dollars. Use signed volume to test portability. | Previously examined XLF exploration snapshot and date-matched historical SIP quotes only. | Both endpoints and both bridges reconciled, zero residual. Close the diagnostic. [Code and configuration hashes](registrations/xlf-attribution-v1/bindings.json) · [Source-record hashes](registrations/xlf-attribution-v1/source-hashes.json) |

Prior scope audit found the historical XLF studies used SPY as context. The existing Huber account gate had insufficient historical closes in the later samples. The original fixed-clock Huber quote registration still has its separate two-cost gate. No previous four-ETF timing registration appeared in the checkout's reports or research registry. The blocked development attempt and its unsuccessful DBC re-fetch are retained. No alternative entry clock, threshold, universe or lookback was tested.

[Commands, tested cases, output hashes and decisions](../reports/weekend-research-2026-11-28.md)

## Registration and receipt audit

The archive audit checks the files named by each binding, follows the
retained versions of revised bindings, and verifies the IEX fit and
validation receipts against their declared inputs. It reads existing
artifacts and hashes without rerunning the fit, benchmark, or account
evaluation.

| Registration | Verified evidence |
| --- | --- |
| Huber account | All 22 files matched in the checkout and private observer deployment. Both archived binding versions and the deployed fit matched. |
| Monthly Trend | All 11 bound files and both archived binding versions matched. |
| XLF attribution | All 17 bound files and 11 archived source references matched. |
| IEX Huber fit | The protocol, fitter, four dependencies, and two coverage receipts matched the archived fit. Two bar snapshots and 398 quote windows reproduced the input coverage. |
| IEX Huber validation | The protocol, evaluator, and coverage receipt matched and referenced the verified IEX fit. Two bar snapshots and 158 quote windows reproduced the input coverage. |

The Huber check establishes which bytes are deployed. The registered
forward outcome remains pending its observation window.

```sh
uv run --no-sync python scripts/audit_research_registry.py --retain
```

The December 5 audit checked 602 original-response and normalized-page
pairs. It followed the archived pagination, matched each normalized page
to the hash of its original response, and recalculated the first-30-minute
and prior-close requirements, then the fixed-clock quote outcomes.

| IEX reservation | Bar-eligible sessions | Both quotes at 250 ms | Both quotes at 1,000 ms |
| --- | ---: | ---: | ---: |
| Training | 199 | 187 | 192 |
| Validation | 79 | 75 | 78 |

The quote coverage uses archived event timestamps. Original market
receipt times remain unknown. The expanded private receipt under
`research-registry-audit-v1/` has
SHA-256 `cd9429ccbbae2e7ca99703a1600bf48cb6d8313d62f8ebec067d3c745ebca9fc`.

## December 3, 2026 sector feasibility

The first shared month for the eleven-fund ranking has all 77 SIP month-end
observations and 11 first quotes. The exact opening minute is present for ten
funds. A second retrieval confirmed the XLC gap. State Street reconciled all
32 vendor distributions by ex-date and amount and supplied payable dates.
Point-in-time publication evidence, a common execution convention and
comparable funded exposure for the whole-share controls remain open.
[Coverage findings and reproduction](reviews/2026-12-03-sector-data-pilot.md)

The common-clock audit on that same SIP tape found usable latest events for
all eleven funds from the two-second cutoff onward. Conflicting simultaneous
XLY records blocked the one-second cutoff. Original receipt times remain
unknown. The separate December 4 IEX batch returned a usable joint
snapshot for all eleven funds before 9:32:05 a.m. Eastern. Its quotes
were 48.090–150.957 ms old at local receipt.
[Quote-clock checks](reviews/2026-12-03-sector-quote-clock.md)

The 2019 extension checked every first session of the month. All 198
formation marks were present. Exact 9:32 a.m. SIP bars verified on
131 of 132 observations. The best coverage among the five declared
quote cutoffs was ten complete months out of twelve, with different
months missing at different cutoffs. That leaves joint quote
availability and the no-rebalance rule open.
[Full-year data audit](reviews/2026-12-03-sector-monthly-coverage.md)

The synthetic carry rehearsal exercised three arms through a blocked
June rebalance and an eligible July rebalance. All three skipped the
shared failed-clock decision and settled due credits. The July cash
check prevented the ranked arm from funding a purchase with same-day
sale proceeds. The other two arms had enough settled cash.
[Carry and settlement rehearsal](reviews/2026-12-03-sector-rebalance-rehearsal.md)

The partial-fill follow-up preserved a completed sale when its replacement
purchase was denied. A separate buy retained a reservation for open shares
and released it on cancellation. Replaying the synthetic event log
reconstructed the balances and rejected conflicting events.
[Partial-fill and cancellation rehearsal](reviews/2026-12-03-sector-partial-fills.md)

The 2018 distribution announcement times remain unresolved. The new
issuer observation archives keep the exact receipt time and later
versions for each December 2026 amount. The baseline covered eleven
funds with zero December records present. Daily capture is scheduled
through January 6, 2027. [Distribution timing audit](reviews/2026-12-03-sector-distribution-timing.md)

The same 2019 SIP quote cutoffs produced median spreads of 1.71 to
1.78 basis points. A $1,000 equal-weight whole-share allocation funded
nine or ten of its eleven intended sleeves in all 45 complete vectors.
Displayed ask depth covered all affordable quantities in this diagnostic.
Fractional funding, comparable exposure and any actual execution still
need a separate design. [Spread and funding audit](reviews/2026-12-03-sector-spread-and-funding.md)

The exposure audit enumerated all 165 three-fund subsets in each of 45
complete snapshots. Matching invested dollars alone left a median
10-cent funding gap. Requiring every control sleeve to hold a share
left a $1.02 median gap and still produced substantial deviations from
the equal-sleeve target. [Whole-share exposure matching](reviews/2026-12-03-sector-exposure-matching.md)

The 52-week-high input audit found all 3,927 scheduled vendor daily
closes in each of the raw and split-only SIP series, covering six
monthly formation windows. Five funds had the same approximate 2-for-1
scale throughout the span, consistent with the issuer's December 2025
splits. Official-close provenance and original quote receipt times remain
open. The high-water-mark candidate remains unscored.
[Daily-input and split coverage](reviews/2026-12-03-sector-52-week-data.md)

An archived auction comparison found 3,893 qualifying NYSE Arca closing
trades among 3,927 fund-sessions. The closing prices differed on 467
paired observations. Seven closing-trade timestamps lagged the scheduled
close by several hours on the documented August 12, 2019 SIP outage date.
Every formation window had a gap in auction coverage. Official fallback
prices and original receipt times remain unresolved.
[Closing-trade reconciliation](reviews/2026-12-03-sector-close-auctions.md)

Two public NYSE reports matched the Arca closing trade on all 22
sampled fund-sessions. Twenty-one raw SIP daily closes matched. XLV's
October 7 daily close equaled the exchange report's bid/ask midpoint
fields. The reason for that equality remains unknown.
[Independent exchange samples](reviews/2026-12-03-sector-close-auctions.md#public-nyse-reports-for-two-sector-sessions)

The official-close source review found an explicit issuer field and two
historical NYSE source leads. The first issuer capture downloaded all
eleven official-close displays. Every page was a session behind. Two
daily checks through January 6 retain the actual receipt times and later
price versions. [Issuer close observations](reviews/2026-12-03-sector-official-close-source.md)

Fractional cent sizing matched the full budget in all 7,425 eleven-fund
allocations tied to a three-fund whole-share basket. Every sleeve was
within a cent of equal dollars and within the displayed ask size in the
diagnostic. Alpaca's paper asset endpoint currently lists all eleven
funds as fractionable. Basket execution remains unverified.
[Fractional sizing audit](reviews/2026-12-03-sector-fractional-funding.md)

The sector mandate audit flagged three six-month windows and three
twelve-month windows spanning the September 2018 change. Four shared
issuers alone accounted for 52.40% of XLC's June net assets while
also held by XLK or XLY. The overlap matters for interpreting an
equal-sector control during the transition.
[Sector mandate audit](reviews/2026-12-03-sector-mandate-change.md)

## December 3, 2026 SPY volatility-sizing feasibility

A monthly SPY/cash proposal has all 251 vendor daily closes in each
adjustment series and all 12 sampled minute bars and first quotes. Five cash
distributions matched the issuer's ex-dates and amounts, and the issuer
supplied the payable dates. The proposed control is a fixed SPY/cash mix
matched on intended development exposure. Official-close provenance,
point-in-time availability, cash terms and the allocation rule remain open.
[SPY input audit](reviews/2026-12-03-spy-volatility-inputs.md)

A conditional-volatility candidate would reduce SPY exposure only during
high-volatility months and use an exposure-matched fixed control. The
published two-sided mechanism increases leverage in low-volatility states.
The public CTA directory supplies five calendar years of listed files
before the 2019 coverage grid, short of the published ten-year history.
[Conditional-volatility candidate](reviews/2026-12-03-spy-volatility-inputs.md#a-high-volatility-only-candidate)

State Street's NAV workbook spans the 2009–2018 history window. Its
NAV rounded to cents differed from the corroborated Arca close on 241 of the
251 overlap sessions, and it has entries on three exchange closure dates.
Coverage for the pre-2014 exchange closing-price series remains open.
[Issuer workbook audit](reviews/2026-12-03-spy-volatility-inputs.md#state-streets-historical-workbook-covers-nav)

A separate VIX-based SPY candidate has all 2,516 Cboe closes on the
2009–2018 exchange calendar and the exact preceding-session close in
all twelve prior-calendar-date ALFRED vintages. The January 1, 2019
vintage has all 2,516 closes and differs from current Cboe on one
2009 session. Every decision-date vintage includes the eventual close
of the decision session. The candidate's rule remains unregistered.
[VIX source and vintage audit](reviews/2026-12-03-spy-volatility-inputs.md#a-separate-vix-based-risk-candidate)

State Street's first direct SPY close capture contained the December 3
price before the December 4 opening cutoff. Its distribution history
still had zero December entries. The sponsor's December 18 regular and
December 31 conditional ex-dates now have prospective receipt checks.
The February 1 cutoff will test all twenty closes required for the
January formation window. [Issuer availability audit](reviews/2026-12-03-spy-issuer-availability.md)

The December distribution cutoff check now pins the latest successful
issuer response even when the December entry is missing. The December 4
response at 7:40 p.m. Eastern listed neither ex-date. Both opening cutoffs
and any account credits remain pending.
[December distribution receipt coverage](reviews/2026-12-03-spy-issuer-availability.md#december-distribution-receipts-at-the-ex-date-cutoffs)

All twelve SPY diagnostic dates had an EFFR observation in the prior-day
ALFRED vintage. Each same-day vintage added a newer effective date, with
its exact intraday availability unresolved. This supports a benchmark
coverage check. The account's actual cash-credit terms remain open.
[Cash rate vintage audit](reviews/2026-12-03-spy-cash-rate-coverage.md)

At $1,000, each whole SPY share represented roughly 25 to 31 percentage
points on the 2019 opening quotes. At $100,000, the displayed size covered
all affordable whole shares on seven of twelve dates. Both limits matter
when matching the fixed and variable SPY exposures.
[Whole-share sizing audit](reviews/2026-12-03-spy-whole-share-sizing.md)

The earlier and later quotes supported all affordable shares on eight
and seven dates respectively at $100,000, and on all twelve dates at
$1,000. At the higher budget, displayed capacity changed on three dates
while the ask price stayed the same.
[Sizing around the cutoff](reviews/2026-12-03-spy-whole-share-sizing.md#displayed-depth-around-the-cutoff)

The prospective EFFR sampler now records actual receipts before and
after the usual release and revision times. Its two overnight checks on
December 4 both saw December 2 as the latest effective date. It will
audit the 39 opening cutoffs through February 1 alongside the issuer
price observations.
[Timestamped EFFR observations](reviews/2026-12-03-spy-cash-rate-coverage.md#timestamped-new-york-fed-observations)

The combined December 4 check found both the December 3 official SPY
close and the December 3 EFFR observation by 9:32 a.m. Eastern. The
February 1 check applies the same clock to the full set of twenty
required closes and the EFFR observation.
[Common-cutoff coverage](reviews/2026-12-03-spy-issuer-availability.md#official-close-and-effr-at-the-same-cutoff)

The issuer audit now retains the selected version for each close at
both the daily and formation cutoffs. The December 3 close appeared at
its original receipt and retained both source hashes in a later
replay. The February formation remains pending.
[Versioned close selection](reviews/2026-12-03-spy-issuer-availability.md#close-versions-at-the-daily-and-formation-cutoffs)

The historical cash benchmark now has a prior-day ALFRED observation
on all 335 calendar days between the first and last 2019 opening
checks. The newest effective dates were two to five days old. All
twelve separate monthly downloads reproduced the corresponding bulk
vintages. [Daily EFFR coverage](reviews/2026-12-03-spy-cash-rate-coverage.md#every-calendar-day-between-the-monthly-openings)

The historical SIP auction archive supplied an Arca closing trade on
all 251 SPY formation sessions. Only 22 prices matched the daily bar.
The separate trade archive agreed with the closing-trade prices on all
twelve month-end samples and had no official-close messages in those
first-minute windows. Historical official-close coverage remains open.
[SPY close provenance](reviews/2026-12-03-spy-volatility-inputs.md#historical-exchange-close-evidence)

The two public NYSE EOD report samples from October 2019 agreed with
both corresponding Arca closing trades and differed from both raw SIP
daily closes. The October 8 daily close equaled the price of a separate
venue's closing trade. The full NYSE report archive remains unverified.
[NYSE report sample comparison](reviews/2026-12-03-spy-volatility-inputs.md#public-nyse-eod-report-samples)

The public CTA file index lists closing summaries for all 251 fixed SPY
sessions. Both CTA fields matched the Arca auction in all 998 iterations
across the full grid and differed from the raw Alpaca bar on 229 sessions.
The first paired transmission preceded each next-open cutoff, including
every close needed for the twelve monthly openings. The August summary
agreed with the late official-close message. Original local receipt at
the decision cutoff remains open.
[CTA summary and auction rule](reviews/2026-12-03-spy-volatility-inputs.md#cta-closing-summaries-and-the-round-lot-auction-rule)

The historical cutoff audit joins the CTA close, ASX distribution, EFFR
vintage, and Alpaca SIP opening evidence. Each of the twelve windows has
every required close and the prior-day cash benchmark. The first usable
quote in each archived five-second opening window followed the mark on the
SIP event clock. Original local receipt and account credits remain open.
[Joined historical cutoffs](reviews/2026-12-03-spy-volatility-inputs.md#source-clock-evidence-at-the-twelve-historical-openings)

All twelve latest SIP events before the opening mark were two-sided. Their
bid and ask prices matched the first usable event after the mark, and the
displayed sizes changed on eleven dates. Original local receipt and
executable liquidity remain unverified.
[SIP quote-boundary audit](reviews/2026-12-03-spy-volatility-inputs.md#sip-quotes-immediately-before-and-after-the-opening-marks)

The two SPY daily bars and the XLV daily bar that differed from the
public exchange reports all matched the last close-updating trade
under Alpaca's documented conditions. In all three cases that trade
came after the Arca closing trade in the historical SIP event sequence.
[Daily close trace](reviews/2026-12-03-spy-volatility-inputs.md#sip-trade-records-behind-the-sample-differences)

ASX release records place all five SPY distribution notices on the New
York evening before the respective U.S. ex-date. Each notice matched the
archived USD amount and U.S. payable date. The earliest U.S. publication
and the original local receipt times remain unknown.
[Historical distribution release audit](reviews/2026-12-03-spy-volatility-inputs.md#historical-asx-distribution-releases)

## December 4, 2026 SPY accounting feasibility

A synthetic ex-date sale preserved the distribution entitlement. At the
payable-day opening, the recorded receivable and unsettled sale proceeds
could not fund a $25 purchase. The matching dividend receipt funded the
purchase later that morning. The sale proceeds settled on their own date.
[Cash distribution rehearsal](reviews/2026-12-04-spy-distribution-rehearsal.md)

Alpaca documents a lag between an activity booking and its appearance in
the balance endpoint. The synthetic opening now waits for both receipts.
A $20 booking only funded the $101 share when its matching balance
confirmation reached the $81 cash account by the 9:32 cutoff.
[Broker booking and balance confirmation](reviews/2026-12-04-spy-distribution-rehearsal.md#broker-booking-and-balance-confirmation)

The synthetic variable and fixed arms now share a quote cutoff and
settled-cash constraints. An observed distribution receipt changed what
the variable arm could buy. In a separate sale, two different targets
led to the same fill because the available bid showed only two shares.
[Allocation rehearsal](reviews/2026-12-04-spy-allocation-rehearsal.md)

The allocation rehearsal now also replays explicit partial fills and
cancellation receipts. A partly filled buy retained $303 of reserved
cash until the cancellation was visible. A cancelled remainder on a
sale left the completed share sold and its $100 credit pending.
[SPY partial-fill checks](reviews/2026-12-04-spy-allocation-rehearsal.md#partial-fills-and-cancellation-receipts)

A fresh process recovered a committed synthetic partial fill and its
$303 reservation after the writer was killed. A duplicate receipt left
the recovered balances intact, and cancellation released just the open
reservation. [Local restart rehearsal](reviews/2026-12-04-spy-allocation-rehearsal.md#local-restart-rehearsal)

After restart, a matching synthetic account snapshot still blocked the
next decision while three shares remained open. The cancellation made
that snapshot out of date. A fresh, matching snapshot with zero reserved
cash and no open orders cleared the synthetic check.
[Restart reconciliation](reviews/2026-12-04-spy-allocation-rehearsal.md#reconciliation-after-restart)

The settlement review checked twelve published trade dates around bank
holidays. Five settled one day after the date implied by counting XNYS
sessions with the applicable T+1 or T+2 lag. A synthetic cash account
blocked a holiday purchase that needed the still-pending sale proceeds.
[Settlement calendar review](reviews/2026-12-04-equity-settlement-calendar.md)

Two 2026 NSCC notices add four explicit trade-to-settlement pairs. Each
notice groups two trading dates onto one settlement date. The expanded
check found seven early dates when counting exchange sessions alone.
[2026 double settlement dates](reviews/2026-12-04-equity-settlement-calendar.md#2026-double-settlement-days)

A separate restart rehearsal recovered $100 in pending sale proceeds.
The settlement-morning snapshot still showed zero spendable cash.
The afternoon snapshot released the full amount at its recorded receipt.
[Cash confirmation after restart](reviews/2026-12-04-equity-settlement-calendar.md#cash-confirmation-after-restart)

Two read-only observations of the pinned paper account found numeric
non-marginable buying power and no direct settled-cash field. The flat
account had no fill history, so the broker settlement gate remains
unverified. [Broker cash field review](reviews/2026-12-04-equity-settlement-calendar.md#what-the-alpaca-paper-account-exposes)

## December 4, 2026 opening VWAP source feasibility

Historical SIP trade reconstruction matched all twelve sampled SPY and
XLF minute VWAPs at six decimals. Each VWAP used fewer shares than the
reported bar volume. The primary auction price agreed with the first
bar open in one of six symbol-sessions. The recovery candidate now has
a proposed comparison that varies whether the primary auction enters
the eligible-trade VWAP. [Opening VWAP review](reviews/2026-12-04-opening-vwap-definition.md)

The receipt-clock rehearsal preserved the original two-minute window
at its first cutoff and applied corrections and cancellations only
when received. A read-only SPY subscription to delayed SIP succeeded.
The acknowledgement left both revision channels unconfirmed.
[Trade revision review](reviews/2026-12-04-opening-vwap-definition.md#which-version-was-visible-at-the-cutoff)

The December 4 delayed SIP capture matched both separately confirmed
Arca opening prints. The 9:32 a.m. Eastern cutoff had no verified
auction confirmation. The later paginated comparison matched 12,497
opening-window trade records by the capture deadline, including one
SPY trade received after the 9:47 a.m. Eastern cutoff.
[Delayed receipt reconciliation](reviews/2026-12-04-opening-vwap-definition.md#december-4-delayed-observations)

The two-minute VWAP comparison now retains the primary auction identity
through a corrected trade ID. Both definitions were reconstructable
after archival retrieval in six SPY and XLF symbol-sessions.
[Paired auction references](reviews/2026-12-04-opening-vwap-definition.md#paired-references-with-a-confirmed-auction)

The deployed auction request found both previous-day opening records
in the exact first-minute query. Three December 4 observations are
scheduled around the opening cutoff and the delayed window.
[Auction receipt timing](reviews/2026-12-04-opening-vwap-definition.md#independent-auction-receipt-timing)

## December 4, 2026 offline lot evidence

An accepted synthetic ledger sale and later acquisition exercised the
same-instrument wash-sale review. The replacement shares entered the
review at the supplied loss classification's receipt, and both calendar
endpoints passed. The review keeps history coverage separate from an
empty purchase list. [Wash-sale evidence](reviews/2026-12-04-wash-sale-evidence.md)

The batch rehearsal matched reviewed share ranges in disposition and
acquisition order. In the overlapping-range case, two shares allocated
to the earlier sale were unavailable to the later one.
[Overlapping disposition windows](reviews/2026-12-04-wash-sale-evidence.md#overlapping-disposition-windows)

## December 4, 2026 opening VWAP recovery rehearsal

The synthetic comparison applied the same two completed closes to
both auction-inclusive and auction-excluded opening references. The
definition changed which comparison crossed. Both arms remained
unresolved when auction evidence arrived after the reference freeze.
[Synthetic recovery comparison](reviews/2026-12-04-opening-vwap-definition.md#synthetic-vwap-recovery-comparison)

## December 4, 2026 exchange status rehearsal

The synthetic journal blocked an exchange halt until a trading-resumption
receipt arrived. Quotation resumption and a reconnected stream without
fresh status remained blocked. IEX and delayed SIP both acknowledged
the SPY and XLF status subscriptions in a read-only preflight.
[Exchange status rehearsal](reviews/2026-12-04-exchange-status-rehearsal.md)

Nasdaq's three historical RSS responses contained 285 notices. Six
Nasdaq-listed news resumption schedules had separate quote and trade
times. SIP history showed zero quote or trade records in those gaps.
[Scheduled resumption review](reviews/2026-12-04-exchange-status-rehearsal.md#scheduled-resumption-times-and-consolidated-events)

The combined restart rehearsal required both trading resumption and a
matching account snapshot. An open remainder and an otherwise matching
pre-resume snapshot each blocked a decision. A fresh snapshot supplied
the confirmed cash only after both checks passed.
[Combined restart readiness](reviews/2026-12-04-exchange-status-rehearsal.md#restart-readiness-after-a-trading-resumption)

The shutdown rehearsal committed an entry halt and then checked account
evidence. An entry cancellation left one share held. A separate exit
fixture supplied a matching snapshot and a flat-account receipt.
[Shutdown confirmation](reviews/2026-12-04-exchange-status-rehearsal.md#shutdown-and-flat-account-confirmation)

A single synthetic history now covers the partial entry, durable halt,
cancellation and exit. A separate process recovered the held share and
open exit just before the fill receipt, then wrote flat-account
confirmation from a fresh matching snapshot. A late cancellation was
retained while the dependent exit activation was rejected.
[Shutdown restart](reviews/2026-12-04-exchange-status-rehearsal.md#restart-with-entry-and-exit-in-one-journal)

After a restart, the operator status recovered the saved one-share
position and zero open orders. A matching exit snapshot cleared the
flag. A corrupted flat receipt raised it again, with quantities left
unknown. [Operator status](reviews/2026-12-04-exchange-status-rehearsal.md#operator-status-after-restart)

The scheduled shutdown rehearsal now derives its due time from the
exchange close. A fresh process starting after the December 24 early
close kept its actual halt timestamp and left account quantities
unknown while the order journal was unavailable.
[Early-close shutdown](reviews/2026-12-04-exchange-status-rehearsal.md#scheduled-shutdown-on-a-shortened-session)

## December 4, 2026 IEX updated-bar receipt rehearsal

The deployed preflight confirmed `bars` and `updatedBars` on one IEX
connection for XLF and SPY. A synthetic revision arrived after the
cutoff and appeared only in the later report. The December 4 live
stream supplied an XLF close and volume revision for the 14:38 UTC
bar. The revised bar matched the later historical record across
all seven fields. Four more opening captures are scheduled.
[Updated-bar receipt timing](../reports/v1-forward-observer-operations.md#receipt-timing-for-updated-iex-bars)

## December 4, 2026 XLF basket-source check

Added C6 as a future long-only XLF comparison. One pre-open check found
December 2 holdings alongside NAV history through December 3. The
preceding-session holdings requirement failed. A future valuation needs
marks and basis accounting for cash, FX, the money-market position and
the sector futures line as well as the equity holdings.
[XLF basket-source review](reviews/2026-12-04-xlf-basket-source.md)

The same-date published net assets and holdings weights implied about
$0.995 per U.S. dollar of cash. The money-market line had a similar
result. The two lines are compatible with a different denominator
under rounded weights and a $1 unit-value assumption. The published
weight denominator and the dated money-market NAV remain open.
[Weight source check](reviews/2026-12-04-xlf-basket-source.md#can-xlf-holdings-weights-recover-the-money-market-nav)

State Street's balancing-cash file describes a creation-unit deposit.
The readiness fixture accepted a dated fund balance only after local
receipt, while a dated creation-unit record left that input open.
[Creation-unit source check](reviews/2026-12-04-xlf-basket-source.md#creation-unit-files-and-fund-balances)

One preflight IEX request returned all 77 equity symbols from the
retained workbook with one response receipt. All quotes failed
freshness or usability, and the holdings date was too old. The loaded
session observation will measure those conditions at the cutoff.
[Equity quote receipt check](reviews/2026-12-04-xlf-basket-source.md#prospective-equity-quote-receipts)

The combined preflight verified December 3 shares outstanding from the
issuer attempt that supplied the December 2 equity cohort. The final
December 4 cutoff had eligible December 3 holdings and share count,
an indicative GBP/USD quote and 44 qualifying constituent quotes
among 77. The later IEX archive matched 75 exact live books.
[Combined cutoff audit](reviews/2026-12-04-xlf-basket-source.md#observed-december-4-cutoff)

The December 3 equity quote sample found 72 of 76 constituents on SIP
and 38 on IEX in five seconds, and 76 and 75 in the full preceding
minute. The archive leaves original local receipt times and non-equity
inputs unresolved.
[Historical equity coverage](reviews/2026-12-04-xlf-basket-source.md#historical-equity-quote-coverage)

CME maps the workbook's December futures symbol, and the workbook
quantity agrees numerically with the prior filing's contract count
times its multiplier. The comparison leaves the December position and
money-market class mapping open. Published daily FX references lack
the required decision-time quote.
[Non-equity source check](reviews/2026-12-04-xlf-basket-source.md#non-equity-identifiers-and-valuation-units)

A preflight archived one public GBP/USD quote with provider and local
receipt times. Its age at receipt was 1,871.779 ms. The one-shot
December 4 cutoff observation is pending.
[GBP/USD receipt rehearsal](reviews/2026-12-04-xlf-basket-source.md#prospective-gbpusd-quote-observation)

The basket-input rehearsal cleared only after all dated references and
exact quotes were visible. A late futures receipt left the earlier
result fixed. The preflight remained blocked on issuer-date, quote and
non-equity evidence, even though December 3 shares outstanding were
present.
[Exact-contract and basket readiness](reviews/2026-12-04-xlf-basket-source.md#exact-contract-quotes-and-basket-readiness)

A later pre-cutoff issuer response verified the December 3 holdings
and share count. The selector keeps the newest eligible holdings date
when an older workbook is received later. The SEC filing check found
ten October reports and no November entry in the registrant's recent
list. The dated transaction NAV remains open.
[Holdings and filing receipts](reviews/2026-12-04-xlf-basket-source.md#pre-cutoff-holdings-refresh-and-the-money-market-filing-clock)

## December 4, 2026 exact futures quote receipt

CME's sector report confirms the workbook's December futures symbol
crosswalk. The private receipt verifier checks the exact raw symbol,
Databento instrument mapping, book conditions, and local availability
at the cutoff. The fixture passed inside the declared window and failed
at a one-nanosecond breach. The decision-time quote remains unobserved.
[Futures receipt verification](reviews/2026-12-04-xlf-basket-source.md#december-futures-receipt-verification)

The optional read-only recorder archives DBN records and local callback
clocks for one exact subscription. Replay uses the latest book visible
at the cutoff and stops on a stream error or an unusable last update.
The CLI reproduced the expected cutoff from two SDK-encoded synthetic
records. No entitled data collection ran.
[Stream capture and replay](reviews/2026-12-04-xlf-basket-source.md#exact-futures-stream-capture-and-replay)

## December 4, 2026 employment announcement feasibility

C7 proposes testing an extra liquidity check at the regular-session
entry clock on Employment Situation dates. The November 20 full-Friday
reference replayed 7,692 SPY quote updates and 50 XLF updates across
two premarket minutes. The December 4 release-window retrieval is
scheduled; actual BLS receipt timing remains unverified.
[Employment quote-window review](reviews/2026-12-04-employment-quote-window.md)

The first live IEX quote preflight acknowledged SPY and XLF. The
latest REST response held previous-session quotes, and the SIP
equivalent returned a subscription error. A separate IEX stream
observation is loaded for the two minutes around the scheduled release.
[Live IEX receipts](reviews/2026-12-04-employment-quote-window.md#live-iex-receipt-observation)

The BLS public data API and FRED supplied verifiable pre-release
receipts ending in October. The scheduled observations will track
November separately through the two data endpoints. Actual
news-release timing remains unverified.
[Payroll-series receipts](reviews/2026-12-04-employment-quote-window.md#payroll-series-publication-receipts)

The December 4 decision-clock sample qualified both IEX quotes before
10:00 a.m. Eastern. The Michigan and New York Fed target releases
arrived afterward on the local clock. The December 11 quote comparison
still awaits its scheduled observation.
[Regular-session quote receipts](reviews/2026-12-04-employment-quote-window.md#december-4-regular-session-quote-receipt)

The advance calendar check found two other releases scheduled at the
December 4 cutoff and one at the December 11 cutoff. Both observations
can characterize quoting conditions. Isolating the Employment Situation
would require a protocol that accounts for the coincident releases.
[Comparison calendar evidence](reviews/2026-12-04-employment-quote-window.md#other-scheduled-announcements-at-the-entry-cutoff)

The combined cutoff audit reproduced the November 20 historical SIP
reference and both October-only payroll receipts. The scheduled
December 4 and 11 collections were pending at the audit time. Four
read-only follow-up audits are loaded to verify the collected artifacts.
[Cutoff replay evidence](reviews/2026-12-04-employment-quote-window.md#replaying-the-evidence-at-each-cutoff)

The Department of Labor publishes a post-release copy of the BLS
Employment Situation PDF. A live preflight archived its October
edition. The observer records when the catalog link and the PDF
arrived, and the December 4 cutoff audit can replay that route
alongside the two payroll data series.
[DOL publication-copy evidence](reviews/2026-12-04-employment-quote-window.md#department-of-labor-post-release-copy)

The regular-session audit now checks quote coverage separately from
request completion. A verified batch requires both SPY and XLF to have
usable two-sided quotes from the regular session and a response received
by the cutoff. Age is reported without a strategy threshold. The retained
preflight still classified its XLF quote as unusable.
[Regular-entry receipt checks](reviews/2026-12-04-employment-quote-window.md#quote-receipts-at-the-regular-session-decision-clock)

The paired view requires both dated snapshots to verify before
calculating the differences in age and spread. It retains each
snapshot's original receipt hash and reports which date is pending
or incomplete. The two sessions were still pending in the preflight.
[Paired cutoff comparison](reviews/2026-12-04-employment-quote-window.md#pairing-the-two-regular-session-observations)

IEX acknowledged SPY and XLF trading statuses and quotes on the same
preflight connection. Mixed-frame replay tracks which status was
available at each cutoff while preserving the quote counts. Actual
status events are pending for the scheduled market window.
[Same-connection status evidence](reviews/2026-12-04-employment-quote-window.md#trading-status-receipts-on-the-quote-connection)

The market-context view adds public halt notices and the verified
full-opening archive to the release-day report. It preserves the
different clocks for public notices, IEX status at receipt, and the
committed opening prefix. The integrated December 2 check reproduced
the missing-bar cutoff from its original source.
[Market context at the cutoff](reviews/2026-12-04-employment-quote-window.md#market-context-at-the-publication-and-entry-cutoffs)

## December 6, 2026 overnight rollout coverage

The prelaunch Sunday overnight SIP response was empty. Blue Ocean ATS
returned 6,701 SPY updates and two XLF updates in the same window. The
Monday opening SIP request covered both symbols. The December 7
collection is scheduled to check the new overnight coverage and the
regular open using the same windows.
[Overnight quote review](reviews/2026-12-04-overnight-quote-rollout.md)

The daytime check confirmed delayed SIP quote delivery for both
SPY and XLF. All eight captured messages matched the subsequent
historical SIP response over the same timestamps. The Sunday
receiver and Monday archive comparison are loaded.
[Delayed SIP receipt evidence](reviews/2026-12-04-overnight-quote-rollout.md#delayed-sip-receipt-observation)

## December 4, 2026 full-opening abstention audit

The scheduled post-open audit now emits both due checkpoints when the
capture or its verification is unavailable. A scratch archive returned
two missing-capture abstentions. The retained December 2 archive replay
matched all four input hashes and recorded the audit-time availability
of the reconstructed decisions.
[Full-opening abstention audit](../reports/v1-forward-observer-operations.md#full-opening-abstentions-when-evidence-is-missing)

The full-opening probe now saves a live checksum of the raw frame
prefix committed by the model cutoff on the same connection. The cutoff
verifier distinguishes a late receipt, a late disk commit and absent
or invalid checkpoint evidence. The December 4 receipt verified 29
bars for each ETF by 10:00 a.m. Eastern and a complete grid 225 ms
afterward on the local receive clock. Later captures also record
the first disk sync that completes the grid.
[Live cutoff receipt](../reports/v1-forward-observer-operations.md#live-receipt-for-the-committed-opening-grid)

## December 4, 2026 paper market calendar comparison

The Alpaca paper market calendar agreed with the installed NYSE calendar
for 20 of 20 core sessions. The retained current premarket clock agreed
within its request window. Three separately requested projections agreed
at the December 24 halt deadline, early close and December 25 holiday.
The offline shutdown rehearsal remains the source of account-control
evidence.
[Paper market calendar evidence](reviews/2026-12-04-exchange-status-rehearsal.md#comparison-with-alpacas-paper-market-calendar)

## December 4, 2026 public halt notice coverage

The Nasdaq current feed listed 22 notices with halt dates across several
years. There was no SPY or XLF notice in the premarket receipt. Separate
historical exchange views agreed on the published halt and scheduled
resumption times for two NYSE Arca examples. An actual exchange status
receipt is still needed to establish trading eligibility at a cutoff.
[Public halt notice observations](reviews/2026-12-04-exchange-status-rehearsal.md#current-public-halt-notices-and-their-receipt-times)

The full-opening IEX preflight acknowledged statuses alongside the
initial and updated bars. The archive can now distinguish status
received before the 10:00 cutoff from status in the verified committed
prefix. The synthetic reconnect left the new subscription without
confirmed status until it received its own message.
[Opening status receipt evidence](../reports/v1-forward-observer-operations.md#direct-exchange-status-receipts-through-the-opening-cutoff)

## December 4, 2026 failed-breakout feasibility

C2 now has a synthetic rehearsal for an initial breakout, a close
inside the frozen range and a later recovery. A missing middle bar
blocks the path even when the later recovery bar is already visible.
A time-matched comparison would restrict both arms to initial
breakouts known by the same later clock. The retained December 2
IEX audit corroborated that receipt timing can leave even the opening
range incomplete at a scheduled cutoff.
[Failed-breakout source and rehearsal](reviews/2026-12-04-failed-breakout-path.md)

Historical IEX quotes supplied a two-sided book in all 53 sampled
bar gaps. A synthetic boundary test requires an event before the
scheduled minute close and local availability by that close. It
blocks stale, ambiguous and one-sided newest quotes. The quote-based
path still needs registration, full-window data and a receipt-time
coverage check.
[Quote-sampled comparison and rehearsal](reviews/2026-12-04-failed-breakout-path.md#quote-sampled-comparison)

## December 4, 2026 IEX quote ordering and C14 coverage

Alpaca's IEX stream and history agreed on raw sizes at all 26,852
eligible same-time books. History reordered 677 equal-time conflicts.
At one-second cutoffs, a usable latest book appeared much more often
than an unambiguous update path. Accounting for tied sizes between
unchanged bid and ask prices covered 9 of 60 morning SPY seconds and
54 of 60 morning XLF seconds. No afternoon SPY second qualified.
The December 7 opening capture is the next coverage observation.
[Quote path coverage](reviews/2026-12-04-iex-quote-order.md#one-second-quote-paths-at-their-receipt-cutoffs)
