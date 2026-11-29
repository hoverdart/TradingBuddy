# XLF recovery after joint sector and market gap downs

Register before outcomes are joined. Use the previously fixed −0.50%
overnight threshold for each instrument. Buy XLF when both XLF and SPY
cross that threshold on the same date. Compare against dates when exactly
one crosses it. The comparison asks whether agreement between the markets
adds information once at least one gap signal exists. Exclude dates with
missing context. Keep the 10:00 decision and previously registered
one-share resting-entry mechanics, cap, and same-day exit unchanged.

The research gate requires positive net and higher net per fill than
the single-gap control in both splits. This follow-up uses already
examined data and would require fresh confirmation even if it passed.
No portfolio stops, sizing, or settlement are modeled. Neither reserved
window is in scope.

## Results

| Split | Joint fills / eligible | Joint net | Single-gap fills | Single-gap net | Joint / single net per fill |
|---|---:|---:|---:|---:|---:|
| Exploration | 26 / 28 | −$0.67 | 23 | −$0.88 | −$0.0260 / −$0.0384 |
| Validation | 7 / 8 | +$2.15 | 13 | −$2.02 | +$0.3071 / −$0.1556 |

The joint signal beat the single-gap control per fill on both splits,
but net remained negative in exploration. Seven validation fills are
insufficient to support a robust claim. The rule did not clear the
registered gate. The joined records and script are saved under
`data/v1-joint-gap-recovery/`.
