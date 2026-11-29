# Stop-aware XLF model with opening-structure features

Register before fitting. Repeat the earlier-only stop-aware ridge model,
adding two opening-half-hour features for each of XLF and SPY. The first
is the 10:00 close divided by completed-bar session VWAP minus one, using
typical price weighted by volume. The second is the close's location
within the observed high-low range, using 0.5 for a zero range. Both
features are known at the 10:00 decision. Preserve the training dates,
normalization, penalty of 10, positive-entry rule and outcome label.

Require positive net and higher net per eligible date than always attempt
on both research splits. The comparison tests whether opening structure
adds information while keeping model family and risk-aware labels fixed.
No reserved data enter fitting or evaluation.

## Preliminary results and portfolio gate

The model netted +$0.50 on eight fills in exploration and +$0.44 on
one fill in validation. The one-share screen passed. Before portfolio
replay, register the same earlier-model portfolio gate and unchanged
opening-range stop runner. Use the new model's positive predictions,
always-attempt and cash arms with independent accounts. Require
positive net, a per-trade advantage over always-attempt and no terminal
risk halt or unresolved position on both splits. A single validation
fill is weak evidence even if the portfolio clears this gate.

## Portfolio results

| Split | Candidate trades | Candidate net | Always-attempt net | Cash |
|---|---:|---:|---:|---:|
| Exploration | 8 | +$0.12 | −$30.07 | $0.00 |
| Validation | 1 | +$1.82 | −$29.16 | $0.00 |

The candidate met the numerical portfolio research gate and completed both
splits with all positions closed. The always-attempt arms hit drawdown
halts after 53 and 57 sessions. The comparison therefore does not match
either frequency or exposure. The positive exploration margin and one
validation trade provide weak evidence. The exact coefficients and
account trace are under `data/v1-opening-structure-model/`. Neither
reserved window was accessed.
