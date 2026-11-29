# At-mark entry across additional examined windows

Register before running. Apply the already defined decision-mark cap to
the combined and signed-volume signals in the examined 2018–2020 and
September–November 2026 replays. Use their locked fits and attempt
dates, with the same execution, risk and cost settings. Reconcile
the original traces and compare closed counts and net. This is a
retrospective execution check. It does not choose a cap or change
any forward rules. Forward and original holdout data are excluded.

## Results

| Window | Model | Original net (closed trades) | At-mark net (closed trades) |
|---|---|---:|---:|
| 2018–2020 | Combined | −$10.14 (21) | −$7.32 (21) |
| 2018–2020 | Signed volume | −$10.39 (19) | −$8.02 (19) |
| September–November 2026 | Combined | +$5.18 (6) | +$6.77 (5) |
| September–November 2026 | Signed volume | +$5.18 (6) | +$6.77 (5) |

Each baseline trace matched exactly. The lower cap improved realized
net across these examined windows without a terminal halt, but both
older replays still lost money. It also lost one recent fill in each
arm. Reproduce with
`uv run --no-sync python data/v1-opening-at-mark-entry/replicate.py`.
