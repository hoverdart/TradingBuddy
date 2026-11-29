# Quote evidence at the lower cap on missed entries

Register before computing. For both dates where the at-mark
signed-volume replay lost a fill, reuse the original modeled fill
minute and its archived SIP quotes. Compare the revised cap with
the lowest valid ask that displayed the original order size.
Use the same quote validity rules as the original audit. This
checks only the original simulated fill minute and cannot establish
what would have happened elsewhere in the resting window. No forward
or holdout data are used.

## Results

| Date | Lower cap | Lowest qualifying ask | Ask updates at or below cap |
|---|---:|---:|---:|
| April 2, 2025 | $49.65 | $49.65 | 279 |
| November 12, 2026 | $58.55 | $58.53 | 590 |

Both dates had displayed prices and size support in the original
fill minute. The April order expired under the bar-based
trade-through rule. The November order never became eligible
because the lower cap equaled the stop, so its quote support
could not change the decision. See the [fill-scenario replay](v1-opening-at-mark-fill-scenarios.md).
Reproduce with
`uv run --no-sync python data/v1-opening-at-mark-entry/missed_quotes.py`.
