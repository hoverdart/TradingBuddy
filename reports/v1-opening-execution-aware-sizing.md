# Opening model sizing with modeled exit costs

Register before replay. Use the original frozen opening decisions
from exploration, validation and later historical replay, and the
separately trained 2018–2020 chronological recipes. In each account
change only the sizing stop reference to the original stop reduced
by the registered exit spread and slippage. Keep the actual stop
trigger, execution, fee estimate, planned loss percentage, cash,
notional limits and all other controls unchanged. Reproduce the
baseline first.

Compare net, closed trades, share counts and losses above the
account's 0.20% entry-sizing budget. This is a sizing sensitivity
on examined data. The reserve covers modeled price costs at the
stop level and does not account for subsequent price movement.

| Window and model | Original net | Reserved net | Budget overruns, original / reserved |
|---|---:|---:|---:|
| Exploration, combined | +$0.12 | +$0.12 | 0 / 0 |
| Exploration, signed volume | +$4.86 | +$4.26 | 0 / 0 |
| Validation, both | +$1.82 | +$1.82 | 0 / 0 |
| Later, both | +$5.18 | +$5.18 | 1 / 1 |
| 2018–2020, combined | −$10.14 | −$10.74 | 3 / 2 |
| 2018–2020, signed volume | −$10.39 | −$10.96 | 3 / 2 |

The eight original traces reproduced exactly. No closed-trade
count or terminal status changed. The reserve removed one
exploration share for signed volume and five and three shares,
respectively, from the chronological models. It reduced one
budget overrun in each chronological account, left the later
overrun unresolved, and failed to improve net in any window.

Reproduce with
`uv run --no-sync python data/v1-opening-structure-risk-audit/cost_sizing.py`.
