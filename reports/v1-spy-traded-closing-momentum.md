# Closing momentum with SPY as the traded instrument

Register before replay. Use SPY for both the signal and the trade.
On full sessions, attempt a long when the 10:00 SPY close exceeds
its preceding regular close. Use the Phase 2 closing momentum
screen's 15:30 decision, 15:32–15:45 resting entry, stop based on the
previous 30 minutes, and adverse 15:55 fallback exit. Compare
against all eligible attempts and the nonpositive morning cohort.

No SPY spread has been registered for execution. Use zero quoted
spread as an optimistic sensitivity and preserve 5 bps per side
slippage, adverse OHLC marks, the existing cap, and fees. This
assumption may change fills and is not a bound on net across
different fill sets. Run one-share screening on the full earlier
archive and the two examined splits. Require positive net and a
better net per fill than the comparison in each window as a
necessary screen before considering execution calibration.

| Window | Candidate fills | Candidate net | Candidate net per fill | Nonpositive net per fill |
|---|---:|---:|---:|---:|
| 2022–2024 | 287 | −$249.68 | −$0.870 | −$0.935 |
| Exploration | 184 | −$206.63 | −$1.123 | −$1.181 |
| Validation | 41 | −$41.31 | −$1.008 | −$1.389 |

The positive-morning group lost less per fill in each window but
failed the positive-net screen even with zero quoted spread. The
results are one-share estimates under the existing 5 bps slippage
assumption. Reproduce with
`uv run --no-sync python data/v1-spy-traded-closing-momentum/screen.py`.

## Zero-slippage sensitivity

Register before replay. Retain the same signal and execution rules.
Set the additional 5 bps per side to zero while keeping spread at
zero. Preserve adverse OHLC marks, the resting cap, stop, and sell
fees. Reconcile the original 5 bps trace. Report the new net and
changes in the number of fills. This remains an execution sensitivity.

| Window | Original fills | Zero-slippage fills | Zero-slippage net |
|---|---:|---:|---:|
| 2022–2024 | 287 | 289 | −$181.87 |
| Exploration | 184 | 184 | −$149.34 |
| Validation | 41 | 43 | −$24.06 |

The 5 bps trace reproduced exactly. Removing modeled slippage
reduced losses in every window and added four fills, but net
remained negative in all three. Reproduce with
`uv run --no-sync python data/v1-spy-traded-closing-momentum/screen.py --zero-slippage`.

## Decision-mark sensitivity at zero slippage

Register before replay. On the zero-spread, zero-slippage scenario,
replace the original cap with the completed 15:30 close rounded
down to the cent. Preserve the protective stop, entry window,
execution rule and fees. Report the modeled net and fill changes.

| Window | Original-cap net (fills) | Decision-mark net (fills) |
|---|---:|---:|
| 2022–2024 | −$181.87 (289) | −$57.05 (266) |
| Exploration | −$149.34 (184) | −$42.56 (167) |
| Validation | −$24.06 (43) | −$1.70 (33) |

Both columns use zero spread and zero slippage. All retained fills
were on original fill dates. The lower cap removed 50 candidate fills,
including one earlier attempt whose stop was at or above the new cap. The
sensitivity remained negative in all three windows.

Reproduce with
`uv run --no-sync python data/v1-spy-traded-closing-momentum/screen.py --zero-slippage --at-mark`.
