# Signed-volume risk at both entry caps

Register before computing. Reconstruct minute marked equity and
realized losses from the saved signed-volume baseline and at-mark
traces. Use the same risk attribution method as the primary model.
Compare realized loss to the initial position-specific plan and
the 0.20% entry-sizing budget. Report drawdown in the observed
minute marks. This does not alter trades, limits or the forward
protocol. No original holdout or forward data.

## Results

| Window | Baseline drawdown | At-mark drawdown | Baseline losses over sizing budget | At-mark losses over sizing budget |
|---|---:|---:|---:|---:|
| Exploration | 0.394% | 0.603% | 0 | 1 |
| Validation | 0.152% | 0.152% | 0 | 0 |
| September–November | 0.612% | 0.484% | 1 | 1 |

Every observed trade fit planned loss at entry. The largest at-mark
realized loss was $2.47 in exploration, compared with $1.73 under the
baseline there. The lower cap improved historical net while worsening
exploration drawdown, and reduced drawdown in the later window. The
0.20% limit sizes entries and cannot cap actual loss after a delayed
exit. Reproduce with
`uv run --no-sync python data/v1-opening-signed-volume-risk-audit/audit.py`.
