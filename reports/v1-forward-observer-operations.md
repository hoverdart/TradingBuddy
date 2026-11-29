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

From the repository checkout, run
`uv run --no-sync python scripts/check_forward_coverage.py`.
It checks every snapshot due at least 20 minutes after session close,
using the private deployment by default. It verifies snapshot hashes
and request provenance, compares each recorded regular-bar count to
the exchange calendar and checks each regular bar timestamp and session
date against the expected calendar. It returns a nonzero exit code for
missing, invalid or incomplete snapshots. The command reads no strategy
scores or portfolio results.

The real deployment reported 0 of 0 due before the window opened.
An isolated fixture verified the close buffer, a 389-of-390 bar
count, two complete snapshots, and a missing marker.

A Parquet fixture with 390 rows and one duplicate replacing a missing
minute was rejected. The same fixture passed after restoring the
missing minute.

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

The final account summary now verifies bar coverage at publication
after the registered end date. If coverage fails, the Markdown
labels the strategy verdicts provisional and lists the exact
coverage diagnostics above them. The frozen replay logic and gates
are unchanged. A scratch publication test checked the end boundary,
complete coverage, and the provisional label. The deployed reporter
matched the checkout and reported pending before the window. Ruff,
format checking, and all 88 tests passed.
