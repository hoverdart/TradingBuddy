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
