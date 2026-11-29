# Phase 1 quote review and experiment decisions

November 26, 2026

## Why the screen stopped

The final quarantined collection `collection-fb12c74b0623455a8b46786e76f3f423`
recorded 606 candidate/SIP quote-session checks. Crossed quotes occurred in 522
checks (32,570 observations). Every failed SIP quote-session check involved a
cross, and none reported invalid prices, out-of-order timestamps, or rows outside
the regular session. The collector requires every sampled research-feed quote
session to pass. The spread statistic already excludes crossed observations.

I checked every archived response-page checksum for the earliest failing SIP
session for each candidate, all within the provisional exploration period.
These counts come from the original payloads.

| ETF | Session | Pages | Crosses | Crosses 10:00–15:30 ET, end exclusive | Repeated validator keys | Identical vendor rows among repeats |
|---|---|---:|---:|---:|---:|---:|
| SMH | 2024-09-30 | 54 | 21 | 4 | 0 | 0 |
| SOXX | 2024-09-30 | 61 | 6 | 6 | 0 | 0 |
| XLK | 2024-09-30 | 78 | 13 | 13 | 2,128 | 0 |
| XLF | 2024-11-04 | 38 | 5 | 0 | 88 | 0 |
| XLE | 2024-09-30 | 115 | 18 | 15 | 2,559 | 0 |
| XLV | 2024-09-30 | 60 | 25 | 14 | 1,350 | 0 |

The validator's repeated key uses timestamp, bid, ask, and both sizes. Vendor
quote records also carry exchange and condition fields. A repeated key is a
diagnostic count and does not affect the quality verdict. These samples support
keeping those updates distinct and tracing crosses as feed observations.
[Alpaca quote field documentation](https://alpaca.markets/learn/latest-trade-quote)

## Approved quote policy

The user approved a separately versioned quote policy review using the existing archive.
Under the policy, keep the raw snapshots immutable, exclude each
crossed observation from spread inputs, and publish per-session exclusion
counts and denominators for the entire regular session and the screen window.
Require usable quote evidence on every scheduled screen session. Preserve
ordering, session, and invalid-price checks. Exclusion-rate and contiguous-gap
limits remain unresolved. The review used usable evidence per scheduled session
as the approved screen-window requirement.
Historical quotes remain spread evidence because the archive cannot establish
when they would have been visible to a replay decision.

### Quote observation policy v1 results

The read-only rerun recomputed exploration-window counts from the normalized
SIP data and reconciled them to the final collection report's spread inputs.
Full regular-session counts outside exploration come from the final report.
The existing median spread already excluded crossed quotes, so the rerun reused
it. All 67 scheduled exploration sessions per ETF contained usable quotes.

| ETF | Exploration-window quotes | Crossed quotes excluded | Screen outcome |
|---|---:|---:|---|
| SMH | 32,876,335 | 493 | Over share-price cap |
| SOXX | 40,893,049 | 313 | Over share-price cap |
| XLK | 81,914,057 | 5,116 | Listing and structure evidence pending |
| XLF | 29,212,667 | 561 | Listing and structure evidence pending |
| XLE | 44,942,741 | 1,114 | Listing and structure evidence pending |
| XLV | 53,065,906 | 1,580 | Listing and structure evidence pending |

All six passed the revised data-quality and sample-completeness checks.
The frozen screen returned `incomplete_evidence`, with no proposed symbol.
The review script and per-session counts are saved locally alongside the
original collection report as `quote-observation-v1-review.py` and
`quote-observation-v1-review.json`. The latter records the original report's
SHA-256 and the screen config hash. This review applied the policy to this
archive only. The production collector still uses its original quote validator.

Listing continuity and pending structural changes remain open. The existing
issuer review records dated observations and documented changes. Exchange event
history and current issuer or exchange evidence are still needed to close
those checks, especially for the four NYSE Arca candidates under the price cap.
[Issuer review](phase-1-listing-review.md)
[NYSE historical corporate-action data](https://beta.nyse.com/market-data/corporate-actions/market-event-feed)

The January 2026 prospectus and October 2026 distribution agreement corroborate
the venue for the four funds. These dated snapshots leave interval continuity
and pending notices open. The NYSE Market Event Feed offers historical event
data. An exchange event export covering the collection window plus a current
notice check, or equivalent issuer confirmation, would let the review proceed.
[January prospectus](https://www.sec.gov/Archives/edgar/data/1064641/000119312526027312/d15107d485bpos.htm)
[October distribution agreement](https://www.sec.gov/Archives/edgar/data/1064641/000119312526419006/d60763dex99e3.htm)

## Decisions to prepare before Phase 2

| Area | Draft for review |
|---|---|
| H1 opening-range breakout | Use the planned 30-minute range and completed one-minute crossing. Review a filter-free primary version for simplicity, which requires explicit approval because the original hypothesis includes volume and market filters. Compare an opening-range-level stop with a signal-bar-low stop on operational grounds. Fix one holding horizon within the planned 15–30 minutes before replay. |
| H2 wick rejection | Compare the completed five-minute candle with a fixed percentile of prior complete same-session candles, excluding the candidate candle. Reject until the configured lookback is available. Retain the existing wick and VWAP rules. Percentile, lookback, stop offset, and holding horizon require explicit decisions. |
| Sessions and exits | Draft policy to skip early-close sessions consistently across strategies and controls. Cancel expired entries. For an open position with missing exit data, keep the position unresolved, halt new entries, and record the failure. Define stop/horizon precedence and favor the adverse interpretation when bar ordering is ambiguous. |
| Fills and costs | Draft a conservative bar-only primary replay with fills on a subsequent eligible observation. Use sampled spread as a cost input, plus the configured 0/2/5/10 bps per-side slippage sensitivity grid. Freeze the exact fill price and timing formula and the fee and infrastructure assumptions before evaluation. |
| Controls | Keep cash, time-matched random entry, and buy-and-hold over the same declared window. Set one seed before the first run. Match random entry eligibility and sizing, exits, and costs to each hypothesis. Keep buy-and-hold's exposure and exit convention explicit. |
| Profit stop | Adopt the plan's primary policy with the profit stop explicitly disabled and the registered +1% variant that stops new entries. |
| Operational risk | Resolve quote age, spread, heartbeat, order limits, and liquidation behavior. Define which runtime controls apply in a bar-only replay before approving configuration. |

All drafts require review. The initial Phase 2 deliverable remains an offline
deterministic baseline after separate approval, with an approved instrument,
approved data splits, and a frozen protocol. No model or strategy was run
during this review. No holdout files were accessed.
