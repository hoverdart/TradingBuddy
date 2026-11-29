# XLF gap-down recovery with a resting entry cap

Registered before testing this execution mechanic. Keep the overnight-gap
signal, 10:00 decision, original cap, one-share size, and exit ending 15:55.
Test the entry on gap-down and small-gap control dates under the same rules.
Also report the single-minute entry baseline on exactly those dates.

Simulate a resting buy limit at the original cap over 10:01–10:30 ET,
starting strictly after the decision. Require every expected observation
through the fill to be on time and positive volume. Cancel on a gap or at
10:30. Use the limit as the purchase price, and publish the fill at the
trigger bar's close. Require the trigger bar low adjusted upward by the
existing half-spread and 5 bps slippage allowance to be strictly below the
limit. This trade-through proxy addresses touched prices and can still
misstate queue priority, liquidity, and actual fills. Apply the unchanged
adverse exit pricing and sell fees.

Require positive net and higher net per fill than small-gap controls in
both existing splits to advance to full portfolio replay. This prespecified
follow-up is motivated by the observed cap selection effect on the same
data, so even a pass would require fresh confirmation. No account sizing,
stops, or settlement is modeled. Holdout is excluded.

## Results

| Split | Gap-down entry | Fills | Net | Net per fill |
|---|---|---:|---:|---:|
| Exploration | Single-minute baseline | 15 / 39 | −$3.33 | −$0.2223 |
| Exploration | Resting limit | 37 / 39 | −$0.81 | −$0.0220 |
| Validation | Single-minute baseline | 6 / 16 | +$0.84 | +$0.1402 |
| Validation | Resting limit | 15 / 16 | +$2.48 | +$0.1652 |

The resting-limit control net per fill was −$0.1370 in exploration and
−$0.2377 in validation, with 240 and 49 fills respectively. The candidate
beat these controls per fill on both splits but missed the positive
exploration requirement. It does not advance to portfolio replay. The
broader simulated fill coverage supports investigating execution mechanics,
while the bar proxy leaves actual fill probability unresolved.
Per-date observations and the runnable screen are in
`data/v1-gap-down-resting-limit/`.
