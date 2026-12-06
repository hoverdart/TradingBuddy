# Phase 2 historical replay protocol for review

This draft applies to the approved XLF experiment and uses SPY as context.
The replay input is raw, regular-session SIP minute bars. All timestamps are
UTC internally, with the New York session date stored separately. Parameters
below are proposed design choices made before strategy evaluation.

## Clock and fills

- A decision at time `t` can use only complete bars with `available_at <= t`.
  Require the next execution bar to start strictly after the intent becomes
  available. With consecutive minute bars and zero additional modeled delay,
  a decision at 10:01 ET first qualifies for the bar starting at 10:02 ET.
  Publish the simulated fill at that bar's recorded availability time.
- For a long entry, use the execution bar's high plus the estimated half-spread
  and per-side slippage. For a sale, use its low minus the same two components.
  Express spread and slippage as basis points of the reference price. This is
  an adverse-price scenario using OHLC bounds. No quote is used to time a fill.
- Use the frozen XLF exploration median spread of 1.9537 bps, using its full
  stored precision, for the half-spread input on both splits. Apply the
  registered additional per-side slippage scenarios of 0, 2, 5, and 10 bps.
  Propose 5 bps as the primary scenario and show the full grid.
- Size at decision time from the maximum purchase price specified below.
  Reject a simulated entry above that price.
- Expire an entry if its expected execution minute is missing or unusable.
  For an exit, record the missing observation, keep the position open, and
  freeze new entries. Treat a failure to flatten as unresolved. Zero-volume
  bars are unusable for execution. Never infer a fill from a touched price.

The offline session result retains each execution attempt with its
intent, designated minute, check time, outcome, and the observation
visible at that time. A filled attempt also carries the fill ID from
the ledger. The simulator verifies that the bar start, event timestamp,
and exchange timestamp agree with the designated minute. An observed
bar receipt must be at or after minute completion. When a bar arrives after
the execution check, the attempt records no available observation.
[Execution evidence tests](../tests/test_minute_replay_protocol.py)

## Signals and exits

| Rule | Proposed primary specification |
|---|---|
| H1 entry | Build the opening range from the first 30 regular-session minutes. Require a completed one-minute close crossing from at or below the range high to strictly above it. The primary proposal explicitly omits volume and SPY trend filters. |
| H1 exit | Stop on a completed minute whose low is at or below the signal bar's low. Time exit 20 minutes from the fill becoming visible. |
| H2 entry | Form five-minute candles aligned to the exchange open from five consecutive complete one-minute bars. Use the registered wick/body, wick/range, upper-third close, and session VWAP rules. Require positive range and range at least the median of the prior six complete same-session five-minute ranges, excluding the candidate. Use completed one-minute typical price times volume for session VWAP. |
| H2 exit | Set the stop one cent below the wick low. Trigger when a completed minute's low reaches or passes that stop. Time exit 20 minutes from the fill becoming visible. |
| Session rules | Skip early-close sessions for all variants and controls. Use the configured 10:00–15:30 ET entry window, with 15:30 excluded. Queue the timed flatten at 15:53 ET so its first eligible execution bar is 15:54–15:55 ET. |
| Exit precedence | Queue one exit, using stop before horizon before scheduled flatten when conditions are recognized together. A stop trigger follows the same subsequent-bar sell rule. Ignore the entry execution bar's low for stop triggering because intrabar ordering is unknown. |
| Profit stop | Primary runs allow entries subject to the ordinary risk gates. The existing variant stops new entries after the configured +1% daily equity gain. Freeze the marking and profit-stop recognition rules before enabling that variant. |

For delayed inputs, check a completed minute at the first replay cutoff
where its receipt is visible. A bar must start at or after the entry
fill became visible to trigger a stop. A late pre-entry bar or a bar
spanning the entry has an ambiguous low for the position. The sell
intent uses the recognition cutoff, so the resulting execution minute
follows that cutoff even if the breach occurred earlier.

