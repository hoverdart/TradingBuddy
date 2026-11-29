# Price moves on the filled morning-rule trades

Register before replay. Reuse the original simulated fill eligibility,
protective stops and scheduled exit times for the three SPY-confirmed
morning rules. For each filled trade, compare the close of its entry
bar with the close of its exit bar and sum the differences. Keep
the actual simulated net beside this reference. These closes measure
observed price movement and are not treated as executable prices.
No new or holdout data.

## Results

| Rule | Split | Fills | Close-to-close movement | Simulated net |
|---|---|---:|---:|---:|
| Confirmed breakout | Exploration | 33 | −$0.35 | −$4.40 |
| Confirmed breakout | Validation | 7 | +$0.03 | −$0.91 |
| Range reclaim | Exploration | 33 | −$0.85 | −$4.73 |
| Range reclaim | Validation | 7 | +$0.11 | −$0.76 |
| VWAP reclaim | Exploration | 60 | +$0.60 | −$6.28 |
| VWAP reclaim | Validation | 15 | +$0.12 | −$1.78 |

Only the VWAP reclaim had favorable marked moves in both splits.
It averaged about one cent per share per trade before execution
costs, well below the difference to modeled net. This is a
fixed-fill attribution. The follow-up executables and paired traces
are under `data/v1-morning-rule-cost-diagnostic/`.
