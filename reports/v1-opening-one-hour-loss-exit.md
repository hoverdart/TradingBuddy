# Opening model with a one-hour review of losing positions

Register before replay. Keep the original entries, stop, sizing,
fees, and risk rules. At the 58-minute post-entry review, exit
only when the completed close is at or below the recorded entry
cap. The existing two-minute delay makes the timed exit occur
one hour after entry. Keep the existing session exit for
positions above the cap at review. A protective or risk exit
takes precedence. Use the same four historical windows and
reproduce the original portfolios before testing the change.

Compare net, exposure time and account-specific budget overruns.
This historical sensitivity leaves the frozen forward test intact.

| Window and model | Original net | Review net | Timed exits | Budget overruns, original / review |
|---|---:|---:|---:|---:|
| Exploration, combined | +$0.12 | −$3.75 | 2 | 0 / 0 |
| Exploration, signed volume | +$4.86 | +$2.91 | 1 | 0 / 0 |
| Validation, both | +$1.82 | +$1.82 | 0 | 0 / 0 |
| Later, both | +$5.18 | +$4.98 | 2 | 1 / 0 |
| 2018–2020, combined | −$10.14 | −$13.69 | 4 | 3 / 2 |
| 2018–2020, signed volume | −$10.39 | −$13.96 | 4 | 3 / 2 |

Every timed exit occurred at the registered one-hour time. Trade
counts and terminal states matched the eight original accounts.
The later exposure fell from 1,169 to 874 minutes. The review
prevented a later overrun and reduced one overrun in each earlier
account, but improved net in none of the historical accounts.

Reproduce with
`uv run --no-sync python data/v1-opening-structure-risk-audit/one_hour_loss_exit.py`.