Each exit event in the offline session result links the entry fill to
the sell intent, including when the sell attempt expires. A stop event
also keeps its threshold and the triggering observation, including the
bar, availability timestamp, and provider response hash. If several
bars breach the stop at the same cutoff, the current completed minute
has priority. Delayed bars are considered in availability order, with
the earlier bar first when timestamps tie.
[Synthetic clock and fill tests](../tests/test_minute_replay_protocol.py)

The proposed 20-minute horizon is within the registered range. Six previous
five-minute candles align H2's earliest fully warmed decision with the first
part of the configured entry window. The nonzero wick stop offset is a fixed
simulation parameter. These choices have not been evaluated on the dataset.

## Proposed fee, entry, control, and risk mandate

**Fees.** Use a consistent April 2026 direct Alpaca self-directed US equity
API fee scenario on both historical splits. Set commissions and the NMS CAT
rate to zero for this scenario. On each sell, charge SEC at 0.00002060 times
sale principal and TAF at $0.000195 per share, capped at $9.79. Round each
positive component up to cents. This applies a common cost assumption across
dates and is not a reconstruction of historical broker statements. Use $0 in
incremental infrastructure charges for the local baseline, and show a separate
$99 per month data-cost sensitivity, prorated across the calendar days in each
tested split. Infrastructure charges are reported outside simulated cash and
risk limits. The sensitivity is a scenario input, not a verified subscription.
[Alpaca commission policy](https://alpaca.markets/support/commission-clearing-fees)
[Alpaca brokerage fee schedule](https://files.alpaca.markets/disclosures/BrokFeeSched.pdf)
[SEC Section 31 advisory](https://www.sec.gov/rules-regulations/fee-rate-advisories/2026-2)

**Entry cap.** Set the maximum simulated purchase price to the completed
decision close plus 10 bps, rounded down to cents. Use the same cap across
slippage scenarios. Size whole shares at the cap using settled cash, the 30%
session-open equity notional limit, and the 0.2% planned-loss limit. Reserve
the estimated round-trip regulatory fees using the cap as the assumed sell
price for sizing. The actual purchase uses its scenario-adjusted fill price.
Reject it if it exceeds the cap. Exit price gaps can take the realized loss
beyond the planned-loss budget. The 10 bps cap is an untested policy choice.

**Controls.** Run cash, a random-entry control for each hypothesis, and a
same-window buy-and-hold control. The random control uses one prescheduled
candidate time per 30-minute ET bucket beginning at 10:00, including the last
bucket ending at 15:30. Choose uniformly from each hypothesis's decision grid
using a deterministic seed of 20261127 and stable session/hypothesis/bucket
identifiers. If the chosen time lacks required history or fails the shared
risk gates, skip it without replacement. H1's control derives its stop from
the current minute low. H2's uses the current complete five-minute low minus
one cent. Controls share the entry cap, sizing, fees, and exits with their
paired hypothesis. This matches decision windows and cadence, and the report
must show differences in exposure and fill counts. The buy-and-hold control
uses the first eligible minute of the shared window, uses a stop one cent
below that minute's low for sizing, and holds until scheduled flatten or an
account-level halt. Give each arm and scenario a separate simulated account.

**Risk.** Keep $1,000 opening cash, XLF only, one position and one pending
intent, long-only whole shares, and exchange-session T+1. Propose four entry
intents per session and one entry attempt per five minutes. Protective sell
intents remain available whenever an exit is due. Use zero additional delay
in the primary replay in addition to the existing strict next-minute rule.
Require the current completed minute for entries. Treat missing or zero-volume
execution bars as unusable. Treat quote age, live heartbeat, and real-time
spread checks as inapplicable to this bar-only baseline. Sampled spread is a
cost assumption. A failed exit keeps the position unresolved and stops that
run. Open positions cannot silently roll into the next session.

Mark equity on visible completed closes, including open positions and unsettled
cash. Compare to session-open equity for the 0.5% daily loss halt and the +1%
profit-stop variant. Compare to week-opening equity for the 1.5% weekly loss
halt and to the observed equity peak for the 3% maximum drawdown halt. Use
exchange-local calendar weeks. The daily loss halt blocks entries for the
session and requests a protective exit if invested. The weekly and drawdown
halts stop the run after any protective exit and require the already declared
review. A missing mark blocks new entries. The primary has no profit stop.

### December 4 check of the published fee schedule

Alpaca's public schedule, revised September 17, 2026, lists a sell-side
SEC fee of $0.00002060 per dollar and a sell-side TAF of $0.000195 per
share with a $9.79 per-trade cap. It also lists a Consolidated Audit
Trail (CAT) fee of $0.000003 per executed NMS equity share on buys and
sells. Alpaca says it aggregates each fee separately for the account
day, rounds each total up to a cent, and posts the charges at day's end.
[Fee rates](https://files.alpaca.markets/disclosures/BrokFeeSched.pdf#page=3)
· [Aggregation and rounding](https://files.alpaca.markets/disclosures/BrokFeeSched.pdf#page=4)

The examples use synthetic one-share executions at $100 in one account
day. The published-schedule column applies the stated fee arithmetic
to those examples. The frozen column calls the registered per-sale
calculator. None of the examples reaches the TAF cap.

| Synthetic executions | Frozen scenario | September schedule arithmetic |
| --- | ---: | ---: |
| One buy | $0.00 | $0.01 |
| One buy and one sell | $0.02 | $0.03 |
| Two buys and two sells | $0.04 | $0.03 |

The CAT fee and daily rounding can move the total in either direction
relative to the fixed replay assumption. Account-specific rates, the
trade unit used for capping multiple fills, and statement posting
remain open until verified against broker evidence.

## Approval and verification

The user approved the offline mandate, the first XLF exploration run, and
continuing with the frozen protocol on validation. The experiment and risk
configuration are frozen at v0.1.0. Holdout remains outside ordinary replay.

The offline evaluator is wired through `scripts/evaluate_replay.py`. It
requires frozen experiment and risk files plus `configs/replay_approval_v1.yaml`
binding their SHA-256 hashes, the approved split manifests, the full-precision
exploration spread, and implementation identifier `minute-mandate-v1`.
After freezing, run one approved split at a time:

```sh
uv run python scripts/evaluate_replay.py exploration --output data/replay-exploration-v1
```

The command writes a Markdown scenario comparison and JSON event/fill traces.
Add `--include-execution-evidence` to an output run to retain the
attempts, source observations, exit decisions, and ledger fills in
`replay.json`. The report records the approved manifest hash and replay
implementation. Within each scenario, use the exit's entry fill ID and
sell order ID to find the matching ledger fill and execution attempt.
The attempt preserves its check time and outcome even when it has no
fill. Historical source records keep their declared bar-end availability
assumption.

The current evidence format also stores the source bars read for each
buy intent and each entry rejected by whole-share sizing, its stop
threshold, and a hash of the ordered input references. Shared
observations appear once in the report's source catalog. Opening range
entries retain their range and crossing bars, and wick/VWAP and first-hour
trend entries retain the history those rules read.

Verify a retained report locally using only its JSON file.

```sh
uv run python scripts/evaluate_replay.py exploration --verify-evidence /path/to/replay.json
```

The verifier checks the registered scenario grid, reproduces individual
execution attempts from their saved observations and cost settings, and
checks fill links and stop cutoffs. For reports with entry evidence, it
reconstructs the entry stop and purchase cap and checks every referenced
bar against the decision clock. In version 3, it reconstructs settled
cash and pending sale credits from the verified fills and verifies every
recorded sizing outcome. Earlier reports still support their original
verification. The receipt gives counts and the SHA-256 of the exact
report bytes. The checks establish internal consistency for recorded
events and checks. Minutes that never reached sizing are outside this
trace.

Every embedded entry, sizing rejection, stop and execution bar must
also follow the historical minute clock. Its UTC event and exchange
timestamps equal the aligned minute start. The bar becomes available
at minute end under the historical bar-end assumption and must be
visible at the cutoff that used it. The bar retains its New York
session date. The observed receipt field stays empty, and the
retrospective retrieval falls between minute end and verification.

The verifier derives the buy and sell order, decision and risk IDs
from the scenario and decision clock. It checks that each saved intent
represents a proposed whole-share order at that clock, with a purchase
cap for buys. It also verifies the execution attempt sequence, including
attempts that expired without a fill. On a shared final cutoff, the
older decision must precede the later session-end attempt.

The saved-report verifier also balances settled cash and pending sale
credits against the verified fills at currency precision. The displayed
amounts must match the rebuilt ledger as exact decimals. It checks the
buy and sell counts, time in closed positions, regulatory fees and both
cash-change columns. An unresolved position requires both cash-change
columns to stay blank. The source check separately binds the fixed-window
data cost to the approved split's full calendar period, including
sessions past a scenario's risk halt.

Add `--verify-sources` to also check the saved report against the local
frozen approval and the requested snapshot.

```sh
uv run python scripts/evaluate_replay.py exploration \
  --verify-evidence /path/to/replay.json --verify-sources
```

This check matches the saved experiment, risk, manifest, snapshot and
spread bindings. It verifies the recorded entry and stop observations
against the approved minutes and checks the source at each attempted
execution minute. An execution marked unavailable fails verification
when the approved snapshot supplied its bar by the check time. The
receipt includes the approval file hash. The check uses the approved
historical bar-end assumption for availability and uses the saved fills
to rebuild the account.

For reports with entry evidence, the source check also reconstructs the
position and risk state from verified fills. It checks each recorded
exit against the first cutoff that called for a stop, timed exit, or
protective exit. It reproduces the risk-halt transitions and checks the
reported session count and terminal halt flag when supplied. The same
check visits every permitted entry-window minute reached by each non-cash
scenario, including sessions with no fills. It reconstructs entry
eligibility, the signal and whole-share sizing, then checks that every
required buy or rejection appears at the correct cutoff. Open positions,
pending orders, and risk restrictions still prevent new entries.

To inspect a specific completed minute, add `--explain-entry-at` to
the source verification command. The receipt reports the entry outcome
or the first applicable blocker for each scenario. It links proposed
or pending orders to their saved IDs, identifies open positions by
entry fill ID, and shows the current bar's availability clock when the
bar was visible. Minutes after a terminal halt carry the earlier stop
time and reason. The query uses a minute in the approved split and
requires a timezone offset.

When a strategy scenario reaches the entry rule, `entry_rule` records
its specific result and the values used in the comparison. For example,
an opening-range decision shows the range high and both closing
prices, and a wick rejected by geometry shows the candidate candle's
OHLC values. It also records unavailable minute starts actually
requested by the rule. The ordered observation IDs and input hash
bind to the shared `observations` catalog of approved bars visible at
the query cutoff. The current bar has a separate reference when
available. Control rows record the control outcome and checked inputs.
Scenarios stopped by an earlier gate omit the rule result.

```sh
uv run python scripts/evaluate_replay.py validation \
  --verify-evidence /path/to/replay.json --verify-sources \
  --explain-entry-at 2026-01-30T10:00:00-05:00
```

Add `--format html` to open the same verified cutoff in a local browser.
The entry view lets you switch scenarios and variants, read the rule
outcome, and expand the referenced bars and their hashes. The command
verifies the saved report and approved sources before writing the HTML.

```sh
uv run python scripts/evaluate_replay.py validation \
  --verify-evidence /path/to/replay.json --verify-sources \
  --explain-entry-at 2026-01-30T10:35:00-05:00 --format html > /path/to/private/entry.html
```

Use `--explain-entry-between START END` to browse an inclusive range of
completed minutes from one approved New York session. The verifier
checks the scenario matrix once and builds a frame for each requested
minute. All frames share a source catalog, and each frame identifies
only the evidence available at its cutoff. The HTML slider retains the
selected scenario and variant as you change minutes.

```sh
uv run python scripts/evaluate_replay.py validation \
  --verify-evidence /path/to/replay.json --verify-sources \
  --explain-entry-between 2026-01-30T09:31:00-05:00 2026-01-30T16:00:00-05:00 \
  --format html > /path/to/private/entry-timeline.html
```

Use a `fill_id` from a scenario's `execution_evidence.fills` to trace a
specific trade. Either the buy or sell ID locates the same entry and exit
chain. The audit verifies the full saved report and its approved sources
before returning the trace. Each matching scenario carries its own
hypothesis, arm, profit-stop flag and slippage setting. Entry observations
retain their ordered references and source hashes. The exit includes its
stop evidence when applicable. A known exit decision can appear while
its execution result and fill are still pending. The query uses the
historical bar-end availability assumption and requires a timezone offset.

```sh
uv run python scripts/evaluate_replay.py validation \
  --verify-evidence /path/to/replay.json --verify-sources \
  --trace-fill-id "$fill_id" --trace-fill-as-of 2026-02-04T15:43:00Z
```

Add `--format html` and redirect the output to a local file to browse
the same cutoff in a browser. The scenario selector switches among the
matching traces. The entry and exit show their order and bar evidence,
including the exact prices and source bindings. The exported file works
offline and contains only the selected trace and its report bindings.

The approved-source check also reconstructs the ordered event stream.
It verifies entry expirations, sizing rejections, exit decisions, risk
halts, failed exits and unresolved positions at their recorded cutoffs.
On a synthetic failed exit the audit requires both the failure and unresolved
position events, in the order the replay emits them at that cutoff.

Current-format receipts require the processed-session count, halt flag
and unresolved-position flag in every scenario. The verifier checks
unresolved exposure against the fill ledger even before it opens the
approved source bars. A scenario with unresolved exposure must be
halted. Source verification independently reconstructs the session
count and terminal state from the frozen inputs. Earlier formats can
still reproduce the evidence they retained.
[Terminal-state verification](../research/working-notebook.md#e530-require-terminal-state-in-the-frozen-validation-evidence)

On December 1, the approved exploration and validation splits ran again in
fresh output directories. All 32 scenarios in each split matched their
archived results, including event and fill traces. The regenerated artifacts
carry the explicit `v0.1.0` registration label.

On December 5, the version 3 evidence export reproduced all 64 archived
scenario rows. Source verification covered 6,158 exploration execution
attempts and 4,603 validation execution attempts under the historical
bar-end clock. The exact report and verification receipt hashes are
retained with the reconstructed reports.
[Reconstruction record](../research/working-notebook.md#e354-rebuild-and-verify-the-frozen-xlf-phase-2-evidence)

## Frozen v0.1.0 replay results

The exploration and validation reports contain 32 scenarios each and share
the same experiment hash, risk hash, and exploration spread input. Each
split starts an independent $1,000 account. At the primary 5 bps per-side
assumption, net changes below include modeled execution costs and regulatory
fees, before the fixed-window infrastructure sensitivity.

| Arm | Exploration net | Exploration sessions | Validation net | Validation sessions |
|---|---:|---:|---:|---:|
| Cash | $0.00 | 334 | $0.00 | 83 |
| Same-window buy-and-hold | −$28.16 | 66 | −$25.83 | 65 |
| H1 opening-range breakout | −$30.27 | 70 | −$25.15 | 83 |
| H1 random-entry control | −$30.31 | 28 | −$30.20 | 32 |
| H2 wick rejection | −$30.08 | 75 | −$21.25 | 83 |
| H2 random-entry control | −$30.31 | 27 | −$30.45 | 35 |

Both primary strategies completed validation across all four slippage
scenarios and lost money in each. Buy-and-hold and both random controls
hit the drawdown halt in the primary scenario, so ending balances reflect
unequal exposure windows. The profit-stop variants matched their base
strategies. At 10 bps, the smaller validation losses coincided with fewer
fills. The higher modeled cost changes which entries clear the cap.
Every expired primary strategy entry was a cap breach in both splits
(exploration H1 42 and H2 20, validation H1 49 and H2 51).

The results provide no basis to promote H1 or H2. Full reports and fill
traces are under `data/replay-exploration-v1/` and
`data/replay-validation-v1/`. Holdout was not accessed.
