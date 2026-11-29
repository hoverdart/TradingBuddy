# Frozen XLF opening model applied to XLV

Register before running. Apply the original frozen ten-feature XLF
model to XLV's corresponding five opening inputs and the same five
SPY inputs. Keep the original feature ordering, normalization,
coefficients and positive score rule. Fit nothing on XLV. Compare the
resulting XLV attempts with always-attempt on the eligible XLV dates
in exploration and validation, using the already registered XLV
spread and stop-aware one-share assumptions.

This tests frozen coefficient transfer on calendar periods shared with
other research. Require positive net and higher net per scored date
than always attempt on both before portfolio replay. Exclude the
original holdout and forward data.

## Results

| Window | Scored dates | Attempts | Fills | One-share net |
|---|---:|---:|---:|---:|
| Exploration | 328 | 15 | 14 | +$3.78 |
| Validation | 82 | 2 | 2 | −$2.43 |

The transferred fit beat the always-attempt baseline per scored date
in both splits, but lost money in validation and did not reach
portfolio replay. The separately refitted XLV model also lost money in
validation. Reproduce with
`uv run --no-sync python data/v1-xlv-frozen-opening-transfer/screen.py`.
