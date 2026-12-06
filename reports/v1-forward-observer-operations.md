# Forward observer operations

The macOS LaunchAgent is loaded in the current user's GUI domain. It
runs at 2 p.m. local time and on login. It uses a private deployment at
`~/Library/Application Support/TradingBuddy-forward`. That directory is the
authoritative location for this job's forward snapshots, logs, and eventual
final replay. The deployment uses the frozen observer, registered
artifacts, and locked environment. The launch uses relative arguments
within its working directory because uv split the original absolute
environment-file path at the space in Application Support.

The runtime directory is mode 0700 and its environment file is mode
0600. The deployment includes the two registered historical snapshot
directories needed to validate the November 27 feature context. It
contains no original holdout. Avoid running a second collector in the
checkout, since that would create a separate forward archive.

On November 28 the actual background job exited 0 after verifying the
registered hashes and reporting that it was waiting for the first
completed November 30 session. No forward archive was created at startup.
The first real collection and provider response are still unverified.
Check subsequent runs with:

```sh
launchctl print "gui/$(id -u)/org.tradingbuddy.opening-structure-observer"
tail -n 30 "$HOME/Library/Application Support/TradingBuddy-forward"/observer.*.log
```

The observer checks all eligible sessions on every invocation, so a
subsequent run can acquire missed sessions. Its frozen 126-session
evaluation and gates are unchanged.

## Historical provider check

The deployed environment authenticated to Alpaca and acquired raw SIP
minute snapshots for the already examined November 27 session. Both
XLF and SPY returned 210 unique regular-session bars, matching the
shortened session. Snapshot checksum and request provenance checks
passed for both instruments. Temporary snapshots were removed after
the check. The November 30 collection remains the first scheduled
forward session.

## Recovery drill

An isolated two-session fixture used examined November 4–5 data and the
deployed Python environment. It interrupted the provider after both XLF
snapshots were recorded and before the first SPY snapshot completed.
The next invocation preserved both XLF snapshot markers, collected both
missing SPY snapshots, and produced the final fixture replay with all
four expected snapshot links. The failed attempt remained marked
incomplete and was excluded from replay. The fixture also rejected a
tampered runtime binding before collection. The drill used an injected
provider and did not write to the scheduled archive.

Reproduce from the checkout with
`uv run --no-sync python data/v1-opening-structure-prospective/recovery_smoke.py`.

## Evaluation boundary drill

Fourteen synthetic checks exercised the registered observer's own
decision gate under the deployed Python environment, seven for each
arm. They covered the 19/20 trade boundary, unavailable control
benchmark, zero net, tied net per trade, unresolved exit, drawdown halt,
and a passing case. The frozen completed-session expression included
all 126 sessions exactly 20 minutes after the June 1 close and included
125 immediately before that boundary. No market data was used.

Reproduce with
`uv run --no-sync python data/v1-opening-structure-prospective/gate_smoke.py`.

## Signed-volume challenger

The separate signed-volume evaluator is deployed. It waits for all
126 sessions and the primary final replay, then reconciles the archive
and controls before writing its own result. The deployed pre-start
invocation exited cleanly, and a one-session archival fixture reproduced
the expected trade, snapshot checksums and controls.

A separate LaunchAgent checks at 3 p.m. local time and on login. It
waits for the primary final result, runs the challenger, and leaves a
completed challenger result in place. The first background invocation
exited 0 while waiting. An isolated wrapper fixture exercised all three
states without writing to the deployed archive. See the job and logs with:

```sh
launchctl print "gui/$(id -u)/org.tradingbuddy.signed-volume-evaluator"
tail -n 30 "$HOME/Library/Application Support/TradingBuddy-forward"/signed-volume.*.log
```

## Pre-window verification

On November 28, the phase-0 checkout passed Ruff lint and format checks
and all 87 repository tests under Python 3.12.13. The signed-volume
comparison fixture, interrupted-collection fixture, and evaluator
boundary drill passed separately. Both private deployment entry points
verified their frozen registrations and exited cleanly in the pre-start
state. This checks runtime readiness and isolated recovery. The first
scheduled live provider collection for the forward window is pending.

## Atomic publication before the forward window

The old JSON writer created the final filename before serialization
finished. An interrupted write could therefore block automatic
replay or leave a partial snapshot marker. The writer now serializes
to a temporary file in the destination directory, flushes it, and
publishes the completed file without overwriting an existing result.
The deployment bindings were updated before collection to reflect the
writer-only change. Previous bindings and writer are preserved under
`registration-before-atomic-publication/` in the private deployment.

Both deployed entry points verified the updated hashes. The full
suite passed 88 tests, including a regression covering failed JSON
serialization and attempted overwrite. Both archival recovery fixtures
also passed again.

A separate process interruption drill in the deployed runtime killed
the writer after it flushed a partial temporary file. The final path
remained absent, and a fresh invocation published valid JSON despite
the orphan temporary file. The scratch directory was removed after
the drill. Both loaded LaunchAgents also ran again after the upgrade,
exited 0 with empty error logs, and remained in the pre-start state.

## Coverage during the window

From the repository checkout, run:

```sh
uv run --no-sync python scripts/check_forward_health.py
```

The command uses the private deployment by default and reports the latest
exchange session due at least 20 minutes after close. It runs the existing bar
and calendar quote verifiers, checks active-interval manifests and archived
quote page hashes, and reports launchd status for the bar, calendar quote,
active-interval, and coverage jobs. For each active interval, it checks the
archived page sizes and that the final page closes pagination. Every quote
timestamp must have an explicit timezone, fall within the request bounds,
and be in nondecreasing order across the archive. Active intervals start
after the warmup session and are due only on full sessions. A valid byte-cap
marker or a complete response with zero quotes is reported as an exclusion.
Missing or invalid archives and scheduler failures produce a nonzero exit.
For the daily check, run after the 3:30 p.m. Pacific coverage job.
Use `--root PATH --archive-only` for a scratch or copied archive.

On November 30, the scheduled coverage job and an independent check both
verified 2/2 due bar snapshots and 3/3 due quote windows. The four reported
LaunchAgents last exited 0. The active-interval archive was 0/0 due.

Use `scripts/check_forward_coverage.py --include-quotes` for the narrower check
used by the scheduler. It verifies snapshot hashes and request provenance,
then matches regular bar timestamps and session dates to the exchange calendar.

The real deployment reported 0 of 0 due before the window opened.
An isolated fixture verified the close buffer, a 389-of-390 bar
count, two complete snapshots, and a missing marker.

A Parquet fixture with 390 rows and one duplicate replacing a missing
minute was rejected. The same fixture passed after restoring the
missing minute.

