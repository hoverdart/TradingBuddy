# Opening-structure feature ablation

Register before computing these fits. Use the original frozen model's
earlier training window, stop-aware outcome, 10:00 data cutoff, and five
features per instrument. Fit two separate ridge models with the same
penalty, standardization, and positive predicted-net rule. One uses only
the XLF features and the other uses only the SPY features. Compare both
with the original two-instrument model and always-attempt control on
the existing research splits.

This tests which feature group is necessary for the observed historical
signal. A candidate must finish positive and beat always attempt per
eligible day in both splits before portfolio replay. The original model
and prospective protocol are unchanged. No later, forward, or holdout
data are included.

## Screen and portfolio gate

XLF-only stayed in cash on all 410 scored sessions. SPY-only netted
+$0.77 on seven exploration fills and +$0.44 on one validation fill.
It passes the preliminary screen. Before portfolio replay, register
the same gate and opening-range stop runner as the combined model:
positive net, per-trade advantage over always-attempt and no terminal
halt or unresolved position on both research splits.

## Portfolio results

| Split | SPY-only closed trades | SPY-only net | Two-instrument net | Always-attempt net |
|---|---:|---:|---:|---:|
| Exploration | 7 | +$1.39 | +$0.12 | −$30.07 |
| Validation | 1 | +$1.82 | +$1.82 | −$29.16 |

SPY-only cleared the numerical portfolio research gate without a terminal
halt or unresolved position. Its one validation trade was the same
trade taken by the combined model. The small and overlapping trade
samples cannot establish that the SPY-only model is better. The new
variant has no evidence on unseen dates. It does not replace or alter
the original forward protocol.
