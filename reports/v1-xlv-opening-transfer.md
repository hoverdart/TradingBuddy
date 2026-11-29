# XLV opening-model transfer

Register before examining XLV outcomes. Fit the original ten-feature
opening recipe on 2022–2024 XLV and SPY inputs and XLV stop-aware
one-share labels. Refit the coefficients once using the original
ridge penalty. Use XLV's measured 0.7058408328935469 bps median
spread from the original screen, plus the existing 5 bps per-side
slippage. The decision time, entry cap, stop and exits stay fixed.

Score XLV exploration and validation by the original date boundaries,
with each split starting without prior-session context. Require
positive one-share net and superior net per scored date versus always
attempt on both before running the stateful portfolio. The original
holdout and forward window are outside scope.

## Results

The XLV fit used 492 training rows. The one-share replay earned +$1.45
on four fills from five exploration attempts and lost $1.01 on the
sole validation fill. It outperformed always attempt in both splits
per eligible date, but failed the positive-net validation requirement.
It did not advance to portfolio replay. Fit and predictions are under
`data/v1-xlv-opening-transfer/`.
