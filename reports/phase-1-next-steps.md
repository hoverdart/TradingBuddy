# Phase 1 review and handoff

Prepared November 5, 2026. Updated December 4 after the screen and
dataset handoff audit. The [issuer evidence review](phase-1-listing-review.md#november-26-2026-public-record-review)
records the candidate screen and date proposal.

## Current status

The user approved XLF for frozen offline replay on exploration and validation.
The [approval file](../configs/replay_approval_v1.yaml) binds both local XLF
snapshot manifests and both v0 configuration files by SHA-256. The
[offline protocol](phase-2-replay-protocol-draft.md#approval-and-verification)
records the approved scope and evaluator. The holdout stays isolated from
ordinary replay.

The full approved-clock audit verifies 417 XLF sessions and 161,730
bars. The expanded check covers every one-minute input, every
session-aligned five-minute window, and each frozen 30-minute opening
range on the matched XLF and SPY dates under the historical clock
assumption. [Approved replay visibility](phase-1-approved-replay-clock.md#check-every-minute-and-complete-input-window)

The replay loader itself now applies the historical timestamp checks before
constructing observations. This loader also rejects a manifest
symlink into holdout before reading the manifest. The same loader is used
for the full SPY market-context audit, which checks the minute and
availability grids against XLF.
[Replay entry-point checks](phase-1-approved-replay-clock.md#checks-at-the-replay-entry-point)

The approved replay path hashes the exact config and Parquet bytes it
parses. It binds the snapshot manifest before checking pages and
rejects duplicate directory entries for a single page. Both approved
XLF splits and the corresponding SPY context loaded with all 161,730
minute and availability rows paired.
[Replay byte binding](phase-1-approved-replay-clock.md#binding-the-bytes-used-in-replay)

The historical IEX comparison used the frozen SIP dates. The first
35 minutes were complete for both ETFs on 288 of 334 exploration
sessions and 80 of 83 validation sessions. The full-session counts
were 15 and 17 respectively. This is coverage evidence for porting
the opening inputs to IEX.
[Paired historical feed coverage](phase-1-approved-replay-clock.md#iex-coverage-on-the-approved-sip-calendar)

The first IEX opening gap per affected ETF and session was consistent
with absent or exclusively odd-lot trade records in 51 of 53 cases.
The remaining two were the same March 10, 2025, opening minute.
Fresh full-session requests reproduced the absence of IEX bars for
both ETFs on that date despite regular-sale records at the open.
[Missing opening minutes](phase-1-approved-replay-clock.md#trade-evidence-at-missing-iex-opening-minutes)

The March 10 IEX gap extended across the entire Eastern calendar day
at one-minute resolution and across all 78 regular-session five-minute
slots. Both daily bars were present. SIP returned the full regular
five-minute grid for both ETFs. Intraday readiness depends on
coverage at the requested interval.
[Bar timeframe comparison](phase-1-approved-replay-clock.md#which-bar-timeframes-had-the-march-10-gap)

The same intraday absence occurred in all six frozen screen ETFs
and SPY on March 10. Daily IEX bars were present for all seven, and
the separate SIP queries supplied the complete regular intraday
grids. The diagnostic binds the original screen and comparison dates.
[Frozen screen timeframe comparison](phase-1-approved-replay-clock.md#the-intraday-gap-across-the-frozen-etf-screen)

The March 10, 2025 gap was the only full-day absence of IEX
minute bars across the twelve sessions around all four Eastern
clock changes. The March 2026 shift to the same UTC opening time
returned IEX minutes for all seven symbols.
[Clock-transition review](phase-1-approved-replay-clock.md#iex-minute-coverage-across-eastern-clock-changes)

The separately archived IEX and SIP trade responses matched all
560 IEX-venue trades in the opening minute across the seven symbols.
Each symbol had records carrying the regular-sale code without an
odd-lot code.
[Same-venue opening trade comparison](phase-1-approved-replay-clock.md#iex-trades-reported-by-both-historical-feeds-during-the-gap)

March 10 IEX history contained two-sided books for both ETFs in
every one of the first 30 minutes. The latest XLF timestamp carried
two bid sizes at the 9:59 a.m. boundary. The March 7 comparison had
an ask-size disagreement at 9:31 a.m. Both dates had a qualifying
book for each ETF at 10:00 a.m. These are historical event-clock
observations.
[Opening quote boundary coverage](phase-1-approved-replay-clock.md#opening-quote-coverage-on-the-full-session-iex-bar-gap)

The November 30 session supplies context for the registered Huber account
observation. Decision eligibility and active-interval quote collection began
December 1. The December 3 scheduled receipt verified all four due sessions,
including eight XLF and SPY raw SIP minute-bar snapshots, 12 scheduled XLF
quote windows and three active-interval archives.
[Observer runbook](v1-forward-observer-operations.md#same-day-collection-retry)

The December 4 deployed recovery check reconciled all 3,900 archived
XLF and SPY minute bars with their original responses. Its independent
bar quality check covers prices, volume, page receipts and pagination
alongside the registered minute grid.
[Forward minute-bar integrity](v1-forward-observer-operations.md#forward-minute-bars-checked-against-original-responses)

Both Alpaca calendar endpoints matched NYSE trading hours across all
417 approved sessions. Published settlement dates differed from the
next trading session on five exploration dates. The dated evidence is
retained separately from the trading calendar.
[Approved trading and settlement dates](../research/reviews/2026-12-04-equity-settlement-calendar.md#trading-and-settlement-on-the-approved-dates)

## November 26 dataset preparation

The user approved the collection report, XLF, and the three coverage-based
splits recorded in the [listing review](phase-1-listing-review.md). Raw,
regular-session SIP minute bars for XLF and SPY were prepared locally.
Each symbol has 129,360 exploration rows, 32,370 validation rows, and 32,760
holdout rows. The derived snapshots record parent snapshot checksums and
preserve the original bar-end availability timestamps.

Exploration and validation are under `data/approved/`. The replay loader
verified the first session of each symbol and split, including zero visible
bars at the open and one visible bar at the first minute close. The holdout
is under `data/holdout/`. Published holdout coverage checks found zero
missing minutes for each symbol, and the general loaders rejected the path.
The initial staging pass ran bar validation on the full quarantined source
partition, including dates designated for holdout. The preparation script now
uses coverage only for that partition. No strategy was evaluated.

The per-snapshot checksums and provenance are recorded in
`data/approved/dataset-preparation-v1.json`. The archived quote review is
spread evidence. Only raw SIP bars were promoted for replay.

## Reproducing the Phase 1 handoff

The handoff audit starts with the local dataset-preparation receipt,
finds the screen proposal by its hash, and verifies the linked collection
and quote-review receipts. It then reruns the mechanical screen from the
retained inputs and the recorded listings decision. The original
collection calendar matched all 501 sessions in the installed NYSE
schedule. Rebuilding the coverage-based split reproduced the bounds
in the frozen configuration.

| Phase 1 evidence | Verified result |
| --- | --- |
| Instrument screen | XLF, XLV, XLK and XLE passed in that order. XLF matched the frozen universe, and its full-precision spread matched the replay approval. |
| Date splits | 334 exploration sessions, 83 validation sessions and 84 holdout sessions. The holdout count comes from the calendar. |
| Prepared replay bars | All four prepared XLF and SPY manifests and their normalized pages verified. Each retained the link to its original raw SIP collection manifest. The two symbols matched on all 129,360 exploration minutes and 32,370 validation minutes. |
| Replay and holdout gates | The expanded replay audit verified 323,460 pre-close clock cutoffs and 777,972 input-boundary checks across both symbols. The holdout guard fixtures reject prohibited paths before opening them. Original historical delivery times remain unknown. |

The archive audit reads collection metadata, the exchange calendar and
approved bars. The frozen approval covers XLF exploration and validation.
SPY is a locally prepared context series. The page-lineage audit rebuilt
318,579 approved bars directly from 57 original pages. The remaining
4,881 bars link to their original page receipts and match independent
SIP response bytes on the exact approved validation minutes. The audit
verified that mapping with the original boundary pages and holdout
paths blocked.
[Original page lineage](phase-1-approved-replay-clock.md#original-source-page-lineage) ·
[Replay clock checks](phase-1-approved-replay-clock.md) ·
[Holdout guard fixtures](../tests/test_holdout_guard.py)

```sh
uv run --no-sync python scripts/audit_phase1_handoff.py
uv run --no-sync python scripts/audit_approved_replay_clock.py both --include-spy-context
```

The evaluator can also verify its own inputs through session assembly.
This mode prints the approved configuration and snapshot checksums,
the historical availability assumption and the count of sessions by
minute length. It ends before the scenario matrix. On December 5,
exploration verified 129,360 XLF SIP bars across 329 full sessions
and five 210-minute sessions. Validation verified 32,370 bars
across 83 full sessions.
[Replay evaluator](../scripts/evaluate_replay.py)

```sh
uv run --no-sync python scripts/evaluate_replay.py exploration --verify-inputs
uv run --no-sync python scripts/evaluate_replay.py validation --verify-inputs
```

The private `phase1-handoff-v1/evidence.json` receipt has SHA-256
`faf685c2f25625c1ac79392f408e1eef94f40262819d2c1d91230987c2516e13`.

## Cash distributions on approved dates

The December 5 UTC audit matched State Street's distribution history
to Alpaca's cash-dividend records for XLF and SPY. It used the frozen
exploration and validation dates, assigning each record to a split by
its ex-date. The Alpaca request used the same overall date bounds for
its processing-date query and retained incomplete records for review.
State Street and Alpaca agreed on the record date, payable date and
exact per-share amount for all twelve matched distributions. Each fund
had five matches in exploration and one in validation. One additional
SPY record was processed inside the query window, with a September 20,
2024 ex-date before the exploration start.
[State Street dividend history](https://www.ssga.com/us/en/individual/resources/documents/etf-dividend-distributions) · [Alpaca corporate actions](https://docs.alpaca.markets/us/reference/corporateactions-1)

Alpaca's processing date equaled the payable date for every matched
record. That was 2–3 calendar days after the ex-date for XLF and
40–42 days afterward for SPY. The vendor and issuer histories confirm
the payment terms. Original publication times and account credit times
remain unobserved. A bounded processing-date query may omit records
processed outside the requested dates.

The report became available at the last archive receipt,
`2026-12-05T03:26:07.781621Z`. The replay withheld it one microsecond
earlier. The retained private `approved-distribution-reconciliation-v1`
report has SHA-256
`55d19fa13c9bdb51ed30ff131267cdfecf507731a33823dbd5faceaa88b11d03`.
[Distribution reconciliation audit](../scripts/audit_approved_distributions.py)

```sh
uv run --no-sync python scripts/audit_approved_distributions.py --retain
```

## Raw and adjusted SIP bars on approved dates

The December 5 UTC collection archived raw, split-only,
dividend-only and all-adjusted one-minute SIP bars for XLF and SPY
on the exact approved exploration and validation dates. The audit
rebuilt each normalized page from its original response and checked
the full pagination chain. Fresh raw OHLCV matched the approved
snapshot on all 323,460 regular-session symbol-minutes. Split-only
OHLCV also matched the fresh raw data throughout. Both dividend-only
and all-adjusted modes changed prices in every paired minute and
preserved volume. All adjustment modes had the same minute grid.
[Alpaca historical adjustments](https://docs.alpaca.markets/us/reference/stockbars) · [SIP adjustment audit](../scripts/audit_approved_sip_adjustments.py)

The audit divides adjusted close by raw close at the same timestamp.
Each of the twelve reconciled ex-dates separates two non-overlapping
ranges of session median dividend-adjustment factors. On May 29,
the final validation session, the median factors were approximately
`0.9929421` for XLF and `0.9949614` for SPY. Those factors describe
the December retrieval. Original adjustment publication times remain
unobserved.

Alpaca specifies `asof` as an entity-mapping date. A separate May 29
control requested dividend-adjusted bars with `asof=2026-05-29` and
with mapping skipped. All 390 regular-session OHLCV bars per fund
agreed across the two requests. The approved replay uses raw bars.
[Alpaca `asof` documentation](https://docs.alpaca.markets/us/v1.4.2/reference/stockbars)

The last corpus page arrived at `2026-12-05T03:35:39.024813Z`.
The retained `approved-sip-adjustment-audit-v1/report.json` has
SHA-256 `8b27beb868afc53a048864e5870c2fa3d21b67c9c4bf44a357b596565604ef3d`.

```sh
uv run --no-sync python scripts/audit_approved_sip_adjustments.py
```

## November 21 candidate approval

On November 21, 2026, the user approved SMH, SOXX, XLK, XLF, XLE, and XLV
as candidates and deferred freezing the test rules. The collection uses the
existing instrument screen. The collection review included listing evidence,
the screen result, and the coverage-based date proposal.

The local collection monitor recorded progress in `local-collection-monitor.log`
and was configured to write `local-collection-completion.json` after checking
the final reports against the requested bar, quote, and corporate-action snapshots.

## Pre-freeze review checklist

Run `uv run python scripts/review_config.py` for a read-only inventory of null,
placeholder, and unfrozen configuration fields. It reads tracked configuration
only. It does not inspect data, credentials, or model-training content, and is
not a complete policy validator. Keep unknown values unresolved.

The following decisions were required before freezing the offline replay protocol.

| Decision | Required specification |
|---|---|
| H1 | Exact volume and market filters (or explicit omission), holding horizon, stop and exit precedence |
| H2 | Minimum range percentile, causal lookback and warmup, wick stop offset, holding horizon |
| Session handling | Early-close entry/flatten policy; behavior if the required exit observation is missing |
| Costs and fills | Fee assumptions, infrastructure-cost treatment, latency, conservative next-observation fill rules and within-bar ambiguity |
| Controls | Fixed random seed, time matching, identical sizing/exits/costs, and treatment of ineligible entries |
| Risk operations | Quote-age/spread limits, heartbeat timeout, order count/rate, liquidation behavior |
| Profit-stop policy | Explicit primary policy and separately registered variant; null is not an implicit selection |

The committed instrument-screen thresholds are already fixed. Do not alter them
to obtain a passing candidate. A decision to omit an optional filter or cost must
be explicit, justified, and represented in the eventual protocol.

## Review checklist for future collections

1. Confirm a final `collection_report.json` and Markdown report exist. An
   `attempt-*.json` report with status `incomplete` is not collection completion.
2. Review the requested interval, code/config provenance, feed entitlement
   limitations, all required snapshots and integrity checks. Sample SIP access
   does not establish full-history, real-time, or quote entitlement.
3. Review regular-session coverage, missing minutes, zero-volume bars, quote
   failures, adjustment reconciliation, and corporate-action completeness.
   Structural quality passing does not mean every session is decision-ready.
4. Refresh dated issuer evidence for every candidate. Evidence must cover the
   original requested interval and satisfy the collector's check-date requirement.
   The issuer review records leads and known events. An interrupted run can accept
   refreshed evidence on resume. A completed run needs a separate reviewed
   screening addendum that cites its verified snapshots and updated evidence.
5. Review the full screen, including unknown competitors, before approving any
   proposed symbol. Review the coverage-based chronological date proposal before
   approving any splits. Do not select using performance.
6. Obtain explicit user approval of the collection report and selections before
   freezing configuration or preparing approved datasets. No automatic promotion
   command currently exists; snapshot layout, checksums, and split isolation need
   a reviewed implementation. Merely renaming a directory is not approval.

The resume command retains its original calendar window; it does not update the
end date to today. A new collection is a separate immutable run.

## Phase 2 handoff

The frozen XLF replay includes a settled-cash ledger, conservative fill
simulation, deterministic risk checks, causal H1/H2 predicates, registered
controls, and reproducible reports. The approval covers only exploration and
validation under the frozen protocol. Any later final holdout evaluation
requires a separately reviewed access path and the validation report committed
first.

No model training is part of this handoff. First establish mechanical baselines.
For later FinanceBuddy work, establish prompt/tool baselines and an adjudicated
error taxonomy before considering fine-tuning. Research-library records remain
unapproved for model training and experiment use.

## Boundaries

Keep `live_enabled: false` and paper submission as a raising stub. Do not compute
returns, P&L, backtests, signal hit rates, or indicator performance in Phases 0–1.
Never interpolate missing bars or blend feeds. Keep datasets and secrets ignored.
