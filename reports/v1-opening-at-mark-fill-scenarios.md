# At-mark fill uncertainty scenarios

Register before replay. For each of the two historical windows
with a quote-supported but unfilled lower-cap order, rerun signed
volume allowing a hypothetical fill at the revised cap on the
original execution bar. Alter only that date and bar. Retain the
same sizing, costs, exits, settlement and risk rules. Compare
original-cap net, lower-cap net without the fill, and lower-cap
net with the hypothetical fill. This is a sensitivity check on
examined dates, with no claim about actual fill probability.
The original holdout and frozen forward evaluation are excluded.

## Results

| Window | Original-cap net | Lower-cap net | With quote-supported exception |
|---|---:|---:|---:|
| Exploration | +$4.86 | +$5.18 | +$7.74 |
| September–November 2026 | +$5.18 | +$6.77 | +$6.77 |

The hypothetical April 2, 2025 fill added $2.55. On November 12,
2026, the exact $58.55 cap equaled the protective stop. The
runner rejected the trade before evaluating entry fills, so the
quote exception correctly had no effect. That case was an
ineligible order under the lower-cap risk rules, rather than
an expiry caused by the bar trade-through condition. Both replays
completed without terminal halts. Reproduce with
`uv run --no-sync python data/v1-opening-at-mark-entry/fill_scenario.py`.
