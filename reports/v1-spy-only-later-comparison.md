# Frozen SPY-only model on the later historical window

Register before scoring this model on the September 30–November 27
window. Use the frozen SPY-only coefficients and feature scales from
the ablation and reproduce the existing opening-range portfolio, with
the same XLF execution rules, cost assumptions and independent $1,000
accounts. Compare against the already recorded combined model, cash,
and always-attempt. Report overlapping and different entry dates as
well as fills, net, per-trade net and risk halts.

The later window was previously examined using the combined model.
This side-by-side comparison is retrospective and cannot establish
fresh confirmation of the challenger. The original prospective
protocol is unchanged. No prospective or holdout data are in scope.

## Results

| Arm | Entry attempts | Closed trades | Net | Net per trade | Terminal halt |
|---|---:|---:|---:|---:|---|
| SPY-only | 4 | 4 | +$1.28 | +$0.3195 | None |
| Combined | 7 | 6 | +$5.18 | +$0.8628 | None |
| Always attempt | 40 | 39 | −$8.58 | −$0.2199 | None |
| Cash | 0 | 0 | $0.00 | unavailable | None |

Three dates were shared, one was SPY-only, and four were combined-only.
The SPY-only fit did not attempt November 4, the combined model's
largest winner. The smaller result is consistent with that selection
difference, and the samples are too small for a durable ranking.
Both trained variants finished positive. The comparison and all
input hashes are in `data/v1-spy-only-later-comparison/`.
