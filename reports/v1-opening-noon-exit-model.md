# Opening model with a noon exit

Register before fitting. Keep the ten original opening features,
10:00 ET decision, entry cap and expiry, and opening-range protective
stop. Replace the end-of-day time exit with a scheduled fill on the
bar ending at noon ET, using the existing two-minute intent-to-fill
interval. Require complete usable bars through noon in the one-share
labels. Fit the unchanged ridge recipe on 2022–2024 and require
positive predicted net to attempt.

Require positive realized one-share net and a per-eligible-date
advantage over always attempt on exploration and validation before
portfolio replay. Hold out the original holdout, examined later
window, and forward archive from this experiment.

## Results

Net after modeled costs in the one-share screen was −$1.51 on six
exploration trades and +$0.38 on one validation trade. The validation
attempt was April 2, 2026, the same date as the original fit. The
candidate failed the exploration gate and did not proceed to portfolio
replay. Reproduce with
`uv run --no-sync python data/v1-opening-noon-exit-model/screen.py`.
