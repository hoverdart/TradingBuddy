# Cost diagnostic for three morning rules

Register before replay. Compare the saved 5 bps per-side runs
against zero spread and slippage for confirmed breakout, range
reclaim, and VWAP reclaim. Keep the adverse bar high and low,
entry cap, stop, horizon, and regulatory fees. Report trade
counts because lowering frictions can admit additional entries.
Use only the original exploration and validation windows.

## Results

| Strategy | Split | Original net (fills) | Zero spread and slippage (fills) |
|---|---|---:|---:|
| Confirmed breakout | Exploration | −$4.40 (33) | −$3.38 (55) |
| Confirmed breakout | Validation | −$0.91 (7) | −$0.24 (11) |
| Range reclaim | Exploration | −$4.73 (33) | −$3.16 (58) |
| Range reclaim | Validation | −$0.76 (7) | −$0.82 (12) |
| VWAP reclaim | Exploration | −$6.28 (60) | −$5.48 (112) |
| VWAP reclaim | Validation | −$1.78 (15) | −$1.43 (26) |

All six alternate runs continued to lose. Each admitted additional
trades, and the range-reclaim validation run lost slightly more
in total because of the changed cohort. Adverse bar prices and
fees remained in the model. The scripts and per-date traces are
under `data/v1-morning-rule-cost-diagnostic/`.
