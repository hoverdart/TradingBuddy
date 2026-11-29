# Resting entry at the 10:00 decision mark

Register before replay. Hold combined and signed-volume decisions
fixed across exploration and validation. Compare the original
resting entry cap with a cap at the completed 10:00 close rounded
down to the cent. Keep the same expiry, trade-through requirement,
5 bps slippage, spread and fees. Recalculate share size under the
unchanged loss budget. Keep each arm's opening-range exit logic.

Report fills, net, terminal risks and how many common entries change.
This is an execution diagnostic on examined windows. It cannot
select a new cap for the registered forward test. No original
holdout or forward data are used.

## Results

| Model | Split | Original net (trades) | At-mark net (trades) |
|---|---|---:|---:|
| Combined | Exploration | +$0.12 (8) | +$0.97 (7) |
| Signed volume | Exploration | +$4.86 (9) | +$5.18 (8) |
| Combined | Validation | +$1.82 (1) | +$2.02 (1) |
| Signed volume | Validation | +$1.82 (1) | +$2.02 (1) |

All original traces matched exactly and no altered account halted.
Each model lost one exploration fill under the lower cap. Entry
timestamps changed for four of seven shared combined-model fills and
six of eight shared signed-volume fills in exploration. Both
validation results still come from the same single shared trade.
The results show the effect of one fixed execution change on examined
decisions and leave the forward cap fixed. Reproduce with
`uv run --no-sync python data/v1-opening-at-mark-entry/audit.py`.
