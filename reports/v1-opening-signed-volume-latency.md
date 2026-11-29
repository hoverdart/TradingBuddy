# Signed-volume latency sensitivity

Register before replay. Keep the signed-volume decisions and 5 bps
per-side scenario fixed. Compare the baseline against one and two extra
minutes of execution delay, on the same examined research windows.
Delay eligibility for the resting buy by one or two minutes, keeping
10:30 expiry. Delay the triggered sell by the same amount and require
usable bars through execution. Move the scheduled flatten trigger
earlier so the scheduled fill still ends at 15:55. This is a test of
the existing minute-bar fill model. It uses no forward or holdout data.

## Results

| Window | Closed trades in each run | Baseline | One extra minute | Two extra minutes |
|---|---:|---:|---:|---:|
| Exploration | 9 | +$4.86 | +$5.10 | +$4.92 |
| Validation | 1 | +$1.82 | +$1.82 | +$1.82 |
| Examined later | 6 | +$5.18 | +$5.45 | +$5.34 |

Baseline net and counts matched the original replays exactly. All
nine accounts completed without a terminal halt or unresolved exit.
Neither delay reduced net in these windows. The observed changes are
small and describe the same sparse set of examined trades. Reproduce
with `uv run --no-sync python data/v1-opening-signed-volume-latency/stress.py`.
