# Stop width sensitivity in the pre-2020 replication

Register before replay. Use the already examined 2018–2020 attempt
sets for both fitted models. Double the original cap-to-stop
distance and recompute size under the same loss and notional limits.
Keep the cap, entry timing, 5 bps costs, risk controls and scheduled
exit unchanged. Compare with the exact original replay. This single
diagnostic scenario describes sensitivity and does not select a stop
width or change any frozen evaluation. No holdout or forward data.

## Results

| Model | Baseline net | Double-width net | Baseline stops | Double-width stops | Closed trades in both |
|---|---:|---:|---:|---:|---:|
| Combined | −$10.14 | −$10.91 | 11 | 7 | 21 |
| Signed volume | −$10.39 | −$11.03 | 11 | 7 | 19 |

The original traces reconciled exactly. No arm hit a terminal halt.
Total shares across completed trades fell from 181 to 117 for the
combined model and from 162 to 108 for signed volume. A wider stop
with smaller positions prevented four protective exits in each arm
and still increased both aggregate losses. Reproduce with
`uv run --no-sync python data/v1-pre2020-opening-replication/stop_width.py`.
