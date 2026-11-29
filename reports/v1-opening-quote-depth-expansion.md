# XLF opening displayed depth expansion

Use the existing 250 ms feature samples. Compare total displayed
bid plus ask size between the first and last five observations.
A strictly larger total in the last five triggers a long signal.
Compare against the other common-coverage dates. Hold the 10:02
ask and 15:55 bid benchmark fixed, and evaluate 0, 2 and 5 basis
points of added slippage per side. Require positive net and a
higher net per date in both original windows at 2 bps.

Displayed depth can change with quote updates and does not prove
that an order could access it. The net outcome combines price
movement and execution marks.

| Window | Signals / eligible dates | Displayed net | Net +2 bps | Net +5 bps | Net per date at +2 bps, signal / control |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 65/168 | +$1.45 | +$0.13 | −$1.85 | +$0.0020 / −$0.0697 |
| Validation | 16/38 | −$0.50 | −$0.83 | −$1.33 | −$0.0520 / −$0.0372 |
| Later | 11/34 | −$2.36 | −$2.61 | −$2.99 | −$0.2373 / +$0.0468 |

The feature occurred more often than spread compression but failed
the validation gate. It also lagged in the later archive. All
eligible dates reconciled to the original quote-covered sample.

Reproduce with
`uv run python data/quarantine/opening-imbalance-change-later/depth_expansion.py`.
