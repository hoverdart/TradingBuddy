# Recent XLF strategy replay results

Seven headline screens reproduced against their saved traces. Results
are net dollars across simulated one-share fills. Each rule has its own
control, and the historical windows overlap, so the rows cannot be
summed as a portfolio or counted as independent trials.

| Rule | Exploration net (fills) | Validation net (fills) |
| --- | ---: | ---: |
| [CPI opening continuation](v1-xlf-cpi-opening-continuation.md) | −$0.09 (1) | — (0) |
| [Weekly claims opening continuation](v1-xlf-claims-opening.md) | −$2.90 (13) | −$0.66 (8) |
| [Final-hour first breakout](v1-final-hour-range-breakout.md) | −$10.69 (101) | −$2.92 (28) |
| [Final-hour failed breakdown](v1-final-hour-failed-breakdown.md) | −$7.70 (64) | −$0.99 (7) |
| [Steepening yield curve](v1-xlf-yield-curve.md) | −$18.40 (129) | −$5.83 (25) |
| [Opening recovery after VIX rises](v1-xlf-vix-reversal.md) | −$4.38 (53) | −$2.68 (10) |
| [Opening recovery after volatility curve inversion](v1-xlf-vix-term-structure.md) | +$2.26 (20) | −$1.36 (7) |

No candidate passed its historical gate. The sole positive exploration
result reversed in validation even before costs. Its exploration price
move was close to SPY's on the same dates. The final-hour screens gained
little from the underlying price movement relative to their execution
adjustments, and stricter resting orders tended to fill on weaker
price paths.

These results do not change the frozen forward models. Their
[prospective protocol](v1-opening-structure-prospective.md) calls for
126 new exchange sessions and at least 20 closed trades per evaluated
opening model. The first real snapshots are still pending in the
[operations log](v1-forward-observer-operations.md).
