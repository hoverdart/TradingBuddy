# Pre-2020 opening-model replication results

Both recipes trained on 498 eligible sessions from 2016–2018 and
scored the same 494 dates in the new 503-session evaluation block.
The models and cash ran through the full block. The common control
halted on drawdown after 44 sessions.

| Arm | Attempts | Closed trades | Net after modeled costs | Terminal halt |
|---|---:|---:|---:|---|
| Combined opening model | 22 | 21 | −$10.14 | None |
| Signed-volume model | 20 | 19 | −$10.39 | None |
| Always attempt | 494 | 40 | −$29.45 | Drawdown |
| Cash | 0 | 0 | $0.00 | None |

Both models lost less per trade than always-attempt, but neither
beat cash. The combined model reached 20 closed trades and still
failed profitability. Signed volume fell below the trade floor and
lost money. This is a failure to replicate the modeling recipes on
a previously unexamined chronological block. The registered
forward fits stay fixed.

See the [frozen replication protocol](v1-pre2020-opening-replication.md).
The saved fits, event traces, and pre-replay hashes are under
`data/v1-pre2020-opening-replication/`.

## Exit breakdown

| Model | Protective stops | Stop net | Scheduled exits | Scheduled exit net |
|---|---:|---:|---:|---:|
| Combined | 11 | −$19.65 | 10 | +$9.51 |
| Signed volume | 11 | −$19.65 | 8 | +$9.26 |

All 19 signed-volume closes were shared with the combined fit. Both
had the same 11 protective-stop losses. The scheduled exits recovered
about half of those losses. Breaking trades down by their eventual
exit reason describes the outcomes and does not imply that bypassing
stops would improve them. The audit uses only saved event traces.
Reproduce with
`python3 data/v1-pre2020-opening-replication/exit_audit.py`.

## Matched entries held to the scheduled exit

Register before computing. On each existing closed trade, hold
recorded entry cap and size fixed and compare its original exit
with a scheduled 15:55 sale using the same adverse bar and cost
model. Also report the worst observed adverse mark after the
entry minute under both exit schedules. Require complete,
causally available paths. This is a paired historical diagnostic
without a new portfolio replay or position-size recalculation.

| Model | Matched closes | Original net | Scheduled-only net |
|---|---:|---:|---:|
| Combined | 20 | −$7.30 | −$6.57 |
| Signed volume | 18 | −$7.56 | −$6.82 |

The March 18, 2020 position was excluded from both comparisons
because its post-entry path through 15:55 was incomplete. Its
original −$2.83 was retained when reconciling the frozen account
totals. On complete paths, holding to 15:55 recovered $0.74 for
each model and both still lost money. The worst modeled exposure
increased from −$2.25 to −$9.06. For each model, three complete
paths exceeded $2 of modeled loss before the original exit,
compared with nine when held to 15:55.

Reproduce with
`uv run --no-sync python data/v1-pre2020-opening-replication/held_exposure.py`.