On December 1 a scratch pull for the November 30 warm-up session's
10:01–10:30 a.m. Eastern interval returned 53,338 XLF SIP quotes
across six pages. The verifier accepted the exact response. It rejected
a copy with the last page removed and a newly calculated checksum,
because the preceding page still advertised a continuation. The raw
response and drill receipt are in `data/quarantine/alpaca-readiness/`
inside the private deployment. [Alpaca historical quotes API](https://docs.alpaca.markets/us/reference/stockquotes-1)

### Forward minute bars checked against original responses

The recovery checker now runs the registered minute-grid check and then
rebuilds each bar page from the original provider response. It verifies
prices, volume and clock fields against the normalized page, checks
pagination and receipt order, and applies the regular-session bar quality
rules. Test snapshots with a rehashed volume change or an invalid OHLC
row passed the minute grid and failed the recovery check.

A manual launch of the deployed recovery job at 8:50 p.m. Eastern on
December 4 verified all 3,900 XLF and SPY bars across 10 due snapshots.
It also verified all 15 quote windows and four active intervals and
exited 0 after the initial check. The archived rows carry both the
assumed bar-end availability and the actual later retrieval time. All
22 Huber registration hashes verified in the checkout and deployment.
The recovery receipt has SHA-256
`8235839c6fdbee92203c09232dc01f27cb204a40bcb55b82f5015facd2440157`.
[Recovery checker](../scripts/check_forward_health.py) · [Bar integrity tests](../tests/test_forward_health.py)

### Registered Huber input coverage before evaluation

The input audit reuses the original-response verifier and checks
positive volume and assumed availability at bar completion. It
checks the first 30 minutes of both symbols and the immediately
preceding session's close for every registered decision date.
Warm-up and shortened sessions provide context. The audit reports
full-session unusable minutes separately from decision inputs and
withholds a snapshot before its final HTTP page receipt.

Through December 4, the five due sessions supplied 3,900 verified
one-minute bars across ten snapshots. All four decision dates had the
required prior closes and all 240 opening symbol-minutes under the
historical bar-end assumption. No verified bar had zero volume or
arrived late under that assumption. The eight decision-day snapshots
were downloaded after their decision cutoffs. Original market-time
receipt remains unobserved.

At the December 4 scheduled coverage check, neither snapshot's final
page had arrived. XLF was visible one microsecond before SPY's terminal
page receipt at `2026-12-05T00:05:36.792542Z`. Both snapshots first
passed the reconstructed input check at that terminal page receipt.

```sh
uv run --no-sync python scripts/audit_huber_input_coverage.py --retain
```

The private `huber-input-coverage-v1/20261206T014036215923Z.json`
receipt has SHA-256
`3d4e75ec98b469b7db4cc5584f91e9d276cce4145d357e3da4da9628e2b91cff`.
[Input coverage audit](../scripts/audit_huber_input_coverage.py)

The decision clock audit also checks each input at the registered
10:00 a.m. Eastern cutoff. It joins the selected SIP snapshot to a
retained local verification only when the manifest hash and terminal
HTTP receipt clock both match. Across the four December 1–4 decision
dates, eight of 16 required inputs had arrived over HTTP by their
decision. All eight were preceding closes. The complete day snapshots
for all eight opening inputs arrived later. Fourteen inputs have later
retained local verification and two have none. Earliest retained local
verification is a sampled clock. Original exchange-time receipt remains
unknown for these archives.
[Decision clock audit](../scripts/audit_huber_decision_clocks.py)

### Same-day collection retry

On the research Mac, `org.tradingbuddy.forward-collection-recovery`
checks the private archive at 4:20 p.m. Pacific on weekdays through
June 1, 2027. It requests one
launchd run for each collector whose due archive failed verification,
after confirming that the collector points to the same private
deployment. A collector already starting or running gets time to
finish. A newly requested retry must advance the launchd run count
and return to idle. A transient status failure leaves the same
job pending. The checker waits up to about three minutes and
verifies the archives again. It exits nonzero when
coverage still fails. An unsafe archive path is reported and skipped.
Starting with the June 1 session, the registered endpoint workflow owns bar retries,
since the bar runner can also publish an evaluation.

The daily recovery job also passes `--write-receipt`. Each run
saves its original and final coverage checks, diagnostics and the
checker hash under `data/quarantine/forward-collection-health/` in
the private deployment. Receipts are grouped by the latest due
Eastern session. A rerun writes a new file. The December 2 morning
installation test ran under launchd and wrote a verified receipt for
December 1 without retrying a collector.

At its next calendar trigger, on December 2 at 4:20 p.m. Pacific, the
job exited 0 and published the December 2 receipt. It verified six
symbol snapshots, nine quote windows and two active intervals across
the three due sessions. Initial and final coverage both passed.

On December 3, the scheduled recovery job exited 0 on its first run with
per-quote timestamp validation. The receipt matched the installed checker
hash and verified all eight symbol snapshots, 12 quote windows and three
active intervals across the four due sessions. All initial checks passed,
so no collector needed a retry. A separate read-only run verified the same
coverage and reported exit code 0 for the four monitored jobs.

On December 4 before the open, the collection-health check reverified
all 12 retained calendar quote windows through December 3. It follows
the continuation tokens in the original responses and checks every
quote timestamp against the inclusive SIP request window. It also
compares the archived timestamps and page counts with the normalized
rows and checks their symbol, feed and raw-response hash. The checker
reported 12/12 windows, 8/8 minute-bar snapshots and 3/3 optional active
intervals. These checks establish historical archive coverage. Local
market-time receipt is a separate observation. The frozen quote
collector and all 22 registered file hashes matched their bindings.
[Alpaca historical quotes API](https://docs.alpaca.markets/us/reference/stockquotes-1)

After installing the checker, a manual launchd run exited 0 and wrote
a verified receipt at 09:35:34 UTC with the installed checker's hash.
All initial checks passed and no collector retry was requested.

The old coverage check accepted four fixtures with valid checksums and
one discrepancy each. The new check rejected a quote outside its
window, an omitted continuation response, a wrong continuation token
and a normalized timestamp that differed from the raw response. Each
failed check preserved the archived files.

On December 4 the three scheduled collectors exhausted their network
retries. The first coverage check verified eight of ten bar snapshots,
12 of 15 quote windows and three of four active intervals. An early
recovery run requested one retry per affected collector. It verified all
ten bar snapshots, 15 quote windows and four active intervals at
7:05:46 p.m. Eastern. A separate check after rerunning the coverage job
also verified exit code 0 for all four monitored jobs. Its retained
receipt SHA-256 is
`465d153068d9b1ef5d1cb3daa0340e8713b78cff39cd210934ae9a9ed6fd22f1`.
The recovered files provide historical archive coverage at their actual
retrieval clocks.

#### Historical quote retrieval and replay clocks

The forward calendar quote verifier checks that UTC retrieval times
follow the snapshot start and page order. Each normalized row has to
carry its own page's retrieval time. The source marks these quotes
as having unknown original receipt times, so the normalized receipt
and replay availability fields must be empty. The verifier rejected
fixtures with out-of-order pages, a timezone-free receipt, a changed
normalized retrieval time and a populated replay availability time.

The December 4 recovery produced these independent page receipts.

| Archive | Terminal page received, UTC | Verified records |
| --- | --- | ---: |
| XLF decision window | Dec 5 00:05:34.226323 | 1,807 |
| XLF entry window | Dec 5 00:05:35.483435 | 238 |
| XLF exit window | Dec 5 00:05:36.183113 | 715 |
| XLF minute bars | Dec 5 00:05:35.948706 | 390 regular minutes |
| SPY minute bars | Dec 5 00:05:36.792542 | 390 regular minutes |

The minute-bar files preserve the historical bar-end assumption
alongside the actual later retrieval, with original receipt fields
empty. The active-interval archive was absent in the initial check
and verified during the retry ending at `00:05:46.430193 UTC`. Its
manifest contains the request, byte count, page count and checksum.
Individual page receipt clocks remain unknown for that archive.

The stricter checker passed all 15 retained quote windows, and all
22 Huber registration hashes matched in the checkout and private
deployment. [Calendar quote verifier](../scripts/check_forward_health.py) · [Receipt-clock tests](../tests/test_forward_health.py)

#### First-week retrieval cutoffs

The retrieval audit reverified the raw and normalized SIP pages
for November 30 through December 4. It compared the last HTTP
page for each snapshot with the scheduled 3:30 p.m. Pacific
coverage check. Eight of ten minute-bar snapshots and 12 of 15
calendar quote windows finished downloading by that time.
All five late snapshots belonged to December 4. Their last
pages arrived between 4:05:34 and 4:05:37 p.m. Pacific.
The first retained all-archive verification for that session
completed at 4:05:46 p.m. Pacific after all three initial
checks failed.

The report retains each verified manifest hash and independently
identifies the first saved successful archive check for each
date. The November 30 snapshot clocks are present. Its initial
scheduled result is documented above, and the retained
health-receipt directory has no receipt for that date. Individual
active-tape retrieval clocks and original market receipt times
remain unknown for the initial captures. The HTTP page times give
the earliest possible archive publication time.

```sh
uv run --no-sync python scripts/audit_forward_retrieval_cutoffs.py \
  --through 2026-12-04 --as-of 2026-12-05T11:44:00Z --retain
```

The private first-week retrieval report has SHA-256
`01450c00594745c9f85ea49bcd78b412440a3e7a1bf5ca3de7ef63b116ae3a25`.

The version 2 audit keeps evidence for each symbol and quote window
when another snapshot is missing or fails verification. It also
records the first successful retained health check for each collector.
Missing, unverifiable, or later snapshots remain visible as status
rows, and the command exits 3 when it cannot verify every requested
snapshot clock as of the audit time. A historical cutoff with five
later page receipts returns a partial report without opening their
market-data pages.

At the December 4 scheduled 3:30 p.m. Pacific check, the replay
verified eight of ten bar clocks and 12 of 15 quote-window clocks.
The five later snapshots were excluded. The next-day replay
reproduced every snapshot and all-archive health timestamp in the
original report. The version 2 receipts are retained alongside the
original under `data/quarantine/forward-retrieval-cutoffs-v2/`.

| Retained audit clock | SHA-256 |
| --- | --- |
| December 4, 23:30 UTC | `58a0e57c82032f2bf475647ebb2fdd55b604d961af361bcebd9f91009a15b6de` |
| December 5, 11:44 UTC | `98da9bb9726a21fcd856a6388f0aa310319127765184676bdb116ac5f6aa372f` |

#### Local verification of forward SIP snapshots

The read-only observer rechecks the source and normalized pages for
the two minute-bar snapshots and three XLF calendar quote windows.
Each observation stores the terminal HTTP receipt and manifest hash.
It also records when the verification result became available on
local disk. That time is an upper bound on when the snapshot was
first usable locally. Exact file-creation and original market receipt
times remain unknown.

Launchd loaded checks at 2:45, 3:20, 3:35 and 4:35 p.m. Pacific on
December 7–11. This schedule brackets the 3:30 p.m. coverage check and
includes a check after the 4:20 p.m. recovery job starts. A missing
snapshot remains visible in the observation without blocking the other
windows. The reader tracks each manifest version separately, so a
later version cannot borrow an earlier version's verification time.

The December 5 preflight found that the existing collection sleep
assertion expired at 8:00 a.m. Pacific on Friday, December 11. Launchd
confirmed the 4:35 p.m. snapshot check and the 4:40 p.m. SPY and sector
distribution checks. A second temporary AC-only assertion is active
through 5:00 p.m. Pacific on December 11 (`2026-12-12 01:00 UTC`),
20 minutes after those distribution jobs launch. The preflight matched
62 triggers across 11 loaded calendars to the installed plists and
verified the assertion in macOS. On-time job completion remains
pending. The private `power-readiness/20261205T140838579652Z.json`
receipt has SHA-256
`bf4a3cc04c744f15e94c61e64ae1cd1adbb8263971537825f7709fa3df17a515`.

The deployed preflight verified all five December 4 snapshots on
December 5 at `13:44:56.578179 UTC`. The reader withheld the observation
one microsecond earlier and classified all five local verifications as
after the December 4 scheduled check.

```sh
uv run --no-sync python scripts/observe_forward_snapshot_availability.py \
  status --session 2026-12-04
```

The private `forward-snapshot-availability-v1/deployment-20261205T134457822762Z.json`
receipt has SHA-256
`a87b972a365ff4969edd702f4fdbe5d005b0119d4d70f09053950da667461138`.

#### Independent verification of the first four active XLF tapes

The December 5 manual observation verified the archived SIP requests,
page sequence, timestamps, and compressed bytes against each manifest.
It retained the local verification time and exact tape and manifest
hashes. The original HTTP receipt and archive publication times remain
unknown for all four sessions.

| Session (ET) | Pages | Quotes before expiry | Verification available (UTC) | Observation SHA-256 |
| --- | ---: | ---: | --- | --- |
| Dec 1 | 7 | 67,995 | `2026-12-05T18:37:03.654641Z` | `1b3b41416acc64b110d4801f779956c68adfde6350ad655e676d85bc0248f06e` |
| Dec 2 | 7 | 65,245 | `2026-12-05T18:37:06.291112Z` | `ef7e88f7850ec80b7ba5b74658a1b06102cd094ca4f7f2ccabf87a2cfa289974` |
| Dec 3 | 7 | 65,433 | `2026-12-05T18:37:08.955405Z` | `3c858145dbf28490fadeab115e4444d00020aa1f21047fdc4a2e04a9c8b19469` |
| Dec 4 | 8 | 74,915 | `2026-12-05T18:37:11.808785Z` | `d09e78117e2690faf8db309e9fd359936f46f742da53d5b52e10216070fe64c8` |

For each receipt, the readout withheld the observation one microsecond
before its recorded availability and admitted the observation at that
instant. All eight original tape and manifest hashes matched before
and after verification. The December 4 drill's independent HTTP
receipts still apply to that later drill.

```sh
uv run --no-sync python scripts/observe_forward_snapshot_availability.py \
  record --session 2026-12-04 --verify-active-archive
uv run --no-sync python scripts/observe_forward_snapshot_availability.py \
  status --session 2026-12-04
```
The December 4 observation has SHA-256
`59a02afc9ddd45732704e705a2b36ccc7aa51eba18072e36dab0dececf35e812`.

The December 7–11 observer now also verifies the registered active
XLF tape when its publication marker is visible. The readout keeps
the final HTTP page receipt, the collector's observation of the tape
on disk, and the independent verification's publication time. It
records a missing or late active tape separately from the bars and
calendar windows. The first verification is indexed by the collector's
publication receipt hash.

The replacement runtime preserved all 20 loaded calendar triggers. A
native launchd fixture published a verification at `17:51:26.217734 UTC`
on December 5. The reader withheld it one microsecond earlier and still
opened the original December 4 observation. The scheduled active-tape
observations are pending. The private deployment receipt
`active-tape-deployment-20261205T175200600010Z.json` has SHA-256
`6a8c2a5ec8e6bad07ba5b34d9e07e54ae4bbc50b64436832e8b35789466dc311`.

An authenticated historical re-request on December 6 matched all 29
Alpaca response pages byte for byte. Every attempt began with the tape
and manifest already present. The recheck preserved both original files
and saved the new HTTP receipts separately. The health check records
four later matches and four unrecorded original publication times.

| Session (ET) | Matched pages | Final new HTTP receipt (UTC) |
| --- | ---: | --- |
| Dec 1 | 7 | `2026-12-06T07:58:28.141271Z` |
| Dec 2 | 7 | `2026-12-06T07:58:33.055385Z` |
| Dec 3 | 7 | `2026-12-06T07:58:38.489287Z` |
| Dec 4 | 8 | `2026-12-06T07:58:44.025631Z` |

The [recheck command](../scripts/recheck_huber_active_receipts.py) is
limited to due registered sessions with a retained active tape. It
uses the collector's lock and skips the provider request when a
matching receipt already exists.

#### December 11 to 18 AC assertion handoff

The active assertion expires at 5:00 p.m. Pacific on December 11.
The successor LaunchAgent is loaded to start at 4:55 p.m. Pacific that
day and release its AC-only assertion at 5:00 p.m. Pacific on December
18. The five-minute overlap lets the active assertion carry the Mac
through the handoff. The assertion allows the display to sleep. The
job also checks its absolute time window on login, so a launch before
the handoff or after the end exits immediately. [Apple launchd timing](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/ScheduledJobs.html) · [Assertion helper](../scripts/hold_collection_awake.sh)

The native preflight observed a short-lived instance acquire and
release `PreventSystemSleep` under launchd. It verified 13 loaded
collection launches inside the planned window, including the 6:29
a.m. Pacific IWM holdings request on December 14, the December 18
expiration captures and delayed auction readout, and the 4:40 p.m.
Pacific distribution checks. The Mac was on AC at installation. The handoff remains
scheduled, and those collection receipts are pending.

The private `power-readiness/dec11-to-dec18-handoff-20261205T173015537252Z.json`
receipt records the loaded calendars, active predecessor and native
test. Its SHA-256 is
`20103e1bb3522fe4ca27b59ec1c56573f2af2c3f416333cade1b33ddf8149dae`.

#### AC assertion handoffs through December 31

Two additional user LaunchAgents are loaded for 4:55 p.m. Pacific on
December 18 and 24. The December 18 assertion expires at 5:00 p.m. on
December 24. The December 24 assertion expires at 5:00 p.m. on December
31. Each handoff overlaps its predecessor by five minutes and uses the
same absolute-window helper. The December 31 end follows the final
4:25 p.m. forward bar-gap check by 35 minutes.

Launchd showed 75 collection triggers across 13 reviewed jobs within
the two assertion windows. These include the C26 publisher and IEX
slots on both dates, the SPY month-turn collection and the forward
archive recovery jobs. A short native preflight acquired and released
an AC-only `PreventSystemSleep` assertion. The two future jobs exited
cleanly during installation before their start windows. The Mac was on
AC, the display can sleep, and the power-setting checksum matched before
and after installation. The capture windows depend on the Mac staying
plugged in, powered on, and signed in to the user session.
[Apple scheduling documentation](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/ScheduledJobs.html) · [Assertion helper](../scripts/hold_collection_awake.sh)

The private `power-readiness/dec18-to-dec31-handoffs-20261206T020559829798Z.json`
receipt has SHA-256
`55d7cc29100120384f5e034fc6f4d3a952a145a16c1149d38c978f55ce48c0d2`.

#### Snapshot availability checks for December 14–18

A second loaded snapshot observer checks the same four Pacific slots on
December 14–18. The 2:45 p.m. observation follows active tape collection
and the calendar quote job. The 3:20 and 3:35 p.m. observations bracket
the 3:30 coverage check. The 4:35 p.m. observation follows the 4:20
recovery launch. These checks verify the retained snapshots and record
when their findings became available. The existing AC assertion window
extends through the final check. Launchd reported all 40 expected
triggers across December 7–11 and 14–18.

The installed Huber receipt recorder and recovery checker were refreshed
to match the checkout. The private runtime passed 59 tests covering
receipts, quote and bar health, and the scheduled availability observer.
The collector's native preflight exited successfully after verifying all
four due tapes. All eight tape and manifest hashes matched their values
from before the preflight. A historical audit reproduced four unrecorded
active tape publication clocks. The new observer exited successfully
outside the capture window, and the scheduled observations remain pending.

The private `forward-active-publication-verify.EMUBrMsp/deployment-check.json`
receipt has SHA-256
`5c339904e5965d4d81aa0bb8699b2598a469fad163bebd0262f350e85a4f91d5`.

#### Calendar quote fields checked against the original response

The calendar quote checker now hashes the original response and Parquet
bytes it reads, then regenerates the normalized page from the original
response. The comparison checks bid and offer prices, displayed sizes,
venues, conditions, and the other normalized fields without numerical
tolerance. Fixtures with valid file hashes but a changed price or condition
failed the comparison. A complete window with an empty final page passed.

The deployed recovery job ran on December 4 at 8:47 p.m. Eastern and
verified all 13,055 rows across the 15 due XLF quote windows. It also
verified 10 bar snapshots and four active intervals. The first archive
check passed, so the job made no collection retry. The launch run
exited 0 and wrote a receipt with SHA-256
`4f96bd9011bdc951f71e4d52cb4ae8c83aa048654146e2d08846842c1ca3839c`.
The historical rows still carry the archive retrieval time and leave
original market receipt and replay availability empty.
[Calendar quote verifier](../scripts/check_forward_health.py) · [Archive integrity tests](../tests/test_forward_health.py)

#### Active-interval page receipt records

The active-interval job records each historical HTTP page's local
retrieval time, request parameters, byte count and response hash before
passing the page to the registered collector. The verifier binds the
receipt sequence to the compressed tape through page order, pagination,
byte lengths and hashes. Interrupted requests keep their own evidence.
A retry records whether the tape already existed when the request began.
The registered collector still owns tape and manifest publication.

A separate December 4 retrieval verified eight pages from
`00:17:24.902660` through `00:17:30.869930 UTC` on December 5. Its tape
bytes matched the existing December 4 archive. The older tape's page
retrieval times remain unknown. The retained drill receipt has SHA-256
`14ba6772a992cbecf4946789106f1e7453e035428a05f328af953f3b6dae9cbc`.
Each timestamp describes receipt of a later HTTP response. Original
market-time quote receipt remains unknown.

```sh
uv run --no-sync python scripts/collect_huber_active_receipts.py --audit 2026-12-04
```

[Active-interval receipt recorder](../scripts/collect_huber_active_receipts.py) · [Interrupted-collection tests](../tests/test_huber_active_receipts.py)

The recovery health report now shows HTTP receipt coverage alongside
active-tape integrity. It distinguishes matches from requests that began
before tape publication, matches from later requests, unknown receipts,
unmatched attempts, invalid metadata, and sessions without a tape.
An unavailable or invalid receipt is diagnostic and does not trigger a
re-fetch of an otherwise verified tape. The receipt check also verifies
the recorded transport and its version fields.

For new complete tapes, the wrapper also writes `archive-publication.json`
with the local time it verified the manifest and tape and synced the
archive directory. The receipt links the exact manifest and tape hashes
to a matching HTTP attempt that began before the manifest existed.
If a run stopped after the tape and manifest were published, the next
run can record a later observation from the saved attempt without
collecting the tape again. The health report counts observations made
after collection, later recoveries, and unrecorded or unverified clocks.
The four tapes through December 4 have unrecorded publication clocks.

The December 4 health check verified all four due active tapes and
reported unknown HTTP receipts for all four in the collection archive.
The separate December 4 drill still verifies eight later page receipts
against the same tape bytes. Both checks leave original market reception
unknown.

#### Active tape availability in the cutoff audit

The cutoff audit can include the local publication clock for each due
active tape. It opens the tape only after its publication observation
is visible at the requested audit time and verifies the archived tape,
manifest and the one linked HTTP attempt. A fixture withheld the tape
one microsecond before publication, verified it at the observed instant,
and rejected a changed page receipt. The separate eight-page December 4
drill still matched the production tape bytes and supplied the later
drill's own receipt times.

```sh
uv run --no-sync python scripts/audit_forward_retrieval_cutoffs.py \
  --through 2026-12-04 --as-of 2026-12-05T11:44:00Z \
  --include-active-publication --retain
```

All four active publication clocks were unrecorded at both the Friday
coverage cutoff and the next-day audit clock. On Saturday, the separate
archive integrity check verified 10 bar snapshots with 3,900 regular
minutes, 15 calendar quote windows, and all four active tapes. The
extended readout reproduced the core bar and calendar evidence from
version 2. Its receipts are under `forward-retrieval-cutoffs-v3`.

| Retained audit clock | SHA-256 |
| --- | --- |
| December 4, 23:30 UTC | `aa98eda9b807ee46d88cd1bb3a936cac0506061bf26f779311d8b4aea7ad7695` |
| December 5, 11:44 UTC | `c9e69a7a2aa986f13124fe808a391b5cef195fb90ebc9afeb8a9fb200c6cccbd` |

The deployed recovery job completed at `02:29:30.107134 UTC` on December
5 for the December 4 session. All three archive checks passed on its
initial pass. It verified 10 bar snapshots, 15 quote windows and four
active tapes. The retained receipt has SHA-256
`b2cd3834c1982331dd167402bfae4e4063d6f26be7a8a936a63e986323ef483a`.

#### Active-interval SIP quote coverage by event time

The coverage audit verified the registration bindings and rebuilt the
10:01–10:30 a.m. Eastern quote window for each due session from December
1 through December 4. It checks the tape checksum, page framing, token
chain and timestamp order. A quote stamped exactly at 10:30 is reported
separately from the active interval. Equal-time books are compared
across page splits.
[Active quote clock audit](../scripts/audit_huber_active_quote_clock.py)

| Session | Pages | Active quote records | Minutes with one two-sided book at the latest timestamp | Seconds with an unambiguous two-sided update |
| --- | ---: | ---: | ---: | ---: |
| December 1 | 7 | 67,995 | 29 / 29 | 1,736 / 1,740 |
| December 2 | 7 | 65,245 | 29 / 29 | 1,732 / 1,740 |
| December 3 | 7 | 65,433 | 29 / 29 | 1,733 / 1,740 |
| December 4 | 8 | 74,915 | 29 / 29 | 1,735 / 1,740 |

Across those windows, 8,237 timestamps carried conflicting books
when comparing prices, displayed sizes and venues. None was the latest
timestamp of its minute. The largest within-minute gap between
unambiguous two-sided updates, counting minute edges, was 2.074 seconds.
The audit measures archived exchange events. Original receipt clocks,
continuous market availability and execution remain unverified.

```sh
uv run --no-sync python scripts/audit_huber_active_quote_clock.py --through 2026-12-04
```

The report under the private `huber-active-quote-clock-v1/2026-12-04`
directory has SHA-256
`078c1f008c931e813148efd6b27c817c04ec2f0f4f7b9fb42d7944ae56eeecd5`.

The `--displayed-liquidity` view takes the latest event in each second
of the registered window. Seconds without an update stay missing. When
books at that event agree on price but differ on size or venue, the
spread remains usable and depth stays unresolved. The first minute is
also summarized separately. Alpaca reports SIP sizes in shares during
these sessions, with the SIP rounding rules applied. [Alpaca size units](https://docs.alpaca.markets/us/v1.1/changelog/marketdata-bid-and-ask-size-display-change)

| Session | Seconds with spread | Seconds with unambiguous depth | Median spread, bp | 10th-percentile ask size, shares |
| --- | ---: | ---: | ---: | ---: |
| December 1 | 1,736 | 1,731 | 1.752 | 5,500 |
| December 2 | 1,732 | 1,715 | 1.740 | 8,400 |
| December 3 | 1,733 | 1,726 | 1.777 | 4,800 |
| December 4 | 1,735 | 1,725 | 1.758 | 8,800 |

```sh
uv run --no-sync python scripts/audit_huber_active_quote_clock.py \
  --through 2026-12-04 --displayed-liquidity
```

This writes `displayed-liquidity.json` alongside the original coverage
report. It measures displayed quotes by archival event time. Local
receipt, queue position, and fills require separate evidence.

#### Calendar-selected exit quote comparison

The four-session pilot pairs the existing 15:55 Eastern quote window
with new five-second windows at noon and 15:53. It writes the fixed
calendar plan before fetching the eight new XLF SIP requests. By
default the audit replays the archives without network calls. Quote
events exactly at a window's endpoint remain in the archive and are
excluded from the within-window samples.

| Window (ET) | Seconds with unambiguous depth | Range of daily median spread, bp | Smallest sampled bid size, shares |
| --- | ---: | ---: | ---: |
| 12:00 | 20 / 20 | 1.744–1.770 | 800 |
| 15:53 | 20 / 20 | 1.747–1.772 | 33,800 |
| 15:55 | 20 / 20 | 1.747–1.771 | 16,700 |

```sh
uv run --no-sync python scripts/audit_huber_exit_quote_context.py
```

The calendar plan, provider snapshots, and `quote-context.json` are
under the private `huber-exit-quote-context-v1` quarantine directory.
These samples measure historical event-time liquidity at three clock
times. Continuous stop coverage, original local receipt clocks, and
execution remain unverified.

Read the recovery logs in the private deployment:

```sh
tail -n 40 "$HOME/Library/Application Support/TradingBuddy-forward"/recovery.*.log
```

Use `scripts/check_forward_health.py` for a read-only status check.
On the research Mac, pass `--retry-collection` to run the same
collection recovery immediately. A repeat integrity failure needs
inspection of the retained snapshot and manifest.

The December 1 installation check ran under launchd and exited 0
with 2/2 bar snapshots and 3/3 quote windows verified for the only
session due at the time. Recovery behavior was tested with an
injected launchd response for a missed collector, a collector still
starting, a temporarily unavailable status, and a mismatched
deployment path. A separate real launchd drill used a copied November
30 archive with the XLF marker removed. The isolated job ran once,
restored the byte-identical marker and exited 0. Coverage rose from
1/2 to 2/2 bar snapshots, and all 3 quote windows verified on both
checks. The private production archive retained its original files.

A fresh Alpaca retrieval on December 1 verified 390/390 raw SIP
regular-session minutes per symbol for the November 30 warmup.
The independent snapshots and manifests are in
`data/quarantine/alpaca-readiness/20261201T103016Z` inside the private
deployment. The deployed Huber fit matched the original 472-row
training output exactly. Its XLF and SPY bar snapshots and quote
labels matched the checksums recorded at training.

## Live data readiness probe

On December 1 the same account authenticated to Alpaca's IEX stream
and successfully subscribed to XLF and SPY minute bars. Real-time SIP
authentication returned 409, which Alpaca defines as insufficient
subscription. The historical SIP collectors use their existing REST
endpoint and archive. [Alpaca stream errors](https://docs.alpaca.markets/us/docs/streaming-market-data#errors)

The one-session LaunchAgent `org.tradingbuddy.iex-opening-probe`
starts December 1 at 6:29 a.m. Pacific. It watches the first two regular
minutes through 6:32:45 a.m. Pacific and archives original response
frames and local receipt times under
`data/quarantine/alpaca-stream-readiness/2026-12-01/` in the private
deployment. It expects four unique bars, two per symbol. A missing,
duplicate or pre-close observation, or a connection interruption, is
visible in the receipt and gives the probe a nonzero exit. One
reconnect is attempted on transport failure. The probe also checks that
the subscription started before the first minute closed and that the
capture reached its deadline. A receive timeout before that deadline
counts as a transport interruption even when all four bars arrived.
The archive is IEX only and has no role in the registered forward replay.

The output separates the exchange minute start, minute end, local
receipt and earliest availability. On December 1 the scheduled
launchd job exited 0 with all four Alpaca IEX bars, no duplicate
slots and no interruptions. Local receipt was 195.460–292.839 ms
after the respective minute closed.

At 6:35 a.m. Pacific, `org.tradingbuddy.iex-opening-verification`
rereads the saved frames independently. It checks the file hashes,
session, positive-volume OHLCV and arrival times. It reconstructs
four shared market observations and checks each one just before and
at its recorded availability on the replay clock. A late frame,
interrupted connection or incomplete capture cannot yield a verified
receipt. Look for `verification.json` beside the capture manifest
and `iex-verification.stdout.log` in the private deployment.

The installed verifier ran once under launchd on a separate synthetic
archive and passed all eight visibility checks. Additional tests
rejected a changed transcript, a rehashed frame past the deadline,
an invalid OHLCV record and a disconnected capture.

The December 1 scheduled verifier independently hashed the real
frames and passed all eight visibility checks. Its `verification.json`
reports four verified IEX bars and the same 292.839 ms maximum local
receipt delay.

At 7:17 a.m. Pacific, a separate historical check collected all 30
opening minutes per symbol from IEX and SIP. Each feed also supplied
the November 30 final minute for both symbols. Comparing the four
live IEX bars with the later IEX archive found identical open, high,
low, close and volume for those minutes. The historical request
establishes input coverage at retrieval. The live frames supply the
arrival times for the first two minutes. Alpaca can publish updates
for late trades through a separate stream channel.
[Alpaca stock data stream](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#updated-bars)

The independent receipt is `opening-window.json` under
`data/quarantine/alpaca-readiness/first-eligible-opening/` in the
private deployment. This check collected opening inputs only. The
full-session SIP archive and registered evaluation retain their
existing schedules.

### First 30 minutes on IEX

The separate December 2 opening probe is scheduled at 6:29 a.m.
Pacific and captures the 30 minute bars per symbol through
7:00:45 a.m. The verifier runs at 7:03 a.m. It reports both arrival
through the capture deadline and the unique completed bars visible
by 10:00 a.m. Eastern, the registered model input cutoff. In a
synthetic test, 60 bars arrived by the deadline and verified, while
only 29 per symbol were visible at the cutoff. A test missing the
last SPY bar returned an incomplete capture.

The jobs are loaded in the Mac's logged-in launchd domain and
require the machine to be awake. Their separate archive is
`data/quarantine/alpaca-stream-readiness/full-opening/2026-12-02/`.
They check minute delivery and availability. The IEX probe runs
without evaluating the registered SIP model.

A second rehearsal ran the installed capture code under launchd
with an injected stream. The native process published all 60
synthetic bars. The separate installed verifier passed 120 visibility
checks and confirmed that 29 bars per symbol were visible at 10:00
a.m. Eastern. The receipt is under `data/quarantine/observer-drills/`.

The December 2 follow-up has a temporary AC-only sleep assertion
through 7:12 a.m. Pacific. At installation on December 1 at 4:37 p.m.,
the Mac was on battery and the assertion was inactive. The Mac
needs AC power and an awake, logged-in session for unattended capture.

The Mac returned to AC before the scheduled run. The real December 2
capture and verifier each ran once under launchd and exited 0.
All 60 unique IEX bars arrived by the capture deadline with no
interruptions. The verifier passed all 120 visibility checks.
Local receipt delays were 22.452–207.468 ms after the minute ended.

At exactly 10:00 a.m. Eastern, 29 bars per symbol were visible. The
9:59 a.m. SPY and XLF bars became available 97.173 ms and 98.831 ms
after that cutoff, respectively. The complete opening grid therefore
became available at 10:00:00.098831 a.m. Eastern on this sample.
The `verification.json` receipt records both the verified capture and
the incomplete grid at the model cutoff.

The batch checker also records observation-only decisions as an
`offline_no_trade_trace` after the capture and its receipts verify. The
December 2 reconstruction uses the replay clock and the minute-input
selector checked by the historical replay audit. Each checkpoint hashes
the observations available to it and records any required minute still
missing.

| Eastern checkpoint | Visible bars | Recorded reason |
| --- | ---: | --- |
| 10:00:00.000000 a.m. | 58 | Final SPY and XLF bars unavailable |
| 10:00:00.098830 a.m. | 59 | Final XLF bar unavailable |
| 10:00:00.098831 a.m. | 60 | Execution disabled |
| 10:00:45.000000 a.m. | 60 | Execution disabled |

These decisions were reconstructed from stored frames. The full grid's
later arrival leaves the original 10:00 a.m. abstention in the trace. The
batch checker still returns exit 3 for December 2, and its status receipt
retains the raw-frame hash. Incomplete captures and missing or conflicting
verification receipts receive no verified decision trace. The batch job
uses this trace for future scheduled captures once their evidence is due.

To check opening-minute readiness explicitly, run:

```sh
uv run --no-sync python scripts/verify_alpaca_stream.py --session 2026-12-02 --minutes 30 --require-cutoff
```

The command writes `cutoff-readiness.json` beside the verification,
bound to its SHA-256. Exit 0 means the full IEX opening grid was available
by the cutoff. Exit 1 identifies an incomplete capture and exit 3 identifies
a verified capture with input unavailable at the cutoff. The real December 2
run returned 3. The decision here covers opening-minute availability.

The opening shadow reader runs at 10:00 a.m. Eastern on December 7–10.
It checks the collector's committed prefix and writes one observation-only
decision under `data/quarantine/iex-opening-shadow-decisions-v1/`. The
reader can verify the prefix before the full archive is published.
The saved record includes the evidence hash and actual publication clock.
Missing or invalid evidence produces an abstention. Repeated runs reuse
the saved decision.
[Shadow reader](../scripts/observe_opening_shadow_decision.py)

Two follow-up LaunchAgents were loaded for December 4, 7, 8, 9 and 10.
The existing read-only 30-minute IEX probe is scheduled for 6:29 a.m.
Pacific. Its verifier is scheduled for 7:03 a.m. with `--require-cutoff`
so a late input generates its own receipt and exit status. The Mac
must be awake and logged in at those times. Installation verified the
five calendar entries in each job. The scheduled captures are pending.

The batch check rebuilds the visibility result from each capture's raw
frames and compares it with both saved verification receipts. It treats a
session as pending until its 7:03 a.m. Pacific verification slot. Thereafter
it distinguishes missing, unfinished, ambiguous and invalid archives from
verified captures. A verified capture can be late. The report gives the
bar count by symbol at the cutoff and the time when the entire grid became
available. In a private-runtime check using the December 2 capture, the
command returned `3`, confirmed both existing receipts and reproduced the
98.831 ms delay for the complete grid.

Run `uv run --no-sync python scripts/check_iex_opening_availability.py`
for a read-only check of the five-session batch. `--start` and `--end`
select another date range. The command returns `1` for due evidence that
needs review, `3` if verified late captures are the only failures, and
`0` if all sessions are ready or pending. `--recover-verification` can
rebuild missing receipts from intact archived frames. It preserves
existing conflicting receipts for review. It makes no broker requests.

The `org.tradingbuddy.iex-opening-availability-status-dec04-10`
LaunchAgent is loaded for 7:08 a.m. Pacific on those same five days. It
checks the current session with recovery enabled and saves a new status
receipt under `data/quarantine/iex-opening-availability-status/`, even
if the capture is missing or late. The scheduled check is pending its
first calendar run.

#### Which clock the opening decision trace uses

The observation-only trace uses the local write time for each frame
when the archive has verified per-frame commit receipts. It binds the
trace to the capture manifest and keeps the receive-clock grid as a
separate diagnostic. If the archive has a verified cutoff prefix alone,
the 10:00 a.m. decision uses the exact bars in that prefix and carries
its checksum. Later trace rows identify their clock as local receipt
time. Legacy captures without either commit proof use local receipt
time throughout. A missing or invalid capture produces a trace with
no verified input.
[Opening availability audit](../scripts/check_iex_opening_availability.py) · [Frame commit verifier](../scripts/verify_alpaca_stream.py)

A synthetic capture delivered all 60 bars at or before 10:00.
When the final two bars were saved one microsecond after the cutoff,
the reconstructed decision used 58 bars and recorded the two missing
inputs. With a full commit table, the trace placed the first complete
grid at the later write. The stored December 2 run exposed 58 bars at
10:00 on the receipt clock. The December 4 run exposed 58 at 10:00
using its verified commit prefix. Both rechecks reproduced the original
verification receipts and retained the earlier abstentions.
[Cutoff and trace fixtures](../tests/test_alpaca_stream_probe.py)

The scheduled status agent now uses the updated checker in the
private runtime. A manual run of that deployed command reproduced
the December 4 late status, including the 58-bar decision and its
commit-prefix checksum. The next calendar invocation remains pending.
The new private status receipt has SHA-256
`adce9c8f03fe285b97835eb2f594df8ee1c72f78d001063afcc7057061e53ac3`.

The saved-receipt verifier rebuilt all four December 4 decision
checkpoints from the raw capture and its verification receipts.
It used the original audit and decision-recording clocks and
recomputed the input digests, decision reasons, and report totals.
It preserved the recovery actions as facts about the original run
while rechecking the resulting evidence. In a fixture, changing the
saved input digest failed both the receipt checksum and the decision
comparison. The verifier supports `iex-full-opening-audit-v2` receipts
and requires the matching reporter code to reproduce its version stamp.
[Saved-receipt verifier](../scripts/verify_iex_opening_decision_trace.py)

```sh
receipt="$HOME/Library/Application Support/TradingBuddy-forward/data/quarantine/iex-opening-availability-status/2026-12-04--2026-12-04/68a3b5a5d20f4f29a88004e43414fad8.json"
reporter_dir=$(mktemp -d)
reporter_commit=e25c9d07cd7b3df3151375440892a7c201e0d95b
for script in check_iex_opening_availability.py verify_alpaca_stream.py opening_decision_trace.py; do
  git show "${reporter_commit}:scripts/${script}" > "$reporter_dir/$script"
done
cp scripts/verify_iex_opening_decision_trace.py "$reporter_dir/"
PYTHONPATH="$PWD/scripts" uv run --no-sync python "$reporter_dir/verify_iex_opening_decision_trace.py" "$receipt" \
  --expect-sha256 adce9c8f03fe285b97835eb2f594df8ee1c72f78d001063afcc7057061e53ac3
```

The staged reporter files reproduce the version fingerprint recorded
in the December 4 receipt. The current reporter produces a different
fingerprint. The four decision checkpoints reproduced with the
staged reporter and the current replay clock.

New status receipts carry `reporter_sources` with SHA-256
fingerprints for the reporter, transport decoder, replay clock,
and the other project files used in the reconstruction. The
verifier names any mismatched files before reading capture frames.
It also checks the combined fingerprint carried by each decision.
The earlier receipt above reproduced with its original reporter
files and the current verifier.

The initial source-binding check used the retained
`scripts/opening-decision-provenance-v1` deployment bundle.
Its December 5 recheck of the December 4 capture recorded 17
source fingerprints and reproduced all four checkpoints. Use the
matching bundle's source path to verify that receipt from the
private deployment.

```sh
cd "$HOME/Library/Application Support/TradingBuddy-forward"
bundle="$PWD/scripts/opening-decision-provenance-v1"
receipt="data/quarantine/iex-opening-availability-status/2026-12-04--2026-12-04/b8c17d2e179c47fd834e6c11c236da83.json"
PYTHONPATH="$bundle/src" .venv/bin/python \
  "$bundle/scripts/verify_iex_opening_decision_trace.py" "$receipt" \
  --expect-sha256 e8de28430d2905db04bd7516ba1826dd3a26ddb8b997aafa3fec4e1a19dd39cc
```

The private preflight receipt with source fingerprints has
SHA-256 `e8de28430d2905db04bd7516ba1826dd3a26ddb8b997aafa3fec4e1a19dd39cc`.

The private `iex-opening-decision-reconstruction-v2/december-4-status.json`
has SHA-256 `653b09b93e62fdc88373ce56c7a7d1c782e29cbaba0d8da581b78d94a52dc66c`.

#### Opening decision replay runtime

New status receipts record the Python interpreter and the versions of
exchange-calendars, NumPy, pandas, Pydantic, Pydantic Core and tzdata.
The verifier checks these fields before opening any capture archive.
Receipts from before this change can still replay with their matching
sources and carry only the verification established for that receipt.

The December 5 Mac preflight replayed all four December 4 checkpoints
with the scheduled interpreter, CPython 3.14.6. It reproduced the
earlier cutoff clocks, input digests and abstentions. Running the same
bundle against the same receipt with the checkout's CPython 3.12.13
failed the runtime check before reading capture frames. The earlier
source-bound receipt also reproduced through its retained bundle. The
reloaded status agent matched all five calendar intervals.

```sh
cd "$HOME/Library/Application Support/TradingBuddy-forward"
bundle="$PWD/scripts/opening-decision-provenance-v2"
receipt="data/quarantine/iex-opening-availability-status/2026-12-04--2026-12-04/9828b3fd2e49461284782279e13b7869.json"
PYTHONPATH="$bundle/src" .venv/bin/python \
  "$bundle/scripts/verify_iex_opening_decision_trace.py" "$receipt" \
  --expect-sha256 a394cd2aac378612864f30eac4eede6ad24cce9b189caf8b29158fb769836766
```

The private `preflight-20261205T164544128796Z.json` inside that bundle
has SHA-256 `b0ddd96dbd1ac5db56597480e11e598fd38f6daac804f2a6c3959de75672e0ca`.

#### Recovering the first week's verification publication clocks

The retained verification JSON for three first-week IEX captures
reproduced byte for byte with the installed verifier. The recovery
published a marker at each actual recovery time on December 5. A
cutoff one microsecond before each marker withheld the corresponding
verification. A cutoff at the marker admitted it. The recovery
preserved the checksums of the original manifests, frame logs,
verification reports and existing readiness receipts.

| Capture | Window | Recovery publication on December 5 (UTC) |
| --- | --- | --- |
| December 1 | 2 minutes | 18:15:46.611947 |
| December 2 | 30 minutes | 18:15:47.300230 |
| December 4 | 30 minutes | 18:14:42.107922 |

The December 2 and December 4 opening grids both missed the original
10:00 a.m. Eastern cutoff. The earlier December 4 receipt and the new
recovery receipt each reproduced all four decision checkpoints with
their bound reporter and runtime. The December 4 grid had 29 of 30
bars per symbol at the original cutoff.

The private `first-week-verification-publications-20261205T181547342543Z.json`
receipt has SHA-256
`e004fbc681fe0d2a8ccb6eaba221fc35eddb6b3647c5836c24b4b9073c3ba87f`.

### Full-opening abstentions when evidence is missing

The batch audit now records abstentions at the model cutoff and capture
deadline for every due session, including missing, unfinished,
ambiguous, incomplete and invalid captures. Missing or conflicting
verification receipts also produce two abstentions. Those records use
zero trusted bars, identify the reason and keep the archive status and
exit code. Sessions before the verification slot remain pending.

New full-opening archives publish a start receipt before receiving
frames. The batch and employment audits use it to reconstruct which
attempts had started by the audit time. A started attempt remains
unfinished until its final manifest is available. A fixture passed
the earlier audit even after a later attempt with an unreadable
manifest appeared. A separate fixture withheld the frame evidence
until the recorded completion time.

On December 4 the scheduled capture published its start at
14:29:06.193531 UTC. The collector received the first regular-session
bar for both XLF and SPY at 14:31:00.327072 UTC. This was a partial
read of the active archive. The final manifest and 10:00 a.m.
Eastern checkpoint were still pending. The start receipt SHA-256
is `a6d5c8d738a9986e43f41686fabc8e07a37b4719a32d7da52eb792883d4235af`.

The clock preflight at 14:27 UTC reported an offset of
+8.547 ± 34.733 ms from NIST and +8.977 ± 6.089 ms from Apple.
The analysis retains the collector's recorded local receipt times.
The respective clock receipt hashes are
`a8b801e8bc54a5575c6de7ce6d43c0d13209e69a18c10d633b7ee473eaa90faa`
and `7e43268d8aff5d46f11aa37bf3ef7688c15748a5ec02bc551aa31c5095d01490`.

The December 4 capture finished at 15:00:45.081969 UTC with all 30
original bars per symbol. Both the receive-time replay and the
committed prefix held 29 SPY and 29 XLF bars at 15:00:00 UTC. The
two 14:59 exchange-minute bars arrived together at 15:00:00.224659
UTC. The live checkpoint was observed at 15:00:00.000897 UTC and
bound the 11,953-byte prefix last synced at 14:59:00.142750 UTC.
The market-data input was blocked at the cutoff.

The continuous IEX subscription returned zero exchange status messages.
Direct trading status remained unverified in both the received and
committed views. One XLF revision changed the close and volume of
the 14:38 UTC bar when it arrived at 14:39:30.067207 UTC.

The scheduled verifier exited `3` for unavailable opening bars at
the cutoff. The checkout reproduced the scheduled verification.
The 10:08 a.m. batch independently retained four abstention
checkpoints. The model cutoff and the checkpoint just before the
complete grid each held 58 visible bars. The first complete grid and
capture deadline each held 60. The initial pair abstained for
unavailable bars, and the later pair abstained for disabled execution.

| December 4 opening artifact | SHA-256 |
| --- | --- |
| Live cutoff receipt | `e6f318418898d4a80dfe75226db0bdc77b3511a98a40ec001ef816fdd569a124` |
| Committed frame prefix | `f504df7580c5479a7cd8eadf18425cb38b0917ae3a0b829d8274559d755fb540` |
| Complete raw frames | `4bb08f5c0d739c5938b7b875e23c290a1b4d77347e0e45eac9a54746041a64d2` |
| Complete manifest | `96644011b5cb9f21c28fcabde03489e39c20637e89afbcfbe5e520b19c9445ea` |
| Scheduled verification | `77aaecf6f5bc5ca843b85cf9b5d6bfe1859d5f27f85983c5b575c6a709ac38ad` |
| Cutoff readiness | `9c021a248580c4bd2c16889623bd85ac6e164cbab4fc426b43ad38b33d2f7cdb` |
| Batch audit and abstention trace | `fb8d04765a470de03ec1fe370f672f464831d1d421ed1b605d296b464b9b30ad` |

Each trace retains the scheduled checkpoint in `as_of`. Its
`available_at` records when the archive audit produced the trace. A
later recovery writes a separate audit run. This is a retrospective
reconstruction from observed receipt times.

The deployed audit replayed the December 2 archive with the same
58, 59, 60 and 60 visible-bar counts and the same four input hashes.
Its report recorded two abstentions for unavailable opening bars and
two for disabled execution. An empty scratch archive produced two
missing-capture abstentions and exited `1`. The report from the
retained December 2 archive has SHA-256
`7ca2d1271dc8ad65497121a2117ca7bcd88abdbbc796e6d5d0d0a7ed22eeb6bc`.
The five scheduled sessions still showed pending before their due slots.

### Live receipt for the committed opening grid

The 30-minute probe now records a `live-cutoff.json` checkpoint inside
the same IEX connection. It commits a digest of the contiguous raw
frame bytes whose disk sync completed by 10:00 a.m. Eastern. The
receipt also includes the local observation time and the last
completed disk sync. The capture then continues to its normal deadline.

The verifier reconstructs the initial minute grid from that exact
prefix and checks its digest against the final raw archive. It also
compares the result with the separate reconstruction from local
receive times. A fixture received the final bars by the cutoff but
finished syncing them a microsecond later. The replay showed 30 bars
per symbol and the committed checkpoint showed 29. The cutoff gate
returned `3` for the late commit. A missing or invalid checkpoint in
a new archive returns `1`. Legacy receipts still replay in their
original format.

The deployed scripts reproduced the retained December 2 verifier
receipt exactly. The December 4 market-session receipt is recorded
above.

New full-opening captures record the return time of the first disk sync
that completes all 60 original bars. The verifier reconstructs the
shortest complete frame prefix and checks that the reported byte offset
and commit time agree with the raw transcript and capture bounds.
The batch report shows the receive time, commit time and whether the
commit preceded the model cutoff or capture deadline. A boundary
fixture receives the final bar exactly at the cutoff and records its
disk sync one microsecond later. The diagnostic uses the original
cutoff and deadline. The installed versions replayed the retained
December 2 and 4 receipts exactly.

#### Opening minute-pair arrival delays

The read-only arrival audit replays the archived initial bars for each
exchange session in the requested range. For every minute it records
the later of the two local availability times and the first time the
whole 30-minute grid was available. The output also carries the live
commit prefix and measures per-frame commit delays when the capture
recorded them. Dates with an absent or invalid capture stay visible.

```sh
uv run --no-sync python scripts/audit_iex_opening_arrival_delays.py \
  --start 2026-12-01 --end 2026-12-04 --retain
```

The two complete first-week captures had no minute with both initial
bars available at the minute close. The final pair arrived at 10:00:00.098831
on December 2 and 10:00:00.224659 on December 4, Eastern. The December 4
commit prefix also lacked the final bars. Neither capture recorded
per-frame commits. The audit keeps the registered cutoff fixed and
returns exit 3 if any requested session has missing or invalid evidence.
[First-week measurements](../research/working-notebook.md#e525-measure-the-wait-for-both-opening-minute-bars)

### Initial versus later IEX bars

The December 2 capture has 30 initial IEX bars for each of XLF and SPY.
A separate raw historical IEX request on December 4 at
`07:43:13.315204Z` returned all 60 matching minute keys. Open, high, low,
close, volume, trade count and VWAP matched exactly for both symbols.
These are 420 field comparisons between two observations of the same feed.
[Historical bar request fields](https://docs.alpaca.markets/us/reference/stockbars)

The historical retrieval records when that snapshot was received. The
initial frames remain the evidence of local availability at 10:00 a.m.
Eastern. Alpaca describes a separate `updatedBars` channel for late trades.
This capture subscribed to the initial minute stream. Any intermediate
revision or its first publication time remains unobserved.
[Alpaca updated bars](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#updated-bars)

```sh
uv run --no-sync python scripts/audit_iex_opening_bar_versions.py --session 2026-12-02
```

The comparison binds both stream evidence hashes and the later raw request
archive. It stores the receipt under
`data/quarantine/iex-opening-bar-versions-v1/2026-12-02/` with SHA-256
`0c7b14819985827e6e25922cdef66169229a33c9c6586dc39227811e92a7229b`.
The optional `--fetch` flag retrieves an absent historical snapshot after
the stream evidence and its cutoff receipt verify. Re-running against an
archived snapshot preserves the original historical retrieval.

A local LaunchAgent is scheduled for 7:25 a.m. Pacific on December 4, 7,
8, 9 and 10, after the matching capture and cutoff verifier. Its scope is
one historical IEX opening request for each verified capture. Future
comparisons are pending their scheduled sessions.

### Receipt timing for updated IEX bars

On December 4 the deployed probe authenticated and Alpaca acknowledged
both the `bars` and `updatedBars` subscriptions for XLF and SPY on one
IEX connection. The existing 6:29 a.m. Pacific capture on December 4,
7, 8, 9 and 10 now requests both channels. The loaded launchd job
showed all five triggers. The preflight verified the subscription.
The December 4 capture retained one verified revision.
[Alpaca updated bars](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#updated-bars)

The independent verifier reads the saved subscription acknowledgement
and rebuilds the original and updated bars from the timestamped raw
frames. It reports the latest unambiguous revision per minute at the
10:00 a.m. Eastern cutoff and at the end of the capture. A revision
requires a strictly earlier version of the same minute. The rehearsal
left an equal-receipt-time update unresolved. A 20 ms late XLF update
appeared only in the later cutoff report. The original minute-grid
check and later historical comparison still use the initial messages.
The December 2 archive reproduced its existing verification and
comparison receipts with the new code.

An optional same-feed comparison matches each eligible revision back
to its exact raw frame and reports which fields differ between the
later historical snapshot and each stream version. It uses the
revision projected at each original cutoff and retains unresolved
minutes. The separate `revision-comparison.json` preserves the
initial-bar comparison as its own receipt. A fixture shows a revision
first visible after cutoff that matches history while the initial
close and volume differ. [Comparison and receipt checks](../scripts/audit_iex_opening_bar_versions.py)

```sh
uv run --no-sync python scripts/audit_iex_opening_bar_versions.py \
  --session 2026-12-04 --compare-revisions
```

The scheduled December 4 historical request returned all 60 minute
keys at 15:25:06.226575 UTC. All seven fields agreed with the original
stream on 59 bars. For XLF's 14:38 UTC bar, the initial close, volume,
trade count and VWAP differed. The revision received at
14:39:30.067207 UTC matched all seven historical fields. It was already
visible at 15:00:00 UTC and remained visible at the capture deadline.
The checkout reproduced the scheduled initial-bar report before
retaining the revision report.

| December 4 IEX bar artifact | SHA-256 |
| --- | --- |
| Historical pages | `523fc0b3ddb27671ad68959704dca5ec43bd9647235cac8254b028c52cbb6160` |
| Scheduled initial-bar comparison | `5799037b72ec60755ca6a025b11a06da583bf88aef9085c58446a745a1a9d2b4` |
| Separate revision comparison | `616228946810d753e708d642428c77a674dafe1513195d15d8cd20968edf5e22` |

### Receipt timing for five-minute IEX candles

The candle audit rebuilds each five-minute window from verified
opening frames. It checks the nominal close, the first time all
five original minute bars had arrived, and the capture deadline.
The review keeps the initial candle and the candle with eligible
updated bars. Equal-time conflicting updates block the revised
candle for the affected window.
[Candle receipt audit](../scripts/audit_iex_opening_candles.py)

| IEX session | SPY and XLF candles | Complete at the scheduled close | Complete by the capture deadline | First complete delay, min / median / max |
| --- | ---: | ---: | ---: | ---: |
| December 2 | 12 | 0 | 12 | 97.173 / 139.209 / 200.029 ms |
| December 4 | 12 | 0 | 12 | 52.585 / 200.002 / 228.635 ms |

Each of the 24 candles was missing its final minute at the nominal
close. The December 4 XLF update to the 9:38 a.m. Eastern minute
was visible by the first complete receipt for the 9:35–9:40 candle.
Its volume changed. Its open, high, low, and close stayed equal
between the initial and updated views. The December 2 capture
had no updated-bar subscription.

The replay retains the component receipt digest and the time at
which the candle became available. These are reconstructions
from local frame receipt times. The archived file's commit clock
is documented separately in the opening cutoff evidence.

```sh
uv run --no-sync python scripts/audit_iex_opening_candles.py --session 2026-12-04
```

The two reports retained under
`data/quarantine/iex-opening-five-minute-receipts-v1/` used
`2026-12-04T19:39:18Z` as the archive audit clock. The December 2
report SHA-256 is
`ed8a6ce3b376452749853fd2ddc4e6f6ff138cde4eeb881771836be2f1dbee46`.
The December 4 report SHA-256 is
`81f5967ba1ea820f2010d542374395abe4f2f99713f06c7199e377342d296c0c`.

#### Frame commit receipts for opening candles

The opening recorder can retain the local sync return time and
byte boundary for each scoped raw frame. The candle audit checks
the ordered commit entries against the original frame bytes,
receipt times, live cutoff prefix and first complete opening grid
where those receipts are present. It then assembles a separate
view using the frame commit clock. A bar or revision enters that
view only after its frame's sync has returned.

In the synthetic boundary test, the final minute arrived exactly
at the candle close. Its sync returned one microsecond later.
The receipt view was ready at the close and the disk view
became ready at the following microsecond. A commit entry with a
changed byte offset failed verification. The new frame receipts
are enabled on the scheduled December 7–10 full-opening captures
and the December 11 45-minute capture.
[Recorder](../scripts/probe_alpaca_stream.py) · [Candle audit](../scripts/audit_iex_opening_candles.py)

The December 4 live preflight observed the 2:46–2:47 p.m. Eastern
minute. It verified two initial bars and both frame commit receipts.
The local sync returns followed receipt by 0.485 ms and 3.913 ms.
This preflight covered one regular-session minute. The scheduled
opening captures remain pending. The preflight manifest SHA-256 is
`dbbcbe7a5bd28ecbfcfa0195c81e2af4474fbb0f35a1008e7787d4de72ea9872`.

### Direct exchange-status receipts through the opening cutoff

The opening probe can retain trading-status frames on the same IEX
connection as initial and updated minute bars. At 12:46:58.123345 UTC
on December 4, Alpaca acknowledged all three channels for SPY and XLF.
The private acknowledgement receipt SHA-256 is
`2b06462945e54ae5f3bccac17fcb9b4222a6d1e2a06457527d985ca6accd95da`.
[Alpaca trading status](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#trading-status)

The verifier projects the latest observed exchange status at the
10:00 a.m. Eastern cutoff from the timestamped frames. It also projects
the status from the separately verified file prefix committed by that
cutoff. The synthetic checks retained a halt recorded before the
cutoff, used the later resumption only at the later receipt clock, and
left status unverified after a new subscription until it received its
own status message. Another fixture received a resumption at the cutoff
and committed its frame one microsecond later. The receipt-time view
showed the resumption and the committed prefix still had no status.
[Opening receipt tests](../tests/test_alpaca_stream_probe.py)

These reports describe exchange-status receipt coverage. Each also
records whether the subscription remained continuous. The five scheduled
opening captures on December 4, 7, 8, 9 and 10 now request all three
channels at their existing start time. Both deployed verifiers reproduced
the December 2 receipt. The December 4 market capture confirmed the
status subscription and received zero exchange-status messages. Both
symbols had unverified exchange status at 10:00 a.m. Eastern.

#### Observed connection interruptions

The capture manifest now timestamps each interruption seen by the
collector on a status-enabled run. At the observed UTC time, both
receipt-time and committed-prefix views clear any exchange status
from that connection. A later subscription acknowledgement starts a
new interval. Its exchange status remains unverified until a new
message is received within that interval. Earlier manifests that list
an interruption without a time can establish neither its relation to
the cutoff nor subscription continuity. The timestamp represents when
the collector caught the interruption.

The Mac preflight replayed the December 4 market capture and reproduced
four abstention checkpoints with CPython 3.14.6. A synthetic transport
failure tested the boundary one microsecond before the interruption,
at the interruption, at the subsequent acknowledgement, and at the
first fresh resumption. The capture, verification and status agents now
use one saved bundle with five original triggers each. The previous
bundle still verifies its original published report. A market-session
interruption on the new collector is pending observation.

The renewed status receipt SHA-256 is
`5b74d79bcdd14682fb353e5f1c2c61400f721666e3dd6602268ef4dad9edee31`.
The private deployment preflight SHA-256 is
`212d69a4e7695e391cf21f340866b2e5028bd01fec7179fa6a7257c5f939458f`.
[Opening receipt tests](../tests/test_alpaca_stream_probe.py)

#### Observe status before the IEX premarket session

The December 11 test opens a separate Alpaca IEX subscription at
7:20 a.m. Eastern and keeps it through 8:05. IEX documents an initial
status broadcast for its native feed before premarket trading. The
test records whether Alpaca delivers any corresponding XLF or SPY
messages. It archives raw status frames, verifies the subscription and
receipt clocks, and publishes the results after collection. A silent
stream leaves status unverified on that subscription. The later H1
reader uses its own connection evidence.
[Premarket status probe](../scripts/probe_iex_premarket_status.py) · [IEX native data specifications](https://www.iex.io/resources/trading/market-data)

### IEX quote receipts at opening minute boundaries

The 30-minute opening capture can request XLF and SPY quotes on the
same IEX WebSocket as initial bars, updated bars, and exchange status.
It preserves the original quote frames and local receipt times in
`quote-frames.jsonl`. The bar archive still records its durable
prefix at 10:00 a.m. Eastern. The separately buffered quote archive
is flushed at capture end. Quotes in a mixed frame appear in both
archives, and the verifier checks that the raw envelopes agree.
[Alpaca subscription and connection limits](https://docs.alpaca.markets/us/docs/streaming-market-data#connection-limit) · [Quote schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#quotes)

For each completed minute, the quote verifier requires an event
strictly before the boundary and a local receipt at or before it.
It reports the newest visible two-sided book's age in nanoseconds
and whether that event came from the minute that just completed.
Competing books at the newest timestamp and one-sided books get
separate statuses. An observed event stamped after its receipt
leaves the quote clock unverified. The report describes receipt
coverage. The quote freshness limit remains open.
[Receipt coverage verifier](../scripts/opening_quote_clock.py)

Alpaca acknowledged all four channels at 16:06:45.770043 UTC on
December 4. A real single-minute check from 11:10 to 11:11 a.m.
Eastern verified both bars and found a two-sided quote for each ETF
by the boundary. The last visible quote event was 75.851 ms old
for SPY and 88.052 ms old for XLF. The verifier checked 8,373 raw
frames carrying 22,362 quote messages across the capture setup,
measured minute, and grace period. There were no quote events
stamped after their receipt.

The deployed verifier reproduced the transport receipt
`82bb22fe7d306c8a10e0fdf48f4a1b9117d073b264fbed8f819b59ebe8b9bef8`
and the original December 2 and December 4 opening verifications.
The installed capture will request quotes at the existing 9:29 a.m.
Eastern start for the remaining December 7–10 observations. The
verifier and status report remain scheduled for 10:03 and 10:08
a.m. Eastern. Full-opening quote coverage awaits those captures.

#### Comparing original receipts with later IEX quote history

The reconciliation queries the same symbols, feed, and half-open
event window as the stream evidence. It checks the retained stream
verification and rebuilds the receipt-visible book at each boundary.
It compares this with the latest book on the historical event
clock. For historical winners that were newer, it distinguishes a
matching stream receipt after the boundary from a book absent from
the capture. Both sources retain their original clocks.
[Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1) · [Reconciliation script](../scripts/compare_iex_opening_quotes.py)

At 11:11 a.m. Eastern on December 4, both sources identified the same
timestamp and book for each ETF. The historical response matched
10,065 SPY records and 1,462 XLF records from the stream. The stream
carried 46 additional copies for SPY and one for XLF. Each extra copy
matched a record present in history. There were zero historical-only
records in this minute. The reconciliation receipt SHA-256 is
`0c4ae295434974f3ef6bc3b354c491a8edf49cb96c926f23bd3974d8d43dde16`.

A synthetic fixture distinguished a historical quote received
after cutoff from a historical quote never observed by the
collector. A separate 30-minute fixture compared both symbols
across 60 boundary checks with 360,000 matching quote records in
5.77 seconds. These checks cover the comparison procedure and local
runtime. The scheduled market-opening comparison will run at
10:29 a.m. Eastern on December 7–10, after the original verification.

```sh
uv run --no-sync python scripts/compare_iex_opening_quotes.py --preflight
```

#### Quote books after a subscription interruption

The independent connection audit assigns each quote to the most
recent subscription acknowledgement visible at its receipt time.
An interruption clears the quote book for both symbols at that
cutoff. A later acknowledgement starts a separate subscription, and
each symbol needs a quote on that subscription before its book
appears again. A quote strictly inside a recorded outage invalidates
the audit. A capture with an interruption and no failure clock gets
an unverified result. Any reconnect still fails continuous coverage.

```sh
uv run --no-sync python scripts/verify_alpaca_stream.py \
  --session 2026-12-07 --minutes 30 --audit-quote-connections
```

The command publishes `quote-connection-audit.json` separately from
the normal verification. An interrupted fixture showed books for both
ETFs before the failure. After a new acknowledgement, only XLF
regained a visible book when its first fresh quote arrived. The
retrospective one-minute December 4 transport check reproduced both
original books and recorded a single subscription for 3,163 XLF and
19,199 SPY quote messages. Its private connection audit has SHA-256
`3eed5227d15e7ed12b564f0320b8bc68921e9ed9d0a60c4c7b0b5cf7a068b967`.

The December 7–11 Mac schedule now runs the connection audit at
10:13 a.m. Eastern Monday through Thursday and at 10:28 a.m. Friday.
The combined report reads that result only after its separate
publication, ties it to the original capture manifest and replays
the quote evidence. It lists the boundary states and the count with
two-sided books. An interruption still yields unverified continuity.
Reports from before this option replay with their original scope.

```sh
uv run --no-sync python scripts/check_opening_research_receipts.py \
  --session 2026-12-07 --include-quote-connections
```

The native 30- and 45-minute fixtures both withheld the branch before
publication, replayed one disconnected boundary, and reproduced the
retained combined report. Twelve earlier reports reproduced exactly.
Two earlier reports still fail replay in the same sections reported by
their prior readers. All five audit launches and five combined-report
launches were verified in launchd. The market observations are pending.
The private `quote-connections-launchd-20261205T190424903914Z.json`
receipt has SHA-256
`947ff8ad7d629c6ddd42232d63c98bcf29d375c0d7fd82f8e9b0e6524148794d`.

#### Replaying the first two opening preflights

The December 4 17:03 UTC report covered the four December 7–10
sessions before candidate context was added. The 17:39 UTC report
also covered the December 11 candle replay. The historical SIP bar
comparison and candidate context sections were added later. Both
original Mac readers reproduced their saved report sections before
the current reader was updated to respect those scope boundaries.

The updated readers collectively reproduced all 14 archived reports.
All saved reports retained their original bytes. The Mac report jobs
keep their December 7–11 launch times. The two recovered reports
contain pending observations from their original preflight clocks.

The private `historical-opening-report-scope-20261205T190823503574Z.json`
receipt has SHA-256
`0d2c29c4721e8d219fb4cf307dc76189e62dc8d54fe25eb31d56f64a318467d8`.

### Scheduled observation receipts

For December 7–10, the separate delayed SIP tape starts at
9:44 a.m. Eastern. It records the first ten exchange minutes and
the auction job starts at 9:45 a.m. for a request at 9:46:05 a.m.
The 10:05 a.m. audit
reconstructs the receipts available at the 9:50 and 9:55 delayed
cutoffs. Its archive has a separate ten-minute path.
[VWAP reference receipt checks](../research/reviews/2026-12-04-opening-vwap-definition.md#receipt-coverage-at-two-five-minute-reference-boundaries)

The local opening research receipt check runs at 10:45 a.m.
Eastern on December 7–10. It replays the published delayed SIP
reference audit, the opening IEX quote verifier, and the
same-feed historical quote comparison. The report shows auction
identity and missing minutes at each delayed cutoff, verified
IEX two-sided coverage alongside the opening-bar cutoff result,
and counts of agreements, disagreements, and late receipts in
the historical comparison. A verified comparison can contain
disagreements. An IEX quote receipt can verify while the final
bars were still pending at 10:00.

Before each source job's scheduled start, its status is pending.
After that start, the report distinguishes absent receipts,
incomplete evidence, and evidence that fails verification. The
status check makes no market requests. The retained December 4
preflight lists all twelve future receipts as pending. Scheduled
runs write timestamped summaries under
`data/quarantine/opening-research-receipts/` in the private observer
archive.

The `opening_context` section verifies the archived Cboe VIX9D and
VIX pair and Treasury 2-year and 10-year pair for December 7–11.
It also verifies the New York Fed SOFR and EFFR pilots for December 7 and 9.
All three use the 10:00 a.m. Eastern decision cutoff, including on
December 11 when the separate IEX quote archive spans 45 minutes.
Read each candidate's status alongside its source evidence. The
summary distinguishes a verified pair by cutoff, a late pair, a
pending or missing pair, an archive that fails verification, and
a date outside the candidate's scheduled pilot. Its rows contain
archive timestamps and checksums where the source recorded them.

The December 9 report also includes the weekly NFCI risk release
pilot. The Chicago Fed publisher drives the candidate's status.
The report gives ALFRED its own status and keeps both receipt clocks.
If both sources provide the December 4 reference week, their
first locally observed values are compared for agreement.

The December 9 funding observer requests the December 8 effective
date. Its local scheduler has 9:40 and 9:57 a.m. Eastern captures
and a 10:08 review if the expected pair missed the cutoff. The
10:45 a.m. report adds a joint coverage result for Cboe, Treasury,
NY Fed funding and the Chicago Fed NFCI risk release. All four
must have verified local receipts by the inclusive 10:00 cutoff.
The joint clock is the latest of those four availability times.
[New York Fed reference rates](https://www.newyorkfed.org/markets/reference-rates) · [Chicago Fed release calendar](https://www.chicagofed.org/research/data/data-release-calendar)

The December 5 preflight started the funding job outside the
observation window and exited zero. The deployed reader reproduced
the earlier December 9 preflight with its original funding scope
and the new one with all four sources pending. The new private
report has SHA-256
`bc4bcf428424d1c635ba04d855896e904c9d9a92e4d29d510e59d3a8b18d09e7`.

The December 11 opening report also checks two dated H.4.1 releases,
December 3 and December 10. Each has its own Wednesday reference
week and must supply both Table 1 weekly averages. The job polls
December 10 at 4:26 and 4:35 p.m. Eastern around the Board's scheduled
4:30 release. Conditional retries are at 6:05 p.m., 9:55 a.m.
the next morning, and 10:08 a.m. for the post-cutoff review. The
later of the two first verified local archive times governs
coverage at the 10:00 a.m. Friday cutoff.
[Federal Reserve December release calendar](https://www.federalreserve.gov/newsevents/2026-december.htm)

The December 5 preflight verified the December 3 document for the
week ending December 2. The collector's scheduled path exited zero
outside its window. The deployed reader reproduced the earlier
December 11 preflight and the new pending report. The new private
report has SHA-256
`873f0c3f82c8f84a05571a81b535ab4df4588e3ef1bf229301b253ace1236b92`.

For the December 8 opening, the Treasury observer also samples
the direct publication on December 7 at 3:24, 3:40, 3:55,
4:20 and 6:05 p.m. Eastern. The report retains the last verified
earlier curve before the first verified December 7 sample, when
both are observed. It records Treasury's publisher timestamp,
the manifest HTTP receipt and the verified local archive time.
Opening eligibility still uses the local archive time and the
December 8 10:00 a.m. cutoff. Treasury describes 3:30 p.m. as
the approximate quote observation time and says the curve is
usually available by 6:00 p.m.
[Treasury yield curve methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology)

On December 5, both deployed readers reproduced their earlier
report sections and retained the added candidate section. The
December 7 preflight recovered the verified Cboe and Treasury
pairs from manual observations. New York Fed was pending, and no
scheduled candidate capture had run yet. The December 11 preflight
showed Cboe and Treasury pending and the New York Fed check outside
its pilot. The scheduled reports run at 10:45 a.m. Eastern from
December 7–10 and at 10:53 on December 11.

```sh
uv run --no-sync python scripts/check_opening_research_receipts.py
```

To reproduce only the candidate section of a retained report,
pass that report to `--verify-context`. The command checks its
saved check and publication clocks, rebuilds the candidate
statuses from the matching archived receipts at that check time,
and prints the retained report's SHA-256. It fails if a candidate
section differs. The December 5 checks reproduced the December 7
and December 11 reports and the newly retained December 9 preflight.

```sh
uv run --no-sync python scripts/check_opening_research_receipts.py \
  --verify-context "/path/to/retained-report.json"
```

Use `--verify-report` to reconstruct every session section at the
saved check time and compare it with the retained report. The IEX
verification, IEX historical quote comparison, delayed SIP candle
replay and delayed SIP historical bar comparison each publish a
separate `*.publication.json` after writing the result. It binds the
result bytes to the local publication clock. A result whose
publication is unrecorded or falls after the check stays out of the
report. Historical page receipts still establish when the underlying
inputs arrived.

```sh
uv run --no-sync python scripts/check_opening_research_receipts.py \
  --verify-report "/path/to/retained-report.json"
```

On December 5, the private deployment loaded the updated publishers
and report readers under the existing eight job schedules. It replayed
the full December 7, 9 and 11 preflights. The subsequent market runs
remain pending. In scratch copies of real archives, all four derived
results were withheld one microsecond before publication and verified
at publication.

The December 4 power check found the Mac on AC with one-minute
idle sleep and a sleep assertion due to expire that morning. A
temporary user LaunchAgent now holds an AC-only sleep assertion
through 11:00 a.m. Eastern on December 10, fifteen minutes after
the final scheduled receipt check. The active assertion and its
expiration were verified in macOS and recorded under
`data/quarantine/power-readiness/`. The display can still sleep.
The jobs depend on the Mac remaining powered and the user session
remaining signed in. If the Mac sleeps, launchd can run a missed
calendar job on wake, after its market receipt window has passed.
[Apple scheduling documentation](https://developer.apple.com/library/archive/documentation/MacOSX/Conceptual/BPSystemStartup/Chapters/ScheduledJobs.html)

#### Post-range IEX quote receipts on December 11

The first 30 minute boundaries end at 10:00 a.m. Eastern. To
observe later boundaries on the same connection, the December 11
collector starts at 9:29 a.m. and retains quotes through the
10:15 a.m. boundary, with a 45-second capture buffer. December 11
is the next exchange session after the four scheduled 30-minute
captures. The extra fifteen minutes are an observation window.
The candidate's decision schedule is still open.

Independent verification runs at 10:18 a.m. and reports two-sided
quote coverage separately for the opening and the fifteen later
boundaries. At 10:46 a.m., a second check compares each boundary
with same-feed IEX history. The 45-minute files have their own
`opening-research-45m` directory. A temporary AC assertion through
11:00 a.m. was verified on the collection Mac. The three jobs are
loaded and their market runs are pending.

The synthetic capture supplied all 45 boundary checks. A SPY quote
received one microsecond after 10:01 stayed out of that boundary's
receipt view. The historical comparison identified it as a later
arrival. The deployed scripts also reproduced the real December 4
30-minute verification and transport comparison exactly.
[C2 observation window](../research/reviews/2026-12-04-failed-breakout-path.md#post-range-quote-observation)

#### Post-range H1 and C5 bar coverage on December 11

The same 45-minute capture records the first-published IEX bars and
the disk sync for each frame. At 10:53 a.m. Eastern, the existing
research receipt job will report H1's opening range and test-pair
coverage and C5's maximum contiguous lookback from 10:01 through
10:15. It reports XLF, SPY and their common minute grid, each at the
local receipt clock and at the verified disk commit clock. A missing
minute remains a gap. The audit uses the same window logic as the
historical coverage check.
[Historical H1 and C5 input coverage](../research/reviews/2026-12-04-trailing-average-crossing.md#input-coverage-on-the-approved-exploration-and-validation-dates)

The loaded 10:18 verifier pointed to an earlier deployed copy that
omitted the frame commit proofs. The verifier, quote-history
reconciliation and research status check now use matching copies
of the verification and quote replay code. A synthetic capture run
through the deployed scripts verified six bars in three committed
frames and all 45 quote boundaries. It recorded an unsupported H1
range and a one-minute C5 capacity at the first post-range boundary.
The deployed history check reproduced the single late SPY quote. A
separate fixture kept a bar visible at its exact receive cutoff and
out of the disk view when the sync finished one microsecond later.
The December 11 market observation is still pending.
[Scheduled receipt checker](../scripts/check_opening_research_receipts.py)

The 10:53 report also checks the XLF history required for H2 at
10:05, 10:10, and 10:15 a.m. Eastern. It records unobserved minutes,
minutes that became available after the cutoff, and the first time
the full history was present, using both local receipt and disk
commit clocks. The December 11 job is loaded with this scope.
[H2 input timing](../research/working-notebook.md#e498-check-the-five-minute-wick-inputs-at-their-original-clocks)

The December 11 report also records the exact XLF inputs for each
H1 crossing check from 10:01 through 10:15 a.m. Eastern. For the first
check it shows whether the full set had arrived or committed by
10:01:45, alongside what was visible at the nominal 10:01 cutoff.
The saved shadow decision still uses the nominal cutoff.
[H1 input timing](../research/working-notebook.md#e505-measure-when-h1s-exact-bar-inputs-become-available)

The December 11 report also checks whether a two-sided IEX XLF quote
arrived after the first H1 input set was fully committed. It requires
the exchange event and local receipt to follow the final required
bar commit on the same subscription, within the observer deadline.
This uses quotes received by the collector. Quote disk visibility at
the decision process remains unverified.
[H1 quote handoff](../research/working-notebook.md#e509-check-for-an-iex-quote-after-the-h1-bar-commits)

The independent H1 quote reader runs at 10:01 a.m. Eastern on
December 11. It records when it reads and syncs the required bar
frames and a subsequent quote, then confirms its own publication.
The opening report checks this observation against the completed
capture and distinguishes a verified on-time read-back from a late,
unpublished, or unreproduced one.
[Independent reader rehearsal](../research/working-notebook.md#e510-verify-a-later-h1-quote-from-a-separate-process)

During that reader window the collector flushes each new quote frame
and marks it with the connection's subscription receipt time. The
reader compares that marker with the published H1 checkpoint before
syncing the quote. A frame from a replacement connection or a frame
with no subscription marker leaves the observation unconfirmed. The
post-capture replay checks the same frame against the completed
subscription and interruption timeline.
[Connection rehearsal](../research/working-notebook.md#e526-bind-the-independent-h1-quote-to-its-connection)

The 45-minute collector also publishes an H1-specific committed prefix
for the 10:01 a.m. Eastern cutoff. The observation-only shadow reader
can record a decision when that prefix is published. Its 10:19 audit
checks both prefix receipts against the completed capture and full
frame commit chain. It also rebuilds the shadow decision using the
reader's recorded evidence time and keeps the result in the session's
`reconciliation/` directory. Missing or invalid records requiring
review exit 3 after the audit receipt is saved. A failed cutoff
publication is recorded separately in the capture manifest.
[H1 cutoff pilot](../research/working-notebook.md#e489-record-h1s-1001-input-cutoff-on-the-opening-stream)

The same receipt now records the quote archive prefix and the IEX
subscription and interruption clocks. Quote data becomes available to
the reader when the synced prefix's receipt is published. The reader
reports each symbol's quote age, usable bid and ask, spread, and
observed exchange status for the cutoff. The audit checks that prefix
against the completed quote archive. Live quote-age, spread, and
heartbeat limits are pending review.
[H1 market context](../research/working-notebook.md#e491-preserve-the-market-evidence-for-h1s-first-entry-check)

The collector also records replies to its existing WebSocket keepalive
on the same connection. The shadow record reports the latest reply age
and any pending ping at 10:01. A reconnect starts a new record. The
10:19 audit checks the saved prefix against the complete keepalive
timeline. A preflight outside market hours observed a confirmed reply
with no market messages. The scheduled market-hours run remains pending.
[H1 transport check](../research/working-notebook.md#e492-record-iex-keepalive-evidence-at-the-h1-cutoff)

The 10:01 shadow record now includes the observed entry blockers. It
checks the paired opening bar grid and the subscription, then looks at
XLF quote quality, exchange status, and whether a keepalive reply was
visible. When the observed checks are clear, the record waits for
review of the quote-age, spread, and heartbeat limits. The 10:19 audit
rebuilds these findings using the recorded evidence time.
[H1 market readiness](../research/working-notebook.md#e495-explain-entry-blockers-at-the-1001-cutoff)

The collector timestamps an observed connection failure before the
socket closes. If teardown or a new subscription crosses 10:01, the
saved cutoff still reflects the earlier interruption. The shadow reader
also requires a continuous IEX subscription from the open. A new quote,
exchange status and keepalive reply after reconnect can describe the new
connection, but the entry stays blocked at the scheduled cutoff. Earlier
shadow decision formats continue to reproduce with their original rules.

The H1 reader must confirm it can read the decision and its publication
marker by 10:01:45 a.m. Eastern. It saves a separate receipt binding
both files to that confirmation time. The 10:19 audit can reproduce
the decision and still require review because processing finished late
or because publication was confirmed late or left unconfirmed.
[H1 decision deadline](../research/working-notebook.md#e497-enforce-the-opening-decision-deadline)

The 10:53 a.m. Eastern research report also replays the retained H1
audit at its original check time. A late decision, missing audit, or
failed audit verification remains visible alongside the opening quote
status. The job saves the report and exits 3 for an H1 audit requiring
attention.
[H1 operator report](../research/working-notebook.md#e499-surface-the-h1-deadline-result-in-the-opening-report)

The retained H1 audit and the 10:53 report show the collector's
checkpoint publication clock alongside the reader's evidence check
and deadline. A late checkpoint requires review independently of the
decision outcome. When the checkpoint is missing, the audit can
identify a recorded publisher failure from the matching capture
manifest. The report can still replay earlier audit receipts.
[H1 handoff rehearsal](../research/working-notebook.md#e501-trace-the-collector-to-reader-handoff-in-the-opening-report)

#### December 11 H1 cutoff readout

The 10:53 a.m. Eastern opening report includes an H1 readout linked to
the 10:01 decision. It shows the first complete XLF bar commit, the
saved decision or abstention, the independent quote read-back through
10:01:45, and whether the paper-account receipt arrived at the decision
cutoff. It also replays the premarket status experiment and the later
paper-quote comparison at their own publication clocks. Those observations
carry their evidence hashes. The 11:00 operator check requires and replays
the readout. A verified readout confirms the sources and clocks. The
decision and account fields retain their own statuses.
[Readout rehearsal](../research/working-notebook.md#e529-join-the-december-11-evidence-at-the-original-clocks)

A read-only job summarizes quote age and spread from the completed
IEX archive at 10:09 a.m. Eastern on December 7–10 and 10:21 on
December 11. It requires the published quote verification and records
the result alongside the capture as `quote-market-conditions.json`.
The 45-minute report includes the 10:01 boundary and the fifteen
post-range minutes. The scheduled market results are pending.
[Quote-condition measurements](../research/working-notebook.md#e496-measure-quote-age-and-spread-from-received-books)

The same job publishes a companion `quote-market-conditions-paper-quote.json`
that measures the existing paper drill's two-second quote age and
10-basis-point spread limits together. It records which limit excluded
each second or whether the latest book was unusable. The report binds
the original quote-condition receipt by its digest. The existing paper
drill gets a separate REST clock observation. Its five-second clock
limit has a different meaning from the age of an IEX WebSocket Pong.
The live limits remain unreviewed.
[Joint quote and transport evidence](../research/working-notebook.md#e527-compare-paper-quote-limits-and-measure-the-iex-heartbeat-cadence)

#### Deployment preflight for December 6–11

The preflight imported 55 distinct Python entry points referenced by
65 loaded LaunchAgents with calendar entries in this window. It used
each job's working directory and configured Python import path. This
checks that the installed scripts and their imports resolve. Market
collection, account entitlement and scheduled execution each have
their own evidence. The `research-launch-preflight-v1` receipt records
the check started at `2026-12-05T03:42:40.525358Z` and has SHA-256
`c48ca73b9ac80606c913af4994408fe31f198a374066bdf64b6f17a53a3aac7b`.

The deployed quote-agreement reader imported successfully and then
rejected the synthetic 45-minute verification because its local
verifier omitted the commit fields. The quote-agreement and C3 mark
replay directories now use the same verifier as the December 11
producer. The installed quote-agreement reader replayed all 45
synthetic boundaries, including 15 after the opening range. The C3
reader accepted the same verification and reported the fixture's
incomplete bar capture. The updated readers also reproduced the
December 4 regular-session quote preflight and the late opening
bar mark from the real 30-minute archive, respectively.

#### Loaded opening schedule for December 7–11

The December 5 preflight matched 86 calendar triggers across 23
loaded jobs to their installed plists, exchange opens, and observer
windows. It checked the job arguments and Python entry points under
the private forward archive. The scope includes the IEX stream and
history, delayed SIP references, combined receipt reports, and Cboe,
Treasury, funding-rate, NFCI and H.4.1 context observers. Launchd
uses the Mac's Pacific time zone. The exchange sessions and observer
cutoffs below use Eastern time. The auction launch row reflects the
subsequent scheduler update.

| Scheduled event | December 7–10 | December 11 |
| --- | --- | --- |
| IEX capture starts | 9:29 a.m. | 9:29 a.m. |
| Delayed SIP trade tape starts | 9:44 a.m. | 9:44 a.m. |
| Delayed SIP auction job launches | 9:45 a.m. | 9:45 a.m. |
| Delayed SIP capture deadline | 9:55:45 a.m. | 10:00:45 a.m. |
| Market context cutoff | 10:00 a.m. | 10:00 a.m. |
| IEX capture deadline | 10:00:45 a.m. | 10:15:45 a.m. |
| IEX verification launches | 10:03 a.m. | 10:18 a.m. |
| IEX quote connection audit launches | 10:13 a.m. | 10:28 a.m. |
| Delayed SIP audit launches | 10:05 a.m. | 10:05 a.m. |
| Delayed SIP candle and bar comparisons launch | — | 10:07 and 10:09 a.m. |
| IEX historical quote comparison launches | 10:29 a.m. | 10:46 a.m. |
| Combined report launches | 10:45 a.m. | 10:53 a.m. |

The auction request targets 9:46:05 a.m. and must start by
9:46:10 a.m. The IEX verifier is scheduled two minutes and
15 seconds after its capture deadline on each date. The Mac was
on AC power with the collection sleep assertion active through
11:00 a.m. Eastern on Friday, seven minutes after the final report
launch. Market receipts and on-time job completion remain pending.

The private `research-launch-preflight-v1` receipt
`opening-calendar-20261205T122015625177Z.json` records the UTC
schedule, entry point and plist hashes, and timing margins. Its
SHA-256 is
`12b9679b8e43c47703470b01f5f1acd1953fe517fdf8f7e347f34735c7e1316b`.

The original auction schedule allowed ten seconds through process
startup. Both auction jobs now launch at 9:45 a.m., allowing 70
seconds to reach the latest request start. The collector waits for
9:46:05 a.m. and still checks the response against 9:46:50 a.m.
A simulated early launch called the provider fixture at the scheduled
request time. Both installed collectors reproduced the December 4
auction receipt. The live check confirmed the five revised triggers.
The private `auction-launch-margin-20261205T122322637114Z.json`
receipt has SHA-256
`f786110700a796a339d14a8ce1b586bf0739bd54c7943452dfe2ef6fb70bc3ae`.

#### Select IEX opening attempts by their recorded clocks

The scheduled verifier, quote connection audit, historical quote
comparison and combined reporter use the same attempt selection. An
empty attempt directory carries no recorded start. A start receipt
becomes visible at its own timestamp and identifies an unfinished
attempt until a completed manifest is visible. Two visible attempts
still block verification. The verifier and the quote comparison also
check that the manifest they use matches the one selected at the
start of the check.

The native 30-minute verifier reproduced the December 4 receipt in a
scratch copy with an empty attempt directory present. The 10:00 a.m.
bar decision remained blocked by late input. A separate synthetic
45-minute run verified the capture, published the connection audit
and reconciled historical quotes against the same manifest. A second
recorded start made the connection audit fail. The refreshed combined
readers reproduced all 14 retained opening reports and their hashes.

Seven Mac jobs loaded the refreshed entry points with all 21 calendar
triggers preserved. The live December 7–11 observations remain pending.
The private receipt `opening-clocked-attempts-20261205T194211269414Z.json`
has SHA-256
`9ce8854c99f0f23eca8bf22ccb7c8ac970171ac917f592884a69f2f703cf460c`.
[IEX verification](../scripts/verify_alpaca_stream.py) · [Historical quote comparison](../scripts/compare_iex_opening_quotes.py)

#### Require completed observed bars at the opening cutoff

An observed bar is eligible only when its receipt falls between the
minute end and its recorded availability. The live cutoff prefix and
the independent verifier apply the same rule. Premature frames remain
in the raw archive and cause an incomplete capture. In the 30-minute
fixture both final bars arrived one microsecond before their end. The
verifier retained all 60 deliveries and counted 29 eligible bars per
ETF on both the receipt and committed-prefix clocks. A 45-minute
fixture likewise retained all 90 deliveries and classified the capture
as incomplete.

The native verifier reproduced the December 2 and December 4 receipts
from their original frames. Five scheduled opening jobs use the new
versioned bundle and retained all 17 calendar triggers. Earlier bundles
remain available for source-bound replay of their reports. The new
reporter fingerprints the shared bar-receipt check. The prospective
checks are pending. The private `deployment-20261205T203824348621Z.json`
receipt has SHA-256
`3174c66d1fc7f14d764625814c803fa07f593796c59cb2087646ce15c8dde58a`.

#### December 11 delayed VWAP close receipts

A separate delayed SIP job at 9:44 a.m. Eastern subscribes to both
trade and minute bar channels through 10:00:45 a.m. An independent
auction job starts at 9:45 a.m. and targets 9:46:05 a.m. At 10:05 a.m.
the audit reconstructs the two trade reference cutoffs and checks whether the
five minutes for each candidate close had arrived by 9:55 and 10:00
a.m. It records late and duplicate bars in the separate
`comparison-15m` archive. The December 4 preflight acknowledged
both symbols on both channels and observed bar arrivals after the
nominal cutoff. The December 11 jobs are loaded and pending.
[Completed closes on the delayed clock](../research/reviews/2026-12-04-opening-vwap-definition.md#completed-closes-on-the-delayed-clock)

The 10:07 a.m. read-only replay assembles the two five-minute
candles from the verified minute frames. It checks the original
scheduled close and the end of capture. A candle requires one
positive-volume bar for every minute. It becomes available at the
last component's receipt. The retained `candle-replay.json` records
the availability clock and a digest of the component observations.

The 10:09 a.m. historical SIP comparison audits the ten
constituent minutes used by the two candles, for both symbols.
It verifies the same delayed SIP capture and compares the seven
bar fields against a single later raw SIP request. The report
records late and ambiguous stream receipts independently from
historical field differences. The December 4 preflight verified
ten exact bar matches and ten receipts after their respective
nominal delayed cutoffs. The December 11 run is pending.
[Same-feed minute comparison](../research/reviews/2026-12-04-opening-vwap-definition.md#same-feed-historical-minute-comparison)

The historical SIP collector also records response body arrival
and page handoff. A fresh December 5 query for the same five-minute
preflight window recorded one page and reproduced all ten bar pairs.
The body arrived at `12:55:08.040479 UTC` and the client handed off
the page at `12:55:08.040505 UTC`. The deployed report reader showed
the comparison as unobserved one microsecond before publication and
verified at publication. The earlier preflight and two saved
combined reports also reproduced. The Friday SIP comparison and
summary jobs are loaded at their existing times.

The private `sip-bar-body-clock-20261205T125501586835Z.json`
receipt has SHA-256
`da1dd83c3d0c2454071b040b5343368ef86499aca8b1c2fb97b142a0e72ed084`.

#### December 11 opening research summary

The read-only summary runs at 10:53 a.m. Eastern. It verifies the
delayed SIP trade and auction references, reconstructed candles,
historical SIP bar comparison, the 45-minute IEX quote record,
and the later IEX history comparison. The delayed SIP reports
must identify the same capture through its manifest checksum.
Candle inputs completed after the scheduled cutoff are marked
late. The summary preserves both historical bar agreement and
original SIP receipt delays. IEX historical differences are
counted separately for the opening range and the 15 later
boundaries.

The local job is loaded. The December 4 preflight reports all five
December 11 receipts as pending and makes no market requests.

A separate paper account recorder starts at 10:00 a.m. Eastern on
December 11. It uses the pinned Alpaca paper account and the existing
GET-only preflight. The 10:53 summary links the redacted receipt and
distinguishes a receipt visible by 10:01 from a missing, failed, or
late one. The account observation runs independently of the market
reader and reports cash-account eligibility as unverified.
[Paper observation rehearsal](../research/working-notebook.md#e521-check-paper-account-evidence-at-the-h1-cutoff)

```sh
uv run --no-sync python scripts/check_opening_research_receipts.py --session 2026-12-11
```

#### Opening report operator check

The scheduled publishers retain separate start and completion receipts.
The local operator job runs at 10:52 a.m. Eastern on December 7–10
and 11:00 a.m. Eastern on December 11. It saves its result under
`data/quarantine/opening-research-operator-checks/` in the private
runtime. Exit 3 identifies an absent start, missing completion, late
start or completion, unverifiable evidence, or a required section
that arrived late or otherwise needs review. The publisher's completion
receipt must be visible by the operator job's scheduled instant, even
when launchd starts the operator job later. A delayed SIP candle or an
H1 quote observation confirmed after its own cutoff is reported as a
late section of a completed report.
The retained check applies to the first visible attempt and preserves
its result when a later retry publishes.
[Operator rehearsal](../research/working-notebook.md#e504-detect-a-missing-or-unfinished-opening-report)

```sh
uv run --no-sync python scripts/watch_opening_research_receipts.py --session 2026-12-11
```

The scheduled Mac check exports its first result to
`data/quarantine/opening-research-operator-export/` and sends that
redacted export to SV Pi over SSH using an existing trusted host key.
The Pi validates the export and records its own receipt time in a
private inbox. An identical retry preserves the first receipt time.
The Pi timer checks its own inbox at 10:54 a.m. Eastern on December
7–10 and 11:02 a.m. on December 11. Missing, late, invalid, and
received results that need attention exit 3 in the Pi service journal.
When the timer resumes after a missed slot, the service checks every
due session without a saved check. Its first result for each session
is kept under `~/.local/share/tradingbuddy-opening-operator/checks/`.
The record includes the scheduled and actual check times. A check
that runs after its scheduled minute requires review even if the
export reached the Pi on time. A late delivery remains visible in
the inbox alongside the first check.
The authenticated transfer rehearsal used a synthetic export and a
separate temporary inbox. Scheduled market-hours transfers are pending.
[Independent observer rehearsal](../research/working-notebook.md#e514-deliver-the-opening-check-to-sv-pi) · [Missed timer rehearsal](../research/working-notebook.md#e515-catch-up-on-missed-pi-checks)

```sh
systemctl --user status tradingbuddy-opening-operator.timer
journalctl --user -u tradingbuddy-opening-operator.service
```

#### Historical quote verification and late receipts

The two scheduled IEX history jobs require the stream verification's
publication receipt before reading or fetching quote history. If the
verification process was interrupted before it recorded publication,
rerunning the verifier on the saved capture records the recovered
verification at its actual publication time. The combined reader
requires the history comparison to have been published at or after
both the stream verification and the last historical page receipt.

A late comparison appears in a new read-only report. The scheduled
report remains reproducible at its original check time. To retain a
Friday recheck after publication, use the same session and add
`--retain`. The recheck reads the saved evidence without requesting
market data.

```sh
uv run --no-sync python scripts/check_opening_research_receipts.py \
  --session 2026-12-11 --retain
```

The deployed 45-minute rehearsal reproduced the comparison from
saved frames and historical pages. The original report time and
one microsecond before publication both showed the comparison as
unobserved. At publication all 45 boundaries verified, and a retry
preserved the same publication receipt. The four updated jobs matched
their ten loaded calendar triggers. Their readers reproduced four
retained preflights. Market runs remain pending.

The private `history-publication-controlled-20261205T122903148223Z.json`
receipt has SHA-256
`1594d7944e8a7d3d32370043a36aa1bdba2fb92d94a7c82c29dbf6c79ebac6f6`.
The linked `history-publication-loaded-20261205T122937221763Z.json`
receipt has SHA-256
`a8b4e95f6860b8311f5b3be674af75dabb7060756514b8ba95c3484bc625d47b`.

#### HTTP body receipt and page handoff for IEX history

The scheduled IEX history collectors now record when the complete
HTTP response body reaches the client. The client also records when
it hands the parsed page to the collector after any rate-limit wait.
The comparison retains both clocks per page. The combined report can
show the last HTTP body receipt when both symbol archives carry that
clock. It uses the comparison's recorded publication to determine
when the result becomes visible. An older archive can be replayed
from its recorded page handoff and comparison publication.
[Alpaca historical data response headers](https://docs.alpaca.markets/us/reference/stockbars)

In the deployed 45-boundary rehearsal, the final response body
arrived at `15:52:58.700000 UTC`. The client handed off the page at
`15:53:02 UTC` after the rate-limit wait. The scheduled `15:53 UTC`
view and the handoff-time view both reported the comparison as
unobserved. It verified at its recorded publication one microsecond
after handoff. Four updated jobs kept all ten of their triggers,
and the readers reproduced three distinct retained reports. Actual
market runs of the updated jobs remain pending.

The private `iex-http-body-clock-20261205T125119914606Z.json`
receipt has SHA-256
`86628a71ba0b04ee6a1507fd3f437d6e50d1a7d483d267123ebcb3a648139256`.

#### H.8 loan and deposit context for December 7–11

The opening reports use the dated December 4 Fed H.8 edition for
all five mornings. The next edition is scheduled for 4:15 p.m.
Eastern on December 11, after that day's 10:00 a.m. context cutoff.
Each report identifies its own session and cutoff and references
the same archived Table 2 verification. The reader checks the
Board response hash, release date, two Wednesday columns and local
verification clock. The H.8 row is a candidate observation kept
outside the joint funding and financial conditions check.
[Federal Reserve release calendar](https://www.federalreserve.gov/newsevents/2026-december.htm)

The installed reader withheld the actual receipt one microsecond
before `12:35:31.102232 UTC` on December 5 and verified it at that
instant. A new combined preflight reproduced all five sessions,
and the two deployed readers reproduced four earlier reports with
the candidate scope active at their original check times. Both jobs
kept their five calendar triggers. Opening market observations are
still pending.

```sh
uv run --no-sync python scripts/check_opening_h8_bank_credit.py --session 2026-12-11
```

The private `h8-opening-context-20261205T124042097960Z.json`
deployment receipt has SHA-256
`7190682727e4a9a091a6da908223debda11e2c244760aad95fef00340f1106b2`.
The combined preflight `20261205T124054531647Z.json` has SHA-256
`b12c2b3cb634e4bf1dd7a05825933e144e89e3098b2e8223bedcb0f319a3face`.

#### December 9 Treasury reopening award receipts

The December 9 morning report checks the November 10 issue and
December 8 reopening of nominal 10-year note `91282CRX1`. The observer
matches each date and its awards in TreasuryDirect's result index and
dated PDF. The report uses the later of the two first verified local
publication times. A result published after 10:00 a.m. Eastern is
recorded as late. This candidate is outside the joint funding and
financial conditions check.
[Treasury December 8 announcement](https://www.treasurydirect.gov/instit/annceresult/press/preanre/2026/A_20261203_5.pdf)

The observer is loaded for 1:05, 1:20, and 3:15 p.m. Eastern on
December 8, then 9:55 and 10:05 a.m. on December 9. Once it has a
verified pair, later invocations reuse the saved receipts. The
deployed preflight matched the November 10 result and withheld it
one microsecond before its recorded verification. The new combined
preflight shows the December reopening pending and reproduces from
the archive. Two earlier opening reports also reproduced.

```sh
uv run --no-sync python scripts/observe_opening_treasury_auction.py status
```

The private `treasury-reopening-dec09-20261205T130846922316Z.json`
deployment receipt has SHA-256
`803422a81cf5ebf1687863cea21b4e9986fe8f91352cc7807d24020b51492bc6`.
The combined preflight `20261205T130855797001Z.json` has SHA-256
`2dd2faf17788fc2d933ca08684a0425c6c8df2a462845af58aa78bfa6cec0c69`.

#### December 7 and 11 Treasury settlement-fails receipts

The opening reports compare the New York Fed's latest and dated
primary dealer exports for the November 25 and December 2 reference
weeks, respectively. Both publisher endpoints must provide matching
levels and published weekly changes for Treasury fails to deliver
and receive. The local publication of a hash-bound attempt sets
availability. The 10:00 a.m. Eastern cutoff includes equality.
[New York Fed primary dealer statistics](https://www.newyorkfed.org/markets/counterparties/primary-dealers-statistics)

Launchd loaded checks at 4:10, 4:20, and 6:05 p.m. Eastern on December
10, then 9:55 and 10:05 a.m. Eastern on December 11. The first two
checks bracket the publisher's approximate 4:15 p.m. update. Each
check retains its own pair of responses and distinguishes stale or
missing exports, disagreements, and matching values. The first
matching pair qualifies only when it was available by the cutoff.

The deployed reader reproduced the December 7 baseline and withheld
it one microsecond before its recorded verification time. The
December 11 preflight is pending the publisher update. Both new
opening reports and three previously retained reports reproduced.
The two report jobs kept their existing five calendar triggers.

```sh
uv run --no-sync python scripts/observe_opening_dealer_fails.py status --session 2026-12-07
uv run --no-sync python scripts/observe_opening_dealer_fails.py status --session 2026-12-11
```

The private `opening-dealer-fails-v1/prospective/deployment-20261205T132026285236Z.json`
receipt has SHA-256
`1d80944cbee2ead63a113cbffeab647dab1d759a6ea0649318b34ea1355a1afc`.

#### December 7 morning standing repo

The observer queries the New York Fed's dated repo results
for the December 7 morning operation. Launchd loaded checks for 8:28,
8:33, 8:42, 9:55 and 10:05 a.m. Eastern. The first check starts before
the 8:30 a.m. operation close. The later checks retain separate
responses for the same date, with the 10:05 check after the opening
cutoff. Each result becomes visible at the local publication of its
hash-bound receipt. An empty response and a published zero award
have different statuses.
[Standing repo schedule](https://www.newyorkfed.org/markets/repo-agreement-ops-faq)

The December 4 morning result was verified retrospectively on
December 5 at `13:33:24.272822 UTC`. The deployed reader withheld it
one microsecond earlier and classified it as late for the December 4
opening. The December 7 operation result is pending.

The December 7 opening report retains the first verified receipt time
and the latest verified result available by 10:00 a.m. Eastern. Later
responses appear in the audit trail separately. In the replay fixture,
an early award of $100 was replaced by $200 before the cutoff. The
opening kept $200 when a $300 revision arrived after the cutoff.

The deployed reporter reproduced three earlier opening reports and
its new December 7 preflight. The reporter and the collector kept
their four and five calendar triggers, respectively.

```sh
uv run --no-sync python scripts/observe_opening_standing_repo.py status
```

The private `opening-standing-repo-v1/prospective/deployment-20261205T133325493335Z.json`
receipt has SHA-256
`736e2cc2ce78c9917d962bd17bef23ba63785fdddbf0220553b2efbb9df0be4d`.
The report rollout receipt `report-rollout-20261205T133630473957Z.json`
has SHA-256
`45e3abf97c7a44ffb884f390dfc322b3d2b898c00ca45d3001c8bafc1f9b777b`.
The retained opening preflight `20261205T133634702010Z.json` has SHA-256
`70dab90ead026e214e421bdd2a5d21e0bb9408b21d66654f61f0386583fc8d2e`.

#### December 7 CFTC equity futures positioning

The opening report replays the Public Reporting Environment export
and dated HTML report for the December 1 E-mini S&P 500 futures-only
positions. Launchd loaded follow-up checks at 9:55 and 10:05 a.m.
Eastern on December 7. Each comparison retains both responses and
the local publication time. The opening uses the latest matching
comparison available by 10:00 a.m. Eastern.

A pre-cutoff discrepancy between the exports withholds the prior
comparison. If one export is unavailable and the other shows a
different version, the report also marks the input unverified.
An outage without a conflicting value leaves the previous matching
comparison eligible. Responses published after the cutoff stay
visible in the audit trail.

The deployed reader reproduced the verified December 7 baseline
at `13:49:48.452478 UTC` on December 5 and withheld it one microsecond
earlier. The new opening preflight and three earlier reports
reproduced from the archive. The opening reporter kept its four
scheduled triggers. The two December 7 comparisons are pending.

```sh
uv run --no-sync python scripts/observe_opening_cftc_positioning.py status
```

The private `opening-cftc-equity-positioning-v1/prospective/deployment-20261205T135512277046Z.json`
receipt has SHA-256
`8a1cf3d404cf965a772311d9a6d2478aeee4002c49255e146d0e079aebcfa352`.
The opening preflight `20261205T135515412849Z.json` has SHA-256
`24818a884090a5f5cabaedb70918b73cb2e7e58575432b1839caf72c86050c93`.

#### IEX quote agreement checks

The quote agreement check replays the same receipt window with
full-book and price-only agreement. The audit runs at 10:12 a.m.
Eastern on December 7–10 and at 10:22 a.m. on December 11, after
the IEX verifier. It reads the saved frames and records the
coverage result in `quote-agreement.json` beside the capture.
The local job is loaded. A December 4 regular-session preflight
verified all five boundaries and found agreement between the rules.
[Quote agreement in recorded data](../research/reviews/2026-12-04-failed-breakout-path.md#quote-agreement-in-recorded-data)

#### December 4 opening-to-late-day price marks

The SPY mark audit reproduced the prior official close, the late
10:00 a.m. IEX bar, and the IEX quote received before 10:00. A separate
collector captured the quote before 3:30 p.m. Eastern. The evening
summary at 6:50 p.m. kept the current official issuer close unobserved
after the issuer request encountered a connection failure.
[Price mark receipt audit](../research/reviews/2026-12-04-c3-price-mark-receipts.md)

The C3 corporate-action observer runs at 9:56 a.m. Eastern on
December 7–11. It retains State Street distribution responses and
Alpaca corporate-action pages. The audit records the latest
evidence visible at 10:00 a.m. separately from any later receipt.
[Corporate-action receipt scope](../research/reviews/2026-12-04-c3-price-mark-receipts.md#corporate-action-evidence-by-the-opening-cutoff)

The December 1 launchd job `org.tradingbuddy.observer-status` is
scheduled for 6:40 a.m. and 4:35 p.m. Pacific. Each run rebuilds
the opening result from the saved IEX frames, compares it with the
independent verifier receipt, and checks all due SIP archives. The
morning receipt marks December 1 SIP collection as pending until
its close buffer expires. The afternoon receipt includes that
session's coverage. Each receipt also records the launchd states.

The December 1 power check found the Mac on AC with its normal
one-minute system sleep timer and an assertion that expired before
the afternoon receipt. A temporary AC-only assertion now covers
through 4:45 p.m. Pacific. The private receipt is under
`data/quarantine/power-readiness/`. All 22 registered Huber account
deployment files also matched their bound hashes on December 1.

The December 1 `org.tradingbuddy.iex-regular-quote-freshness`
job makes one read-only request at 6:36 a.m. Pacific. It saves the
XLF and SPY quote response and runs the same rehearsal gate used
before the open. At 6:40 a.m. the status writer checks the raw
response hash and reconstructs the first gate result. The status
field `iex_regular_quote_drill` reports `fresh_under_drill_limit`,
`blocked`, or an unverified receipt independently of the opening
bar and SIP checks. The two-second age limit and the HTTP receipt
used as a heartbeat are rehearsal inputs. The raw response and
journal live under `data/quarantine/iex-quote-freshness/regular-session/`.

The December 1 job exited 0. Its real quote response contained XLF
and SPY observations 98.493 ms and 65.728 ms old at local receipt,
respectively. Both passed the two-second rehearsal check.

Once the opening check is due, `opening_iex.offline_no_trade_trace`
records three replay-only decisions at the first minute close,
second minute close, and capture deadline. Each record stores its
cutoff, the number and hash of visible bars, the missing bar slots,
and the reason for abstaining. A missing or unverifiable capture
contributes zero visible bars. A complete capture still produces
three abstentions under the observation workflow.

Read the dated JSON receipts in
`data/quarantine/observer-status/2026-12-01/` inside the private
deployment. The real `opening-20261201T144003669969Z.json` receipt
verified the four IEX bars, both regular-session IEX quotes and all
prior due SIP archives. It recorded zero, two and four visible
bars at the three cutoffs. The first two checkpoints abstained
because opening bars were unavailable. The deadline checkpoint
abstained because execution is disabled. December 1 SIP was still
pending at the morning check.

The scheduled `after-close-20261202T003506512055Z.json` receipt
verified December 1 SIP coverage at 4:35 p.m. Pacific. Across the two
due sessions, all four symbol snapshots and all six calendar quote
windows verified. December 1 contributed 390 regular minutes each
for XLF and SPY. The first 30 SIP bars for both symbols matched the
morning historical snapshots field for field. The first active
interval contained 67,995 XLF SIP quotes across seven pages and
passed the pagination check. The collection recovery and gap
checks exited 0. The registered account evaluator remained pending
at two of 126 calendar sessions.

In a separate test with copied November 30 SIP data and a synthetic
IEX capture, changing the saved IEX verification caused the installed
writer to exit nonzero while the SIP archive still checked out.

The no-trade trace exercise produced visible counts of 0, 2 and 4
from a complete synthetic capture. Without its verification
receipt, the installed writer recorded 0, 0 and 0 and exited
nonzero. Modifying a later bar in the test changed only the
deadline digest.

A separate launchd drill killed a process after it flushed one
synthetic IEX frame and before it published its capture manifest.
The installed status writer recorded `Killed: 9`, marked the opening
capture unverified, reported zero visible bars at each cutoff and
still verified the copied SIP warm-up archives. The drill receipt is
under `data/quarantine/observer-crash-drills/` in the private deployment.

### Offline halt rehearsal

The offline readiness journal commits a failed health check before
returning. A committed halt blocks new checks across process restarts
even if the stream comes back. The journal also rejects duplicate
decision IDs, a backward clock, and a missing, unreadable or wrong-run
database. Age limits are provided by each caller. The drill uses
synthetic examples with explicit test limits.

One process first passed a synthetic health check, committed a
disconnect halt, and was killed with SIGKILL. Two fresh processes
opened the same database with healthy data. Both were blocked, and
the four durable records were ready, halted, blocked and blocked.
The rehearsal does not run in the observer or call a broker. The
v0 execution stub remains disabled.

The synthetic order replay and shutdown reader also recover a writer
interrupted before SQLite commits. The drill forced a rollback
journal onto disk, then killed the process before commit. The next
read restored the committed partial fill and its cash reservation.
A retry committed the interrupted cancellation once. A separate
halt-journal case restored the existing shutdown and discarded the
interrupted shutdown record. Routine reads use SQLite's read-only
mode. SQLite opens the existing file writable when it needs to
roll back an interrupted write.

On first use, each journal commits its setup in a private staging
directory before publishing the final filesystem path. A process
killed before the first commit leaves that path available for a
retry. A process killed immediately after publication leaves a
readable journal. Concurrent initializers publish a single journal
and the other call receives `FileExistsError`. A killed process can
leave its private staging directory behind.

```sh
uv run pytest tests/test_halt_journal.py tests/test_synthetic_order_journal.py
```

Each readiness attempt now commits its health timestamps, age limits,
operator action and the blockers supplied by other gates in the same
transaction as the outcome. The audit command replays the decision
against the preceding journal events, including duplicate IDs and a
latched shutdown. It reports every attempt for the requested ID.
Use `--all-decisions` to audit a run in committed sequence, including
attempts with repeated IDs and scheduled shutdowns. This replays the
retained upstream evidence for every recorded decision. The report
identifies the journal sequence when a retained source disagrees.

The synthetic restart gate also accepts locally observed interruptions
for the selected exchange-status stream. An interruption becomes
visible at its receipt time. It invalidates the status scope until a
strictly later subscription acknowledgement. If a check sees that
interruption before a new acknowledgement, it commits a disconnect
halt even while its market-data heartbeat is fresh. A healthy sample,
new exchange status and a reconciled account leave that halt in force
when the journal reopens. An unlatched rehearsal with a later
acknowledgement still needs a status receipt from the new subscription
and a current account snapshot.

#### A pre-cancellation fill reported after shutdown

The synthetic order journal admits a late fill once its receipt is
visible if the fill occurred strictly before the cancellation and
passes the existing price, quantity and execution-clock checks. A
partial fill keeps the remainder cancelled with zero reservation. A
full fill records the completed position. A fill at or after the
cancellation's event time fails the check.

The operator status command still verifies a flat report against its
original account snapshot and journal cutoff. If the committed order
journal has advanced, the command exits 3 with
`order_receipts_after_shutdown_check`, suppresses the old account
quantities, and reports the newest receipt time. The stored flat report
remains available as a historical check. A fresh snapshot can confirm
the new account exposure.

```sh
uv run pytest tests/test_synthetic_order_journal.py \
  -k late_receipt_for_pre_cancel_fill_supersedes_flat_shutdown
```

The two offline cases replay a one-share partial fill and a four-share
full fill. They exercise the operator command before the late receipt,
after it, and after an independent account snapshot is retained.

#### A conflicting order receipt across restart

The synthetic order journal holds the first conflicting receipt for
the run. A redelivery that changes only when the same event was seen
keeps the original receipt. When the same ID carries different event
details, a fresh account check records `order_receipt_conflict` and
blocks new entries. The status command also flags an older flat report
and suppresses its account quantities. The prior decision remains
auditable at the evidence it originally saw.
[Conflict restart rehearsal](../research/working-notebook.md#e502-preserve-a-conflicting-execution-receipt-across-restart)

A follow-up for the saved broker order with the same cancellation time
can supply a previously absent cumulative fill quantity. If the count
exceeds the admitted fills, the account check returns
`cancellation_fills_incomplete` until the individual receipts arrive.
Two different explicit totals for that cancellation produce
`order_receipt_conflict` and invalidate earlier flat status. The
follow-up takes effect at its own receipt time.
[Cancellation fill rehearsal](../research/working-notebook.md#e523-reconcile-fill-totals-reported-separately-from-cancellation)

#### An explicit rejection after an unacknowledged instruction

An empty account snapshot leaves the instruction unresolved. An
explicit rejection moves a planned order to a terminal state when it
identifies the broker order and exact client instruction and reports
zero fills. The entry gate still requires a matching account snapshot
at or after the rejection receipt. A broker update or fill that
contradicts the rejection leaves a durable conflict for review.
[Rejection rehearsal](../research/working-notebook.md#e503-reconcile-an-explicitly-rejected-instruction-after-a-timeout)

#### Confirm proceeds from individual sell fills

An offline fixture can set `require_broker_order` and
`require_settlement_receipts`. In that mode every confirmed cash
release must identify a sell fill and its broker order, match its net
proceeds and due date, and be visible by the account snapshot. The
snapshot carries the cumulative set of confirmed releases for the
journal. Unconfirmed proceeds remain pending after a restart or a
calendar advance. The independent snapshot still has to match settled
cash, remaining credits, and exposure.
[Settlement rehearsal](../research/working-notebook.md#e506-release-settled-cash-one-confirmed-sell-fill-at-a-time)

#### Reproduce a synthetic readiness verdict

```sh
uv run python scripts/audit_synthetic_readiness.py \
  --halt-journal /path/to/halt.sqlite3 --run-id drill \
  --decision-id fault
```

```sh
uv run python scripts/audit_synthetic_readiness.py \
  --halt-journal /path/to/halt.sqlite3 --order-journal /path/to/orders.sqlite3 \
  --run-id drill --all-decisions
```

Exit status 0 means the archived gate result reproduced. A reproduced
block or halt also exits 0. Exit status 3 covers missing inputs,
missing decisions, an empty run, and inconsistent receipts. Journals
from before the upgrade can still record new attempts. The command
identifies older attempts with missing inputs and later attempts that
depend on that history.

For a synthetic entry decision, call `check_synthetic_resume` with the
run's Eastern `session_date`. This form applies the calendar window,
exchange status, and account reconciliation at one cutoff and writes
one entry verdict. A due shutdown commits first, even if the order
journal or account snapshot is unavailable. The reconciliation-only
form remains available for drills that exercise the exchange and
account gates independently.

For either restart audit, supply the order journal as well.
The command replays the exchange status and account reconciliation at
the original cutoff. It uses exchange messages and the account
snapshot visible then, the recorded snapshot age limit, and a hash of
the committed order history through that cutoff. New attempts also
retain the number of receipts used. The audit reads that prefix and
replays the cash projection from the same database snapshot. A
cancellation committed after a check may carry the same receipt time
as that check. It belongs to the next check's input and leaves the
earlier recorded decision reproducible. Older attempts follow their
original timestamp and hash rules. `source_status` reports whether
the available evidence verified.

```sh
uv run python scripts/audit_synthetic_readiness.py \
  --halt-journal /path/to/halt.sqlite3 --order-journal /path/to/orders.sqlite3 \
  --run-id synthetic-restart --decision-id fresh-account-state
```

The session gate retains the XNYS calendar version, Eastern
session date, UTC open and close, and scheduled shutdown deadline.
The due timer stores the same calendar evidence with the original
latch. The audit recomputes entry eligibility with the saved calendar
version and checks that a due decision has a matching preceding latch.
For a timer recovered after a missed deadline, it reports the actual
latch time and the original deadline. The source status is incomplete
when the original calendar evidence is missing or its software version
is unavailable. The entry audit verifies this calendar evidence together
with the exchange and account evidence for session-scoped decisions.

```sh
uv run python scripts/audit_synthetic_readiness.py \
  --halt-journal /path/to/halt.sqlite3 --run-id early \
  --decision-id shutdown:scheduled-2026-12-24
```

The freshness check uses two clocks. Data has to be available at
the decision cutoff, and its market event has to be recent. On
December 1 at 3:12 a.m. Pacific, Alpaca's latest IEX quote request
returned XLF and SPY events dated November 30. The HTTP receipt
was current, but the journal blocked the quotes as stale. A fresh
synthetic input on a reopened journal still returned `halt_latched`.
The raw response, receipt timestamps, journal and checksums are
in `data/quarantine/iex-quote-freshness/` inside the private
deployment. The two-second data limit and five-second heartbeat
limit are drill inputs, and the HTTP receipt stands in for a
heartbeat in this exercise. [Alpaca latest quotes endpoint](https://docs.alpaca.markets/us/reference/stocklatestquotes-1)

### Read-only paper account check

On December 1 at 3:15 a.m. Pacific, two consecutive reads matched
the account pin used by the separate supervised paper drill. Both
observations showed an active account with all three permission
flags clear, stable cash and buying-power fields, zero positions,
and empty order and fill history. The broker reported the regular
session closed, with a 6:30 a.m. Pacific opening. The checks use
paper endpoints and retain a redacted receipt in
`data/quarantine/paper-account-readiness/` under the private
deployment. [Alpaca paper account](https://docs.alpaca.markets/us/reference/getaccount-1)
· [Orders](https://docs.alpaca.markets/us/reference/getallorders-1)
· [Positions](https://docs.alpaca.markets/us/reference/getallopenpositions)

This establishes the account state on those two reads. The
supervised partial-fill and restart test remains pending. Run the
read-only check with the existing paper credentials and account pin:

```sh
uv run --no-sync --env-file .env python scripts/check_paper_account_readiness.py
```

The same read-only check repeated at 6:36 a.m. Pacific. The broker
clock reported the regular session open. Both snapshots again
matched with clear permission flags and no positions, orders or fills.

On December 2 at 7:11 a.m. Pacific, a GET-only rehearsal used the
separate supervised drill's market gate with the pinned broker account.
The gate passed on the open session and the account was still flat
with empty order and fill history. The private `supervised-preflight-*.json`
receipt binds the two drill source files by hash. The supervised
partial-fill recovery still requires an operator during the session.

Two more GET-only checks of the pinned account at 08:29 UTC on December 4
returned stable numeric `non_marginable_buying_power` and `multiplier`.
Both responses omitted `settled_cash`, `cash_withdrawable` and
`cash_transferable`. The read-only receipt records field status and
receipt times and keeps the settled-cash gate unverified. The account was
flat and had no fills. [Broker cash field review](../research/reviews/2026-12-04-equity-settlement-calendar.md#what-the-alpaca-paper-account-exposes)

#### Verify the supervised recovery journal

```sh
uv run --no-sync python scripts/audit_paper_recovery_drill.py
```

The audit reads the pinned account's local supervisor and intent
journals. It checks a single submission attempt, the broker observation
before SIGKILL, zero acknowledgements to the stopped executor, and two
committed post-kill recoveries. Both recoveries must match the saved
order and fill history. The partial-fill verdict requires a
`partially_filled` observation before the kill.
An unfinished sequence stays incomplete. Use the pinned Alpaca paper
account to check the current broker state against a complete journal:

```sh
uv run --no-sync --env-file .env python scripts/audit_paper_recovery_drill.py --verify-broker
```

The check matches the client-ID lookup against the account order list,
fill activities, position, and cash in two read-only observations.
Both observations must agree. The result carries the local source
hashes, a digest of the matching broker state, and redacted counts.
The account can still be verified as empty while the drill is awaiting
submission. [Order lookup](https://docs.alpaca.markets/us/reference/getorderbyclientorderid) · [Order list](https://docs.alpaca.markets/us/reference/getallorders-1) · [Fill activities](https://docs.alpaca.markets/us/docs/account-activities)

Pass `--fixture-dir` for a fake-broker rehearsal. The audit labels this
source synthetic and checks the actual request count in the fixture's
broker ledger. Both modes read the files under shared locks and report
their SHA-256 hashes without including the account or the broker ID.

### Inspect an offline IBKR cash update capture

Use `scripts/capture_ibkr_cash_updates.py` to collect one account
download from a local TWS or IB Gateway session with Read-Only API
enabled. Install the official IBKR Python SDK into the environment used
to run the command. Supply the configured TCP port, an unused nonzero
client ID, a private file holding the full SHA-256 of the expected
account ID, and the cash age limit for the check. The values in this
example are operator-supplied environment variables.

```sh
uv run --no-sync python scripts/capture_ibkr_cash_updates.py \
  --port "$IBKR_READ_ONLY_PORT" --client-id "$IBKR_READ_ONLY_CLIENT_ID" \
  --account-pin-file "$IBKR_ACCOUNT_PIN_FILE" \
  --max-cash-age-seconds "$IBKR_CASH_MAX_AGE_SECONDS"
```

The recorder subscribes only after the API handshake and a unique
account-pin match, then disconnects once the initial download finishes
or the attempt fails. It stores `callbacks.jsonl` and a timed redacted
`manifest.json` under `data/quarantine/ibkr-cash-account-downloads/` in
the private deployment. The manifest binds the callback digest, receipt
window and SDK version. Exit 0 means a current USD securities balance was
observed. Exit 3 means the observation is unverified. Account type and
cash available after reservations or settlement still require evidence.
[SDK installation](https://www.interactivebrokers.com/docs/tws-api/doc/install-the-tws-api-on-mac-os-linux) · [Connection verification](https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/verify-api-connection)

The audit reads a private JSON Lines capture with `received_at_utc`
and `callback` on every row. A local `subscription_started` record has
the account ID. `updateAccountValue` records have `account`, `key`,
`value`, and `currency`. `accountDownloadEnd` records have `account`.
A local `disconnect` record closes the current download. Retain the
account IDs privately and pass a separate file containing the full
SHA-256 of the expected ID. The report omits the account ID and the pin.

`--max-cash-age-seconds` sets the permitted local receipt age for the
check. `--as-of` can reconstruct an earlier observation. The default
balance key is `SettledCashByDate-S`, with `SettledCashByDate` available
as an explicit aggregate check. Status 0 confirms the pinned download
contained the requested, current USD balance. Status 3 means it could
not verify that observation. The check uses local receipt times, and
the result gives no account-type or order-reservation qualification.
[Offline cash rehearsal](../research/working-notebook.md#e507-reproduce-the-current-usd-settlement-balance-from-ibkr-callbacks)

The capture can also retain native `error` callbacks with an integer
`code` and native `connectionClosed` callbacks. A broker-server
disconnect invalidates the active cash download, even while the
local API socket is open. After a restoration notice, the audit
requires a new pinned subscription, a completed account download,
and the requested USD balance. Market-data farm notices leave the
cash check alone. The result includes the code and local clock of
the last account-relevant notice.
[IBKR error codes](https://www.interactivebrokers.com/docs/tws-api/doc/error/codes) · [Recovery rehearsal](../research/working-notebook.md#e517-withhold-ibkr-cash-through-broker-reconnects)

### Historical IEX and SIP coverage

The project uses IEX for live-data readiness and SIP for the registered
replay. On December 1 we collected separate raw IEX minute bars for XLF
and SPY on the original Huber training calendar, September 30, 2022
through September 27, 2024. The provider pages and manifests verified.
We compared calendar coverage independently for each feed. Alpaca
describes IEX as a single exchange and SIP as consolidated U.S. equity
data. [Alpaca Market Data FAQ](https://docs.alpaca.markets/us/docs/market-data-faq#whats-the-difference-between-iex-and-sip-data)

| Coverage check | SIP | IEX |
| --- | ---: | ---: |
| XLF regular minutes | 194,666 / 194,670 | 173,290 / 194,670 |
| SPY regular minutes | 194,666 / 194,670 | 191,208 / 194,670 |
| Both symbols have the first 30 minutes and the preceding session close | 495 / 497 full sessions | 199 / 497 full sessions |
| XLF entire regular session present | 500 / 501 sessions | 2 / 501 sessions |

The 199 matching IEX opening dates meet the bar requirement only.
The quote model also needs separate IEX targets. The full-session
account replay requires a complete minute grid for both instruments.
These counts show why access to an IEX stream alone cannot establish
readiness to run the registered SIP account strategy. [Account evaluator](../scripts/huber_account.py)

Recheck the archive from the checkout with
`uv run --no-sync python scripts/check_iex_training_coverage.py`.
Use `--fetch` with the configured Alpaca environment to collect either
missing IEX snapshot. The local coverage receipt is
`data/quarantine/iex-huber-training-overlap/coverage.json`.

The feeds also disagree on values when every required timestamp is
present. Using only the 199 dates with complete opening inputs and
preceding closes on both feeds and both symbols, we compared 5,970
opening bars and 199 prior closes per symbol at identical minute ends.

| Matched input | XLF | SPY |
| --- | ---: | ---: |
| Exact opening-minute closes | 2,011 / 5,970 | 687 / 5,970 |
| Median absolute opening-minute close difference | 0.5¢ | 2.5¢ |
| Median IEX-to-SIP volume ratio per matched opening minute | 2.52% | 1.51% |
| Exact prior-session closes | 86 / 199 | 22 / 199 |

The comparison uses raw prices and share counts. The dates were selected
by input coverage. The receipt also records open, high, and low agreement
and is bound to the existing coverage receipt. Reproduce it with
`uv run --no-sync python scripts/compare_iex_sip_opening_bars.py`.
The output is `data/quarantine/iex-huber-training-overlap/bar-value-comparison.json`.

### Fixed-clock IEX quote coverage

For the 199 days with both instruments' bar inputs, collect XLF IEX
quotes independently at 10:02 a.m. and 3:55 p.m. ET. Each request
covers five seconds. For each mark, examine the first quote at or
after the declared 250 ms or 1,000 ms delay. It must arrive in the
historical event record within another 750 ms, have positive depth
and prices, and lack a conflicting update at the same timestamp.
The archive records the first quote timestamp or the reason it
could not be used. These rules match the original quote coverage
check. No prices are compared across the entry and exit marks.

Run `uv run --no-sync python scripts/check_iex_quote_coverage.py`
after collection to verify the exact bar-coverage receipt and
each raw quote snapshot. For an interrupted collection, run
`uv run --no-sync --env-file .env python scripts/check_iex_quote_coverage.py --fetch`.
The second command reuses completed quote windows.

Alpaca returned all 398 windows. At 250 ms, 187 of the 199 dates
had eligible quotes at both marks. At one second, 192 did. Every
failure was outside the 750 ms wait. The receipt contains the
exact quote timestamps and snapshot checksums.

The separate IEX Huber training run uses the 187 eligible rows at
250 ms, with its own IEX bars, quote labels and fitted weights. Its
fit receipt lives with the IEX archive. Two independent invocations
reproduced the same ten coefficients and fit receipt in 26 iterations.
[IEX training protocol](../research/registrations/iex-huber-quote-fit-v1/protocol.md)

### IEX Huber validation

On the separately registered January 30–May 29, 2026 calendar,
79 of 83 sessions met the bar-input requirement and 75 also had
both IEX quotes. The frozen fit selected one date before the
quote check. That date lacked a usable quote pair, leaving zero
covered selections against the declared minimum of 20. The
result was inconclusive. Two runs reproduced the exact result.
The candidate remains offline. [IEX validation protocol](../research/registrations/iex-huber-quote-validation-v1/protocol.md)

The verified receipts are under
`data/quarantine/iex-huber-quote-validation-v1/`.
`coverage.json` identifies the bar and quote exclusions.
`result.json` links that coverage to the frozen fit and records
selections before checking the later quote.

### IEX missing-minute trade audit

In the same January 30–May 29 archive, 18 of 83 sessions had a
complete regular XLF minute grid. The other sessions were missing a
combined 434 minutes. For each of those 65 sessions, we requested the
first missing minute from Alpaca's historical IEX trade endpoint and
re-requested the exact one-minute IEX bar. All 65 bar requests were empty.
[Alpaca historical trades endpoint](https://docs.alpaca.markets/us/reference/stocktrades-1)

Twelve sampled minutes had zero trade reports. The other 53 had
182 reports in total, all marked `I` for odd lot. Alpaca applies the
strictest condition on a trade. Odd lots can contribute volume and
leave every price field unset, so these results are consistent with
its published bar emission rule. The counts describe the 65 sampled
minutes. No bars were filled in. [Alpaca market data FAQ](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

`data/quarantine/iex-huber-quote-validation-v1/missing-minute-trades/audit.json`
links to the checksummed raw trade pages. `bar-recheck.json` in the
same directory links to all 65 checksummed bar snapshots. Running
`uv run --no-sync python scripts/audit_iex_missing_minutes.py` rechecks
the trade archive locally.

## Research-to-forward feature parity

The hash-bound forward feature functions scored the approved historical
exploration and validation data with the registered fits. All three
arms reproduced their saved 328 exploration and 82 validation scores
exactly, for 1,230 matching arm-dates. Eligibility and positive-score
decisions also matched. The audit used only the examined research
splits and wrote nothing in the forward archive. Reproduce with
`uv run --no-sync python data/v1-opening-feature-parity/audit.py`.

## Full-length rehearsal

A scratch run used 126 examined training sessions from October 3,
2022 to April 3, 2023. The fixture injected archived SIP pages
through the normal collection and normalization path and published
252 verified snapshots. The primary observer produced its final
output, including the SPY-only arm. The signed-volume evaluator
reconciled all snapshot checksums and both control traces against
that output. The run used the deployed Python environment and a
temporary provider, clock window, and archive. It measured
operational readiness rather than strategy evidence. Reproduce with
`uv run --no-sync python data/v1-opening-structure-prospective/full_window_smoke.py`.

The full-length rehearsal also stopped the fixture clock after session
125. The observer recorded 250 snapshots and published no replay.
After advancing the clock to session 126, it preserved all 250
existing marker contents and modification times, collected only
the final two snapshots, and produced both final replay files.

The 3 p.m. job also runs the registered
[entry-cap sensitivity](v1-forward-entry-cap-sensitivity.md) after
both frozen replay files exist. The 126-session rehearsal reproduced
each original model trace before publishing the two lower-cap
comparisons in scratch storage. The deployed evaluator and loaded
LaunchAgent exited cleanly in the pre-start state. The sensitivity
has no effect on the frozen gates.

A launch-wrapper fixture injected a failure in the entry-cap job
after the signed-volume result was published. The next invocation
preserved the signed-volume file and reran only the sensitivity.
Once both results existed, further invocations skipped both.
Reproduce with
`python3 data/v1-forward-entry-cap-sensitivity/launch_smoke.py`.

The independent coverage checker is also scheduled for 3:30 p.m.
local time and on login. Its first actual background invocation
exited 0 with zero snapshots due. It writes `coverage.stdout.log`
and `coverage.stderr.log` in the private deployment. Misses may be
visible until the collector catches up, especially on login. This
job does not trigger a replay or affect any model gate.

For a readable summary after publication, run
`uv run --no-sync python scripts/report_forward_results.py` from the
checkout. It reports the frozen gate statuses, net, closed trades,
terminal halts, and lower-cap sensitivity when available. It checks
the hashes linking follow-up results to the parent replay. It
reports pending stages when files have yet to appear. A synthetic
result set exercised pending, partial, complete and mismatched
artifact states, and the deployed archive reported primary pending.

The 3 p.m. follow-up also publishes `forward-results.md` inside the
private deployment after both frozen replay files and the entry-cap
sensitivity exist. It validates the parent hashes and publishes
atomically. The launch-wrapper and publication fixtures verified
sequencing, retries and preservation of an existing report. The
loaded job exited 0 while waiting, with no report published.

The full 126-session rehearsal now also generates the final Markdown
from the actual fixture replay outputs. The report included all three
models, both controls, the recorded close counts and the entry-cap
comparison. The test used the exact reporter bytes deployed on the
research Mac, with redirected paths and fixture dates.

A separate missing-exit fixture removed the known XLF execution bar
from the archived November 4 provider response. The opening score and
entry decision matched historical replay, but the modeled position
could not be closed. The registered observer published
`unresolved_exit` and `risk_failed`, even with fewer than 20 closes.
The fixture used the deployed interpreter and a scratch archive.
Reproduce with
`uv run --no-sync python data/v1-opening-structure-prospective/missing_exit_smoke.py`.

The full-window rehearsal also ran the independent coverage checker
from the deployed source with fixture paths and dates. It verified
252 of 252 snapshots, then exited 1 and reported 250 of 252 after
one XLF marker was removed and one SPY checksum was changed. The
fixture restored both markers before the downstream checks.

The published report now shows the union of closed-trade dates
across the three models and each model's shared and unique date
counts. It checks that the closed events and distinct dates
reconcile to the account totals before publication. These counts
describe overlap, since distinct dates can still share a market
regime. The full 126-session rehearsal used the deployed reporter
and independently reconciled all overlap figures to the actual
fixture replay events.

The loaded 3 p.m. follow-up also runs the separately registered
decision-bid sensitivity after the original summary. Its evaluator
reproduced both historical original-sizing bid-cap traces and passed
the 126-session rehearsal with synthetic quotes on all fixture signal
dates. The deployed evaluator verified its bindings and exited cleanly
in the pending state. Its result is
`data/v1-forward-decision-bid/result.json` inside the private deployment.
See [the registered protocol](v1-forward-decision-bid.md).

A decision-bid recovery drill interrupted the second quote request
after the first snapshot completed. No comparison was published
during the failure. On retry, the evaluator preserved the existing
manifest contents and timestamps, completed collection, and published
the comparison. The separate LaunchAgent wrapper fixture confirmed
that a decision-bid failure preserves the earlier signed result
and Markdown, and retries only that final step.

## First scheduled session power check

On November 28, launchd showed all three forward jobs loaded with clean
last exits. The collector was waiting for November 30, the challenger
was waiting for the final primary replay, and coverage verified zero
of zero due snapshots. The Mac was connected to AC and idle sleep was
enabled. A temporary launchd job named
`org.tradingbuddy.first-session-awake` holds a macOS AC-only sleep
assertion until approximately 4 p.m. Pacific on November 30, after
the 2 p.m. collection and 3:30 p.m. independent coverage check.
The assertion is time-limited and preserves the system power settings.

The checkout coverage checker matched the deployed copy byte for byte.
An empty scratch archive returned success one microsecond before the
first due time and failed at 1:20 p.m. Pacific on November 30, naming
both missing XLF and SPY markers. For the scheduled 3:30 p.m. run,
the first-session success evidence is `2/2 due symbol snapshots verified
with complete minute coverage` in `coverage.stdout.log` and exit code 0
on `org.tradingbuddy.forward-coverage`. The pre-window `0/0` verifies
only that no snapshots are due.

## Calendar and scheduler alignment

The observer's first 126 exchange sessions match the explicit
November 30–June 1 window used by coverage and quote collection.
December 24 is the sole shortened session in the installed
calendar. Checking the installed schedule in Pacific time across
all 126 dates, including the daylight-saving transition, produced
these minimum delays after the close plus 20-minute deadline.

| Job | Pacific time | Minimum margin |
| --- | --- | ---: |
| Bar collector | 2:00 p.m. | 40 min |
| Quote collector | 2:30 p.m. | 70 min |
| Strategy follow-up | 3:00 p.m. | 100 min |
| Coverage | 3:30 p.m. | 130 min |
| Quote benchmark | 3:45 p.m. | 145 min |
| Huber quote evaluator | 3:55 p.m. | 155 min |

On November 28 all six jobs had active scheduler triggers and
last exit code 0. The deployed quote collector, independent coverage
checker, quote benchmark, and Huber evaluator matched the checkout
byte for byte. The deployed Huber fit matched its registered SHA-256,
and the temporary AC sleep assertion was active. No forward quote
manifest or Huber result was present. The schedule and pre-window
exit codes establish readiness. First-session evidence requires the
actual November 30 archive and coverage results.

## Coverage after a missed session

An empty scratch archive at the December 1 due boundary preserved
the November 30 gap. One microsecond before the boundary, the check
listed both missing November 30 symbol snapshots and all three
missing November 30 quote windows. At the boundary it listed both
dates, with 0/4 bar snapshots and 0/6 quote windows verified. The
checks failed as expected and created no archive directories. The
loaded coverage job includes the quote check. The bar and quote
collectors each iterate all due sessions, so their next run revisits
earlier missing archives.

A separate scratch test returned a successful provider response
with 389 of 390 regular-session XLF bars. The snapshot passed
checksum verification, and coverage rejected it with the exact
minute count. The frozen bar observer reuses an existing
checksum-valid marker, so this case differs from a missed run.
If it occurs in the live archive, preserve the original snapshot
and review a second retrieval before deciding how to handle the
gap in the registered evaluation.

The separate `org.tradingbuddy.forward-bar-gap-retrieval` job
checks for this case at 4:25 p.m. Pacific on weekdays through
June 1, 2027. It verifies the original files and repeats the same
raw SIP request for an otherwise valid partial session. The
second snapshot and `review.json` go under
`data/quarantine/forward-bar-gap-retrievals/` in the private
deployment. The original marker stays fixed. A completed retry is
reused, and a complete second grid remains available for review.

The December 1 drill removed one bar from a scratch copy of the
November 30 XLF series. Alpaca returned 390 of 390 expected
minutes on the second request. A repeat reused the new snapshot
without requesting data, and both the scratch and production
original markers retained their original bytes.

The final account summary now verifies bar coverage at publication
after the registered end date. If coverage fails, the Markdown
labels the strategy verdicts provisional and lists the exact
coverage diagnostics above them. The frozen replay logic and gates
are unchanged. A scratch publication test checked the end boundary,
complete coverage, and the provisional label. The deployed reporter
matched the checkout and reported pending before the window. Ruff,
format checking, and all 88 tests passed.

### Verify the snapshots used by the final report

The report reads result artifacts starting 20 minutes after the June 1,
2027 exchange close, including in preview mode. It matches the primary
and signed-volume snapshot grids, checks the hashes connecting all three
artifacts, and prints their SHA-256 hashes in the final Markdown. The
report checks every marked snapshot against the checksum used in replay,
then verifies the provider pages, minute grid and receipt clock. A
coverage or archive mismatch displays the affected date and symbol and
blocks both the strategy summary and Markdown publication. An identical
retry succeeds and preserves the first Markdown file.

The publisher independently checks each saved model verdict against its
frozen gate. Each account's closed trades must reconcile with unique
exchange sessions in the registered window. Signed volume must use the
same two control accounts and clear its strict incremental comparison
with the combined model. The report states that the completed-session
SIP evidence must be paired with local bar and quote arrival evidence
to judge whether an opening decision can run on time. Broker recovery
remains a separate prerequisite for paper operation.

In the scratch test, either of two intact XLF snapshots passed the
ordinary minute coverage check. Only the recorded snapshot passed the
report's archive check. The fixture also withheld malformed result bytes
at one microsecond before the release boundary and read them at the
boundary. A separate 126-session synthetic run used the deployed Python
environment and published the report at its fixture boundary with all
252 snapshots and 97,920 provider rows verified. The real archive
contains observations through December 4. The registered outcome remains
pending.
[Report command](../scripts/report_forward_results.py) · [Release and archive tests](../tests/test_forward_results.py) · [Publication recovery drill](../research/working-notebook.md#e518-gate-the-forward-summary-on-verified-market-data)

## Prospective release research coverage

The release research audit verifies source and market archives for
C20–C26 and C28–C29. It covers the full six-release crude-oil pilot and its
comparison sessions, the natural-gas comparison and weather context,
the Census retail and wholesale observations, Fed consumer credit,
and BLS productivity with NFIB context. The C25 check includes both
later IEX bar pulls and their comparison with the received opening
snapshots.

C26 adds Department of Labor edition checks on December 10, 17, 24 and
31. The two market pilots also verify the matched consecutive claims
editions and IWM/SPY snapshots. Each pilot retains paired opening minute
coverage and the claims pairs visible at 10:00 a.m. Eastern. A verified
publisher edition, a verified pair and market coverage each have their
own status.

The opening readout includes the exact claims values and citation IDs
from the pair visible at 10:00. It records the prior advance, the revised
prior level, and the current advance and weekly change for each series.
If visible captures of an edition disagree on a required field, the
audit lists the conflicting fields and withholds the pair from the
opening inputs. Earlier market snapshots retain the evidence visible
at their own publication times.

The release claim checker can verify a seasonally adjusted initial or
continuing claims figure by edition, reference Saturday, and field.
For prior-week fields, the checker uses the prior reference Saturday.
The published weekly change compares the current count with the prior
level in the same edition. A citation identifies the exact field and
receipt. Two visible captures that disagree on the selected field
produce a conflict. Before local publication the verdict is
insufficient. Each claim still has its own decision cutoff.
[Claim checker](../scripts/verify_release_claim.py) · [Historical example](../research/working-notebook.md#e535-verify-which-claims-edition-reported-a-number)

The December 11 audit checks the C28 Census HTML/PDF edition and seven
IWM/SPY IEX REST quote samples. Both bind to the same verified Census
schedule. The edition check retains each attempt's first availability
and deadline status. The quote check retains its independent receipt
and publication clocks and separate coverage for IWM and SPY. The
December 11 capture statuses remain pending.
[C28 collection rehearsal](../research/working-notebook.md#e475-schedule-and-rehearse-the-december-11-c28-collectors)

The December 10 audit checks the seven C29 BLS API attempts and their
bound October baseline. It reports the first verified November edition
and the first edition published within its original sampling deadline.
`edition_verified_late` means every verified edition missed its own
publication deadline. A corrupt attempt stays visible alongside other
attempts that verify. The scheduled observer retains the CPI figures and
original HTTP receipts.
[CPI collection rehearsal](../research/working-notebook.md#e482-schedule-a-timestamped-november-cpi-observation)

The LaunchAgent runs at 4:15 p.m. Eastern on registered dates from
December 7, 2026 through January 13, 2027. It archives a dated,
checksum-bound report with its actual local publication time under
`data/quarantine/release-research-coverage-v1/`. A
`coverage_recorded` result confirms publication of that report.
Each component retains the result of its native verifier, including
late receipts, invalid archives, unmatched editions and missing
observations. For REST snapshots the report retains per-sample
status and quote coverage. For IEX streams it retains tape checksums,
bar coverage and the applicable timing basis. Passing an edition
check and verifying a matched pair are tracked separately. A
checksum error in one component leaves the other checks visible.

The C25 and C26 IEX sampler records its local start before making a
request. An attempt with a visible start and no publication marker
appears as `capture_unpublished`. The reader verifies the start
against the published receipt and keeps the response hidden until its
publication time. A restart during the same window skips a reserved
slot and can still collect later due samples.

The status command reconstructs coverage from local evidence at the
requested cutoff. It can inspect a single scheduled session.

```sh
uv run python scripts/check_release_research_receipts.py status --session 2026-12-09
uv run python scripts/check_release_research_receipts.py status --as-of 2026-12-09T21:15:00Z
uv run python scripts/check_release_research_receipts.py status --session 2026-12-24
```

The `publications` command checks the coverage reports produced by the
scheduled audit itself. It verifies each report's publication marker,
checksum, audit clock and exact registered set of checks. With no
visible receipt, the session is pending until 4:25 p.m. Eastern and
unpublished from that cutoff forward. Reports published within the window
and later publications have separate statuses. Invalid attempts stay
visible alongside successful ones. The report includes each attempt's
publication time and component status counts when verified.

```sh
uv run python scripts/check_release_research_receipts.py publications
uv run python scripts/check_release_research_receipts.py publications --session 2026-12-09
```

The private archive showed 49 pending checks across 17 registered
sessions before the first window. Each capture deadline falls before the
registered 4:15 p.m. Eastern audit. December 10 shares an existing
audit, and December 17, 24 and 31 each add an audit. Launchd reported
all 17 triggers on the staged runtime. An off-window launch exited
successfully and left the production report archive empty.

C28 adds two checks and a December 11 audit trigger at the same
4:15 p.m. Eastern clock. C29 shares the December 10 trigger. The
registry covers 52 checks across 18 sessions.

[Release research audit](../scripts/check_release_research_receipts.py)
