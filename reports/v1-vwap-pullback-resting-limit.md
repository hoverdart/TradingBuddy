# XLF above-VWAP pullback with a resting entry

Register before running. Reuse the above-VWAP pullback and paired control
dates from the afternoon VWAP screen. Keep its 14:00 decision and exit bar
ending 15:55. Replace the one-minute entry with a resting order at the
same cap from 14:01 through the bar ending 14:30. Use the original
resting-entry trade-through proxy, entry at the cap, and cancel on a
missing or late bar or nonpositive volume. Keep adverse exit, spread,
slippage, sell fees, and one-share sizing unchanged.

Require positive net and better net per fill than the control in both
already examined splits to advance. This one-share execution diagnostic
omits settlement and stops. A trade-through bar does not establish real
queue priority. Reserved windows are outside scope.

## Results

| Split | Entry model | Candidate fills | Candidate net | Candidate / control net per fill |
|---|---|---:|---:|---:|
| Exploration | Single minute | 37 / 58 | −$3.06 | −$0.0827 / −$0.1067 |
| Exploration | Resting limit | 55 / 58 | −$6.22 | −$0.1130 / −$0.1268 |
| Validation | Single minute | 7 / 13 | −$1.00 | −$0.1423 / −$0.1588 |
| Validation | Resting limit | 13 / 13 | −$1.35 | −$0.1037 / −$0.1373 |

The higher simulated fill rate increased total losses in both splits.
The candidate still beat its corresponding control per fill but failed
the positive-net requirement. The reproduction script and per-session
data are under `data/v1-vwap-pullback-resting-limit/`.
