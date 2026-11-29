# XLF overnight gap research screen

Register two long-only rules before computing results. Compare the opening
price of the first completed regular-session minute to the immediately
preceding regular-session close within the same split. Use a 0.50% absolute
gap threshold, a round hypothesized magnitude fixed before observing outcomes.

- **Gap-up continuation:** buy when the gap is at least +0.50%.
- **Gap-down recovery:** buy when the gap is at most −0.50%.

Use a 10:00 ET decision, entry on the bar ending 10:02, and exit on the bar
ending 15:55. Use full regular sessions for decisions. The prior session can
be a scheduled early close. Skip the first session of each split and any
missing or unusable required input. As a common comparison use days with
absolute gaps below 0.50%. Use the frozen adverse bar fills, existing 10 bps
entry cap, sampled spread, 5 bps per-side slippage, and sell fees. One share
per fill. Show net, per-fill net and average pre-cost execution-window close
movement. Positive net and better per-fill net than the control on both
splits are required for portfolio replay. This is a research screen without
account-level sizing, stops, or settlement. The holdout is outside scope.

## Results

| Split | Rule | Filled / eligible | Net | Mean pre-cost close move |
|---|---|---:|---:|---:|
| Exploration | Gap up | 15 / 40 | −$0.86 | +0.74 bps |
| Exploration | Gap down | 15 / 39 | −$3.33 | +28.29 bps |
| Exploration | Small-gap control | 111 / 249 | −$20.65 | −2.88 bps |
| Validation | Gap up | 7 / 17 | −$1.65 | −4.97 bps |
| Validation | Gap down | 6 / 16 | +$0.84 | +59.53 bps |
| Validation | Small-gap control | 24 / 49 | −$4.73 | −22.61 bps |

Gap-down recovery failed the positive-net gate in exploration. A descriptive
breakdown found that filled exploration opportunities averaged −17.04 bps
before costs, versus +56.63 bps for cap rejects. Validation fills averaged
+54.15 bps versus +62.76 bps for cap rejects. This comparison shows why
the gross opportunity average cannot stand in for an executable result.
Validation had just six fills. Neither rule advances. The script and
per-date records are under `data/v1-overnight-gap/`.
