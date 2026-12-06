# Approved historical replay visibility

The visibility audit uses the same approval loader as the frozen
XLF evaluator. It checks the experiment, risk and snapshot manifest
hashes, then verifies normalized data for the approved exploration and
validation splits. Each one-minute record has matching event and bar
start times, an end one minute later, a UTC `available_at` at that end
and a separate New York session date. Its original receipt time remains
unknown. This is the documented historical clock assumption.
[Replay approval](../configs/replay_approval_v1.yaml) · [Frozen replay protocol](phase-2-replay-protocol-draft.md#approval-and-verification)

The audit constructs each session through the replay bar builder. It
checks the visibility prefix at the open and at every minute close.
It also checks the feature input selector one microsecond before and
exactly at the first, fifth, 30th and 60th minute closes and the end
of the session. These checks cover the final minute on shortened days
as well as both daylight-saving offsets. A separate synthetic fixture
passes a delayed bar through the decision loop and observes its inputs.
The first cutoff excludes the late bar. The next cutoff includes it.

| Approved split | Sessions | Bars | Replay clock cutoffs | Feature input checks |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 334 | 129,360 | 129,694 | 3,340 |
| Validation | 83 | 32,370 | 32,453 | 830 |
| Total | 417 | 161,730 | 162,147 | 4,170 |

The exploration snapshot contains five 210-minute sessions. All other
sessions in the two approved snapshots contain 390 minutes. The
historical timestamps establish reproducible minute-by-minute visibility
under the bar-end assumption. The two snapshots include 248 sessions
opening at 13:30 UTC and 169 at 14:30 UTC. Separately measured live
receipt delays are evidence about the collector and its actual cutoff.
[Forward observer operations](v1-forward-observer-operations.md)

`uv run --no-sync python scripts/audit_approved_replay_clock.py` rebuilds
the visibility receipt under `data/quarantine/approved-replay-clock-v1/`.
The same command accepts `exploration` or `validation` to check one
approved split. The combined receipt SHA-256 is
`614624158278285e272228b0ad6082a3c964cd83094dc76aac57d1cc5a693a0e`.
The audit reports data and clock checks without running the strategy
evaluator.

## Checks at the replay entry point

The normal historical loader now checks clock fields before constructing
observations. It rejects an event time that disagrees with the minute start,
an availability timestamp that disagrees with the recorded bar end, and a
populated original receipt time in a snapshot labeled with the historical
bar-end assumption. It also checks UTC timestamp types and the New York
session-date labels. These checks apply to both the single-session replay
loader and the data loader used by the frozen XLF evaluator. The current
entry point is `tradingbuddy.data.approved_replay.load_replay_session`. The
archived XLF attribution study retains its registered loader and file hashes.

The approved replay loader checks the resolved manifest path before opening it.
A synthetic approved-path fixture linked its manifest into a directory
named `holdout`. The replay loader rejected the path before the read hook
ran. Three more synthetic cases confirmed rejection of mismatched minute
labels, a delayed timestamp labeled as bar-end availability, and a populated
original receipt field. Actual approved SPY context data also passed the
single-session entry point on the first and last sessions of each split.
Each of those four sessions exposed zero bars at the open and 390 at the
close. [Phase 1 handoff](phase-1-next-steps.md)

The approved split loader also checks the experiment, risk, and approval
paths before reading any configuration. Fixtures routed each of those
three files through a symlink into a scratch holdout path. Each was
rejected before the first file read. The snapshot manifest and replay
configuration now follow the same holdout boundary at intake.
[Replay access tests](../tests/test_replay_access.py)

### Check the input-only CLI under runtime guards

`uv run --no-sync python -B scripts/audit_phase1_runtime_boundaries.py`
invokes the normal `evaluate_replay.py --verify-inputs` entry point on
each frozen XLF split. The audit guards CPython's file-open, socket,
HTTP and subprocess events and monitors entry to the evaluator's
scoring functions. Socket creation and an ephemeral IPv6 loopback bind
are allowed for Python's IPv6 capability probe. Connections are blocked.

The two runs verified 417 sessions and 161,730 bars. Each opened exactly
its approved manifest and normalized Parquet page under the repository's
data directory. Both manifest hashes matched the frozen approval. The CLI
returned only its input-verification fields, the strategy-start and paper
gates both raised, and the audit recorded zero boundary violations.
The local receipt is `data/quarantine/phase1-runtime-boundaries-v1/evidence.json`
with SHA-256 `447b9659c7d570ed9b88ef42bc50c61277df3344a342ac7de4944c926d53a433`.

[Runtime boundary audit](../scripts/audit_phase1_runtime_boundaries.py) · [Path and side-effect checks](../tests/test_holdout_guard.py)

### Original verifier bindings

A separate scratch probe intercepted a manifest read in the original
snapshot verifier. That helper's root check ran before the open, and the
manifest symlink itself reached the read hook. The probe stopped at the
hook before opening the target. The current approved loader checks that
file path first. The original verifier is bound by the XLF attribution,
monthly trend, and prospective Huber registrations. A correction inside
the original verifier requires a versioned change to those bindings.
[Original verifier](../src/tradingbuddy/data/snapshots.py)
· [Prospective Huber bindings](../research/registrations/huber-account-v1/bindings.json)

### Minute alignment and feed identity

The approved frame loader now rejects a bar even when all four
timestamps agree internally if they miss the exact UTC minute grid.
A complete, hash-verified fixture with one bar shifted by one
nanosecond reproduced the gap and now fails before the frame is
returned. The replay clock also requires a fixed feed and adjustment
for each symbol. Multiple symbols can share a clock with separate
series identities.

The complete approved audit reproduced its existing XLF and SPY
receipt across all 417 sessions and 161,730 paired minutes.
The validation evaluator also passed its input-only check.
[Approved loader](../src/tradingbuddy/data/approved_replay.py) · [Replay clock](../src/buddycore/clock.py)

### Missing values on a complete timestamp grid

A synthetic Parquet page with every expected minute and a nullable
missing volume previously passed the quality report. Pandas preserved
the missing comparison result and the invalid-value counter skipped it.
The quality check now counts missing prices, volume, and adjustment
factors as invalid. A missing quote side also fails quote quality.
The screen leaves a missing closing price and a liquidity estimate
with no observations unresolved.

The approved replay entry point now rejects the nullable-volume
fixture at session validation, before constructing market observations.
The full approved XLF and SPY context audit reproduced the existing
receipt across all 417 sessions and 161,730 minute pairs. A complete
timestamp grid and usable market values are both required.
[Quality checks](../tests/test_quality_screen.py) · [Replay access checks](../tests/test_replay_access.py)

### Historical bar retrieval can only follow completion

A complete synthetic Parquet session previously opened in replay with
a recorded retrieval clock one microsecond before its first bar ended.
The approved loader now requires explicit UTC retrieval timestamps at
or after bar completion and at or before verification. It rejects missing
clocks and preserves nanosecond precision when comparing string values.
Fixtures exercised a one-nanosecond early retrieval, a future retrieval,
a missing clock, a timezone-free value and a non-UTC offset.

This checks when the historical API response was recorded. The separate
bar-end `available_at` remains the assumption used by historical replay.
Original market-time bar receipt remains unknown.
[Replay loader](../src/tradingbuddy/data/approved_replay.py) · [Retrieval chronology tests](../tests/test_replay_access.py)

The paired clock audit reproduced its existing receipt across all 417
approved sessions. The historical IEX/SIP coverage comparison and the
independent SIP recheck also reproduced their retained receipts.

### The approved split requires the full scheduled minute grid

The split loader previously accepted a synthetic shortened session
with its 1:00 p.m. Eastern closing minute missing. The session date
and the snapshot hashes were valid. The loader now checks the declared
record count and applies bar quality checks across the full exchange
calendar before returning the approved inputs.

A complete 210-minute fixture passed. A missing closing minute,
a duplicate replacing that minute, a zero-volume bar and a mismatched
manifest count each failed at the split loader. The per-session replay
checks still apply when the clock is constructed.
[Approved input loader](../src/tradingbuddy/evaluation.py) · [Minute-grid regression tests](../tests/test_replay_access.py)

### Completed bars at feature, stop, and fill boundaries

Synthetic fixtures found that an observation copied with an early
`available_at` could reach the feature helper before its bar ended.
The standalone stop and simulated fill helpers also accepted that
inconsistent timestamp. The feature helper now waits for completion
and rejects the malformed clock if it reaches the completed grid.
The replay runner rejects it before processing the session, and the
stop and fill helpers require bar completion before availability.
An observation whose availability comes after completion still
becomes visible at its recorded availability.

The standalone H1 and H2 entry helper now also requires positive
volume in the latest completed minute, matching the session runner.
The synthetic regression checks exercise both rules with otherwise
valid inputs at the exact cutoff. The approved historical audit
uses each bar's existing bar-end availability assumption. It
reproduced the retained report across 417 sessions and 161,730
paired XLF and SPY minutes, including 324,294 clock cutoffs and
8,340 feature boundary checks across both series.
[Clock and decision tests](../tests/test_minute_replay_protocol.py)

## Binding the bytes used in replay

The approval hashes now cover the exact experiment and risk bytes
parsed by the replay loader. The loader checks the approved manifest
before verifying pages, then checks each normalized page's SHA-256
against that manifest on the bytes it passes to the Parquet reader.
Each registered page can appear once in the loaded series.

A scratch fixture replaced a page after snapshot verification. The
archived attribution loader admitted the replacement in the fixture.
The current approved replay path rejected it before parsing the
replacement. Separate fixtures rejected two directory entries for one
page and a configuration replaced between parsing and approval lookup.
The locally prepared SPY context uses the same byte checks.
[Approved replay loader](../src/tradingbuddy/data/approved_replay.py) · [Regression checks](../tests/test_replay_access.py)

The current loader reads the manifest once and uses its checksum
ledger to verify the snapshot. Each normalized page is also read
once, with the verified bytes passed directly to the Parquet reader.
The loader checks the paths of every registered companion before
reading any page or companion. The regression tests count one
manifest read and one Parquet read, reject a changed companion, and
reject a companion linked into a scratch holdout path before opening
any registered file. The original verifier remains in the archived
attribution path with its registered hashes.
[Replay access tests](../tests/test_replay_access.py)

## Full SPY context clock and paired minute grid

The paired audit loads SPY raw SIP bars through the normal approved
bar loader for the same exploration and validation intervals as XLF.
It checks the SPY snapshot manifest against its local dataset preparation
record, along with the normalized page hash and original source snapshot
ID. The XLF manifest hashes come from the frozen replay approval.
That approval applies to XLF evaluation. The SPY audit covers market
context and checks the historical bar-end assumption.

Every SPY minute must match the corresponding XLF session date, event
time, bar end and availability time. The audit also verifies each SPY
session through the same replay clock and feature-input checkpoints
used for XLF. The tests reject missing or late context rows and reject
a different source snapshot before loading its normalized page.

The grids matched for all 129,360 exploration minutes across 334
sessions and all 32,370 validation minutes across 83 sessions. This
includes the five shortened sessions in exploration and both New York
daylight-saving offsets. SPY passed all 162,147 replay-clock cutoffs and
4,170 feature-input checkpoints. The XLF part of the paired report
reproduced the original receipt exactly.

The replay clock indexes the later of each bar's close and reported
availability. When those times are ordered, each query can take the
visible prefix directly. Shared receipt times retain event order.
A fixture with an early timestamp still waits for the bar close.
On this machine, 20 clock checks of the May 29 validation session
took 0.377 seconds with the index, down from 2.654 seconds. The
full paired audit ran in 87.57 seconds and reproduced the retained
receipt with the SHA-256 recorded below.
[Replay clock](../src/buddycore/clock.py) · [Cutoff boundary tests](../tests/test_clock.py)

The exchange calendar agreed with NYSE's notices across all 435 weekdays
in the two intervals. The notices account for 18 full closures and five
1:00 p.m. Eastern closes. The full closures include January 9, 2025,
which NYSE announced separately for the national day of mourning.
[NYSE annual calendar](https://ir.theice.com/press/news-details/2023/NYSE-Group-Announces-2024-2025-and-2026-Holiday-and-Early-Closings-Calendar/default.aspx) · [January 9 closure notice](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx)

```sh
uv run --no-sync python scripts/audit_approved_replay_clock.py --include-spy-context
```

The paired receipt is stored under
`data/quarantine/approved-replay-clock-v1/both-with-spy-context.json`.
Its SHA-256 is
`cda66aaea2c27d57c234ac8a76fb18137530ccbb59a2fc631682db1bb021412f`.
SPY and XLF remain separate symbol series throughout the check.

### Check every minute and complete input window

The expanded audit checks the replay clock one nanosecond before each
minute close. It checks the feature inputs both one nanosecond before
and exactly at the boundary for every minute, each session-aligned
five-minute window, and the frozen 30-minute opening range in every
session. Before the boundary the window lacks its final bar. At the
boundary the selector exposes the exact source bars in order. The
opening-range length comes from the configuration bound by the replay
approval. The two splits include five shortened sessions per symbol.

| Approved dates | Minutes paired | Pre-close clock checks | One-minute input checks | Five-minute input checks | Opening-range input checks |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 129,360 | 258,720 | 517,440 | 103,488 | 1,336 |
| Validation | 32,370 | 64,740 | 129,480 | 25,896 | 332 |
| Total | 161,730 | 323,460 | 646,920 | 129,384 | 1,668 |

The check counts cover both series. The 417 XLF sessions are approved
for replay and the identical SPY dates provide market context. The
historical records still use bar completion as their availability
clock. Original market receipt times remain unknown. Synthetic regular
and shortened sessions each rejected a bar received one nanosecond
after completion.
[Audit implementation](../scripts/audit_approved_replay_clock.py) · [Boundary fixtures](../tests/test_approved_replay_clock_audit.py)

```sh
uv run --no-sync python scripts/audit_approved_replay_clock.py both --include-spy-context --all-input-boundaries
```

The expanded receipt is stored under
`data/quarantine/approved-replay-clock-v1/both-with-spy-context-all-input-boundaries.json`.
Its SHA-256 is `75e82bfb9820a011abaf410f557fc5297b89e5e2f5326797cc26f4d2bcb949c2`.

## IEX coverage on the approved SIP calendar

The IEX comparison uses raw XLF and SPY bars on the exact approved
exploration and validation dates. It verifies the first 30 minutes
used by H1's opening range, the first 35 minutes needed for H2's
first eligible five-minute window, the scheduled closing minute,
and the full session. A qualifying minute has a valid bar with
positive volume. The paired result requires coverage for both ETFs
on the same feed. [Alpaca historical bar fields](https://docs.alpaca.markets/us/reference/stockbars) · [Coverage audit](../scripts/audit_approved_feed_coverage.py)

| Approved split and feed | Sessions | First 30 | First 35 | Closing minute | Complete session |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration SIP | 334 | 334 | 334 | 334 | 334 |
| Exploration IEX | 334 | 290 | 288 | 332 | 15 |
| Validation SIP | 83 | 83 | 83 | 83 | 83 |
| Validation IEX | 83 | 80 | 80 | 83 | 17 |

Among the 329 full-length exploration sessions, IEX had both first-30
inputs on 288 sessions and both first-35 inputs on 286. Across the
exploration dates, 6,833 regular-session minutes lacked a usable bar
for at least one ETF on IEX. There were 463 such minutes in validation.
These checks describe historical input coverage. Original IEX receipt
times remain unobserved.

Two new IEX exploration snapshots completed on December 4. Validation
reused the two exact provider requests from the existing IEX archive
and checked their bound manifest evidence. The comparison's retained
report SHA-256 is
`f0f9cef7fbb4aae9af6996e7cf339e28ba81ea3bcfe58f373e22157b1aba4d00`.

```sh
uv run --no-sync python scripts/audit_approved_feed_coverage.py
```

### H1 and H2 input coverage through the entry window

The audit checks the frozen XLF rule's minute inputs throughout the
scheduled entry window. Each full session contributes 329 H1 checkpoints
from 10:01 a.m. to 3:29 p.m. and 65 H2 checkpoints from 10:05 a.m. to
3:25 p.m. Eastern. Early-close sessions contribute zero checkpoints.
H1 needs the opening range and its current pair. H2 needs an unbroken
sequence from the open through the current five-minute candle so it can
build session VWAP. Both require positive volume on the last completed
minute. A zero-volume minute still counts as present in the earlier
history. [Session policy](../src/tradingbuddy/strategies/replay.py) ·
[H1 inputs](../src/tradingbuddy/strategies/opening_range.py) ·
[H2 inputs](../src/tradingbuddy/strategies/wick_rejection.py)

The report compares both sets of inputs at the same scheduled H2 times.
It also records the complete H1 grid and separate SPY and paired-feed
diagnostics. The comparison uses the historical bar-end clock. Original
receipt times remain unobserved.

| Split and XLF feed | H1 inputs on own grid | H1 inputs on H2 grid | H2 inputs on H2 grid |
| --- | ---: | ---: | ---: |
| Exploration SIP | 108,241 / 108,241 | 21,385 / 21,385 | 21,385 / 21,385 |
| Exploration IEX | 90,252 / 108,241 | 17,674 / 21,385 | 6,385 / 21,385 |
| Validation SIP | 27,307 / 27,307 | 5,395 / 5,395 | 5,395 / 5,395 |
| Validation IEX | 25,595 / 27,307 | 5,036 / 5,395 | 2,710 / 5,395 |

In IEX exploration, 293 of 329 full sessions had all first 35 XLF
minutes with positive volume. Later gaps still reduced H2's eligible
input checkpoints. For example, October 10, 2025 had the first 35
minutes and met H1's requirements at 63 of the 65 H2 checkpoints. Only
the first checkpoint had all of H2's inputs. When comparing the rules on
IEX, a common observation set would require H2's full history at each
shared cutoff.

```sh
uv run --no-sync python scripts/audit_approved_feed_coverage.py --entry-input-windows
```

The retained `approved-feed-coverage-v1/both-entry-inputs.json` receipt
has SHA-256
`f728157e3e0b79ef20417e055ee2efb075546e153285162f7be0dedf4cffc4c3`.
The original minute-coverage and opening-reference receipts reproduced
byte for byte.

## Trade evidence at missing IEX opening minutes

For each ETF and approved session with an IEX gap in the first 35
minutes, the audit took the first unavailable minute. It queried
historical IEX trades for that exact UTC minute. All 53 sampled
minutes were absent from the original bar snapshots.

| Approved split | Symbol | Sampled minutes | No trades returned | Odd-lot trades only | Other trades present |
| --- | --- | ---: | ---: | ---: | ---: |
| Exploration | XLF | 38 | 9 | 28 | 1 |
| Exploration | SPY | 12 | 0 | 11 | 1 |
| Validation | XLF | 3 | 1 | 2 | 0 |
| Validation | SPY | 0 | 0 | 0 | 0 |
| Total | | 53 | 10 | 41 | 2 |

The 51 minutes with no returned trades or only odd-lot trades are
consistent with Alpaca's published aggregation rules. Odd-lot trades
can contribute volume without setting prices needed to emit a bar.
The historical response documents what the endpoint returned on
December 4, 2026. Original receipt times remain unknown.
[Alpaca aggregation rules](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

The two exceptions were both at 9:30 a.m. Eastern on March 10, 2025.
XLF had 72 trade records, 43 without an odd-lot flag. SPY had 358
records, 75 without that flag. Both included the regular-sale
condition. Exact-minute bar requests returned zero bars.

The archived IEX series were missing all 390 regular-session minutes
for both ETFs that day. Fresh requests for the entire regular session
returned zero IEX bars for either ETF. Requests for the preceding
session returned 390 positive-volume XLF bars and 385 SPY bars.
Requests for the following session returned 390 for each. All six
counts matched the original IEX archive. The separate SIP archive had
all 390 minutes for each ETF on March 10. The cause of the IEX bar
gap remains unresolved. The exchange's HIST page reported that direct
historical packet downloads were unavailable.
[IEX HIST download](https://iextrading.com/trading/market-data/#hist-download)

```sh
uv run --no-sync python scripts/audit_iex_opening_gap_trades.py --recheck-sessions
```

The command reproduces two receipts under
`data/quarantine/approved-feed-coverage-v1/`.

| Receipt | SHA-256 |
| --- | --- |
| `opening-gap-trades.json` | `49beb04572172841473d17bccb5a2c6d781b7018d3aca3f48180e446cbf518a5` |
| `opening-gap-session-rechecks.json` | `cfdeb5735ef733f755f0688e381c39bfee4270f00a5377f00e614bbbd3d07546` |

### Which bar timeframes had the March 10 gap

The same three dates were checked with raw one-minute bars for the
entire Eastern calendar day, regular-session five-minute bars,
and one daily bar per Eastern date. Each feed was requested and
verified independently.
[Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars)

| Date and feed | All-day 1-minute bars, XLF / SPY | Regular 5-minute bars, XLF / SPY | Daily bars, XLF / SPY |
| --- | ---: | ---: | ---: |
| March 7 IEX | 395 / 387 | 78 / 78 | 1 / 1 |
| March 10 IEX | 0 / 0 | 0 / 0 | 1 / 1 |
| March 11 IEX | 390 / 396 | 78 / 78 | 1 / 1 |
| March 7 SIP | 551 / 841 | 78 / 78 | 1 / 1 |
| March 10 SIP | 644 / 925 | 78 / 78 | 1 / 1 |
| March 11 SIP | 596 / 903 | 78 / 78 | 1 / 1 |

All returned bars had positive volume. The whole-day IEX query
reproduced the earlier regular-session minute counts for both
ETFs on all three dates. On March 10 it also returned no minute
bars before the regular open or at and after the close. Both
daily bars were present. Alpaca documents direct trade aggregation
for minute and daily bars, with longer intraday bars derived from
minute aggregates. The evidence narrows the observed discrepancy
to the intraday bar responses. The cause remains unresolved.
[Alpaca aggregation rules](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

```sh
uv run --no-sync python scripts/audit_iex_gap_bar_timeframes.py
```

The retained `opening-gap-bar-timeframe-diagnostic.json` has SHA-256
`b04bc62b72154713d4e4f82da5095833a319fe41d1605686adb4b21c45f58703`.

### The intraday gap across the frozen ETF screen

The same three Eastern dates were checked for SMH, SOXX, XLK, XLF,
XLE, XLV, and SPY. The first six come from the frozen instrument
screen and SPY is its market context. The requests used the same
timeframes and date boundaries as the paired check.
[Frozen instrument screen](../configs/instrument_screen_v0.yaml)

On March 10, all seven symbols had a positive-volume IEX daily bar.
The IEX minute endpoint returned zero bars for all seven across the
entire Eastern date. The regular-session five-minute queries were
also empty. SIP returned all 390 regular minutes and all 78
five-minute bars per symbol. For the adjacent sessions, IEX returned
545 of 546 possible five-minute bars on March 7 and 544 of 546 on
March 11. Every symbol had a daily IEX bar on those dates.

The date-wide gap extends to all surveyed instruments. Its
exchange-wide extent and cause remain open.

```sh
uv run --no-sync python scripts/audit_iex_gap_bar_timeframes.py --instrument-screen
```

The retained `opening-gap-bar-timeframe-screen.json` has SHA-256
`03c4441a0f8b5728cf32ecb5f03e906c082580349b8717ceb80e85e17b11b7b2`.

#### Combined and exact-opening bar requests

A fresh query per feed ran from midnight Eastern on March 7
through the end of March 11. The combined one-minute queries
reproduced all 16,307 minute records from the original separate
daily requests, matching coverage at every bar timestamp and its
positive-volume status. The hourly requests covered the same span.
Each column totals the same seven ETFs, including extended hours.
[Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars) · [Request audit](../scripts/audit_iex_gap_request_shapes.py)

| Session (ET) | IEX minute bars | SIP minute bars | IEX positive-volume hourly bars | SIP positive-volume hourly bars |
| --- | ---: | ---: | ---: | ---: |
| March 7, 2025 | 2,435 | 3,651 | 51 | 103 |
| March 10, 2025 | 0 | 4,012 | 0 | 112 |
| March 11, 2025 | 2,407 | 3,802 | 51 | 105 |

At the March 10 open, the audit requested the same exact minute
three ways. It used UTC, the equivalent Eastern offset, and UTC
with ticker mapping as of the session date. Each variant returned
zero IEX bars and one SIP bar for each of the seven symbols. The
gap persists under the tested request boundaries and ticker mapping.
Its cause and the original times of receipt remain unconfirmed.

```sh
uv run --no-sync python scripts/audit_iex_gap_request_shapes.py
```

The retained `iex-gap-request-shapes-v1/coverage.json` has SHA-256
`1913ad2e241ee9587a008e272d5de1db9c97218a1ffbc4a0b37491021bc557e3`.

### IEX trades reported by both historical feeds during the gap

The trade check used the same seven symbols and only the first
regular-session minute on March 10. It queried Alpaca's IEX and
consolidated SIP trade history separately. The SIP comparison used
only IEX venue code `V`. Each matched record shared the trade ID,
event timestamp, reported price, size, condition codes, and tape.
[Alpaca historical trades](https://docs.alpaca.markets/us/reference/stocktrades-1) · [IEX SIP venue identifier](https://iextrading.com/trading/alerts/2015/030/)

| Symbol | Matching IEX-venue trades | Regular-sale code and no odd-lot code |
| --- | ---: | ---: |
| SMH | 30 | 11 |
| SOXX | 7 | 6 |
| XLK | 26 | 16 |
| XLF | 72 | 43 |
| XLE | 44 | 37 |
| XLV | 23 | 18 |
| SPY | 358 | 75 |
| Total | 560 | 206 |

Both historical feeds returned the same 560 IEX-venue records
for the opening minute. The intraday bar responses contained zero
bars for those seven symbols on the same date. The original
dissemination and local receipt times remain unverified. The cause
of the bar gap remains open.

```sh
uv run --no-sync python scripts/audit_iex_gap_screen_trades.py
```

The retained `opening-gap-screen-trade-reconciliation.json` has SHA-256
`6bb792361e7dbfabd1b92b176840097c2ef3a31f6901f49ff5f607948f08ad31`.

#### Public venue and vendor records for March 10

Cboe Exchange, Inc. reports 7,046,695 IEX trades and 701,360,843
IEX shares on March 10, 2025, from consolidated tape records. All
three tapes contributed trades. The same data reports 5,886,711 IEX
trades on March 7 and 6,142,944 on March 11. These full-day totals
confirm that the exchange traded on the affected date. They provide
no minute-level receipt history for the seven ETFs.
[Cboe historical market volume data](https://www.cboe.com/markets/us/equities/market-statistics/historical-market-volume/)

Tiingo reported degradation on its own IEX REST endpoint from
15:51 to 17:09 UTC, with its WebSocket service operating normally
at the time of the initial notice. That reported window began
2 hours 21 minutes after the 13:30 UTC opening. The opening bar
is absent from Alpaca's later historical response. The Tiingo notice
establishes the scope of its own incident. The cause of Alpaca's
full-day gap remains unconfirmed.
[Tiingo's incident report](https://status.tiingo.com/cm838pp0p000n37oltr8df3e4)

The retained `march-10-iex-public-context-v1/coverage.json` has
SHA-256 `841979aa5ecf134cc6bc8c667fb69a33a4885ad0065bc4abbb582fcea07974ca`.

## Quote coverage in the same IEX bar gaps

The quote audit used the 53 symbol-minutes selected before looking
at quotes. A qualifying timestamp had one distinct IEX top of book,
with positive prices and sizes on both sides and a bid at or below
the ask. Identical books at the same timestamp count once. The audit
excludes timestamps with competing books.
[Alpaca historical quote endpoint](https://docs.alpaca.markets/us/reference/stockquotes-1) · [Quote coverage audit](../scripts/audit_iex_opening_gap_quotes.py)

All 53 minutes had at least one qualifying timestamp, including
every minute with no returned IEX trade and both March 10 opening
minutes. The endpoint returned 92,241 records across the sample,
with 88,603 qualifying timestamps and 1,799 timestamps carrying
competing books. The first qualifying event timestamp was a median
of 25 ms after the minute began and at most 1.367 seconds after it.
The last qualifying event was a median of 83 ms before minute end,
with a maximum gap of 3.844 seconds.

These times measure historical quote events inside the selected
minutes. They leave local receipt times and coverage across an
entire quote-defined opening range unresolved.

```sh
uv run --no-sync python scripts/audit_iex_opening_gap_quotes.py
```

The retained `opening-gap-quotes.json` has SHA-256
`feb2b1c7a02a938d5d6193f50de13eae363a58af1d52f2fc49f1160d7d31d086`.

## Opening quote coverage on the full-session IEX bar gap

The follow-up used the three dates in the full-session bar recheck.
It requested the first 30 regular-session minutes for each symbol.
The New York opening was 14:30 UTC on March 7 and 13:30 UTC on
March 10 and 11. The six responses contained 850,561 quote records.
[Historical quote endpoint](https://docs.alpaca.markets/us/reference/stockquotes-1) · [Opening grid audit](../scripts/audit_iex_gap_session_quote_grid.py)

| Session | Positive-volume IEX bars, XLF / SPY | Opening minutes with a two-sided quote for both | Boundaries with one two-sided book at both latest timestamps |
| --- | ---: | ---: | ---: |
| March 7, 2025 | 390 / 385 | 30 / 30 | 29 / 30 |
| March 10, 2025 | 0 / 0 | 30 / 30 | 29 / 30 |
| March 11, 2025 | 390 / 390 | 30 / 30 | 30 / 30 |

XLF had two books at the latest quote timestamp before 9:31 a.m.
Eastern on March 7 and before 9:59 a.m. on March 10. The two
records on March 7 differed only in ask size. The two on March 10
differed only in bid size. Both ETFs had one two-sided book before
the 10:00 a.m. boundary on all three dates.

On March 10, the oldest latest two-sided quote among the qualifying
boundaries was 384 ms old for XLF and 227 ms old for SPY, measured
from their historical event timestamps. Original receipt times are
unknown. The failure of IEX to return bars for that session remains
unexplained.

```sh
uv run --no-sync python scripts/audit_iex_gap_session_quote_grid.py
```

The retained `opening-gap-quote-boundaries.json` has SHA-256
`22e12650a913dec2a6fc9a120a6cafe4105572ea41be05b3420505d62587e879`.

### IEX minute coverage across Eastern clock changes

The approved exploration and validation calendar contains four changes
to the UTC offset at the Eastern open. The audit takes the exchange
session before each change, the first session with the new offset and
the session after it. It checks Eastern-calendar-day one-minute bars
and daily bars for the same seven frozen screen and context ETFs,
keeping IEX and SIP requests separate. It reuses the three original
March diagnostic dates and retains 36 new date-bounded responses for
the remaining controls.
[Clock-transition audit](../scripts/audit_iex_dst_bar_coverage.py) · [NYSE trading hours](https://www.nyse.com/trade/trading-information) · [Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars)

| First session with new offset | Open UTC | IEX symbols with any minute bars | SIP symbols with all 390 positive-volume regular minutes | IEX symbols with a daily bar |
| --- | --- | ---: | ---: | ---: |
| November 4, 2024 | 14:30 | 7 / 7 | 6 / 7 | 7 / 7 |
| March 10, 2025 | 13:30 | 0 / 7 | 7 / 7 | 7 / 7 |
| November 3, 2025 | 14:30 | 7 / 7 | 7 / 7 | 7 / 7 |
| March 9, 2026 | 13:30 | 7 / 7 | 7 / 7 | 7 / 7 |

All seven symbols had some IEX minute bars on each of the eight
neighboring sessions. XLF and SPY each had the full regular SIP grid
on all twelve dates. SOXX had 387, 377 and 380 positive-volume SIP
minutes on November 1, 4 and 5, 2024, respectively. The March 2026
control had the same shift to a 13:30 UTC open with IEX minute bars
present across the screen. March 10, 2025 is the only full-day IEX
minute gap in the twelve-session comparison. Its cause remains unknown.

```sh
uv run --no-sync python scripts/audit_iex_dst_bar_coverage.py
```

The retained `opening-gap-clock-transition-v1/coverage.json` has
SHA-256 `d43bc3385efbd62b395babe4fe0ede4b248f207b350a0b79d6b694b90c62e1c0`.

#### SOXX's November 2024 SIP minutes

All 26 SOXX gaps were absent bars. A separate Alpaca SIP request for
each affected regular session returned trades in every gap. The audit
applied Alpaca's Tape C minute rules to those trades. Across the 26
minutes, all 1,034 returned records had conditions that allow volume
updates only. All 1,144 minutes with a positive-volume bar had at
least one trade eligible to update prices and volume. Alpaca requires
nonzero OHLCV to publish a bar, so the lack of price-eligible trades
accounts for the 26 gaps in the historical responses.
[Alpaca bar aggregation rules](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated) · [Historical SIP trades](https://docs.alpaca.markets/us/reference/stocktrades-1) · [SOXX audit](../scripts/audit_soxx_sip_minute_gaps.py)

| Session (ET) | Present minutes with a price-eligible trade | Absent minutes with volume-only trades | Trade pages |
| --- | ---: | ---: | ---: |
| November 1, 2024 | 387 | 3 | 5 |
| November 4, 2024 | 377 | 13 | 4 |
| November 5, 2024 | 380 | 10 | 4 |

The comparison retained 13 response pages containing 118,833 trade
records. These historical responses establish which records Alpaca
returned later. Original receipt times remain unverified.

```sh
uv run --no-sync python scripts/audit_soxx_sip_minute_gaps.py
```

The retained `soxx-sip-minute-gaps-v1/coverage.json` has SHA-256
`23a534b8b35d12229807412e2333d6ad3afb8b63938424c0734adc5a1a09583b`.

## Independent SIP retrieval on the approved replay dates

The December 4 recheck requested raw one-minute SIP bars for XLF
and SPY on the exact approved exploration and validation dates.
Each of the four requests began at the first session's open and
ended immediately before the last session's close. The audit
checks the complete pagination chain, rebuilds each normalized
page from the retained response bytes, and compares the
regular-session open, high, low, close, and volume at each exact
UTC minute. XLF uses the frozen approval manifest. The SPY context
uses the bound local preparation record.
[Historical bars endpoint](https://docs.alpaca.markets/us/reference/stockbars) · [SIP recheck audit](../scripts/audit_approved_sip_recheck.py)

| Split | Symbol | Response pages | Paired regular minutes | Missing regular minutes | OHLCV changes |
| --- | --- | ---: | ---: | ---: | ---: |
| Exploration | XLF | 18 | 129,360 | 0 | 0 |
| Exploration | SPY | 28 | 129,360 | 0 | 0 |
| Validation | XLF | 5 | 32,370 | 0 | 0 |
| Validation | SPY | 8 | 32,370 | 0 | 0 |
| Total | | 59 | 323,460 | 0 | 0 |

The responses also contained 254,400 bars outside regular-session
minutes within the requested date spans. The audit retained those
provider pages and excluded those rows from the minute comparison.
The earliest response arrived at 19:31:07.298037 UTC and the
last at 19:32:13.248204 UTC. The comparison establishes agreement
between the two historical copies on those fields. Original market
receipt times remain unknown.

```sh
uv run --no-sync python scripts/audit_approved_sip_recheck.py
```

The private archive is `data/quarantine/approved-sip-recheck-v1/`
under the forward runtime. Its `both.json` receipt records all
four manifests, exact requests, and retrieval bounds. The receipt
SHA-256 is
`28cc8250d71d10107c9a13c9e5f61e1e64f403b2785a9db6763927dc02d7e394`.

## Original source page lineage

Every approved bar's recorded response hash and retrieval time
matched one page in its original collection manifest. The audit
checks each parent snapshot checksum against the approved manifest.
It also verifies that the stored page retrieval time follows the
bar end. These are historical HTTP retrieval times.
[Lineage audit](../scripts/audit_approved_bar_lineage.py)

The original collection requests span beyond the approved dates.
Alpaca orders the single-symbol responses by timestamp. The audit
uses an approved row in the last referenced page to bound the
earlier pages. It verifies every earlier raw page's checksum and
continuation token, then rebuilds the regular-session prices,
volume, and clock fields. The last referenced page for each ETF
stays unopened. The independent SIP recheck covers its approved
minutes.
[Alpaca historical pagination](https://docs.alpaca.markets/us/reference/stockbars)

| Symbol | Bars linked to original page receipts | Earlier original pages verified | Bars rebuilt directly | Boundary bars linked through manifest |
| --- | ---: | ---: | ---: | ---: |
| XLF | 161,730 | 22 | 159,552 | 2,178 |
| SPY | 161,730 | 35 | 159,027 | 2,703 |
| Total | 323,460 | 57 | 318,579 | 4,881 |

```sh
uv run --no-sync python scripts/audit_approved_bar_lineage.py
```

The report is retained as
`data/quarantine/approved-bar-lineage-v1/original-page-receipts.json`
under the forward runtime. Its SHA-256 is
`e3c3af122cfaadac7118ef9a14cb0626d93e16ca6538c65d997a27398c2776b5`.

### Independent response evidence for the boundary bars

The cross-check pairs the 4,881 approved minutes on the original
boundary pages with the date-bounded SIP recheck by UTC minute. It
requires exact OHLCV, session date and bar-clock fields. The original
collection's response hash and recorded retrieval time remain separate
from the later recheck's response hash and receipt time.
[Boundary audit](../scripts/audit_approved_bar_lineage.py)

| Symbol | Validation minutes paired | First UTC minute | Last UTC minute | Recheck pages used |
| --- | ---: | --- | --- | ---: |
| XLF | 2,178 | May 21, 2026 16:12 | May 29, 2026 19:59 | 1 |
| SPY | 2,703 | May 20, 2026 13:57 | May 29, 2026 19:59 | 1 |

The audit reproduced with both original boundary response files and
holdout paths blocked. The 4,881 bars have independent raw response
evidence and original manifest links. Their original boundary response
bodies and the original market receipt times remain unverified.

```sh
uv run --no-sync python scripts/audit_approved_bar_lineage.py --recheck-boundary
```

The private `approved-bar-lineage-v1/boundary-recheck.json` report has
SHA-256 `75d6648820c3a56855e6c57ca0810caeb946c04eec9032150bdd623730d70411`.
