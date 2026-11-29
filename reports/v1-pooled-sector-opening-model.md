# Pooled sector opening model

Register before fitting. Pool the four sectors eligible under the
original liquidity screen: XLF, XLV, XLK and XLE. Use the ten opening
features and 2022–2024 training dates. Standardize each sector's
feature rows using its own training distribution. Express labels in
basis points of the entry cap to put prices on the same scale.
Fit one shared ridge model with the existing penalty and positive
score rule. Each instrument uses its recorded spread, 5 bps
additional slippage, and original stop-aware entry and exit logic.

Evaluate all four sectors on their original exploration and
validation date bounds. Report realized one-share dollar net for
each. Require positive net and higher net per scored date than
always attempt on both splits for all four sectors before pursuing
the pooled transfer hypothesis. No later, forward or holdout data.

## Results

The model fit 1,976 instrument-session training rows. Same-date
rows across symbols share market context, so this count is not a
count of independent sessions.

| Sector | Exploration one-share net (fills) | Validation one-share net (fills) |
|---|---:|---:|
| XLF | +$0.48 (12) | +$0.44 (1) |
| XLV | +$2.79 (13) | −$2.43 (2) |
| XLK | +$6.51 (9) | +$1.20 (2) |
| XLE | −$1.20 (11) | −$0.35 (3) |

The pooled recipe failed its four-sector gate. XLF and XLK were
positive in both windows at one-share size, with three validation
fills between them. XLV and XLE failed validation. No account replay
was run under this registration. Reproduce with
`uv run --no-sync python data/v1-pooled-sector-opening-model/screen.py`.
