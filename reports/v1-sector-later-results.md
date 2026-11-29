# Sector transfer on new September–November 2026 outcomes

The three sector fits scored 40 dates each over 42 sessions under the
[frozen protocol](v1-sector-later-replay.md).

| Sector | Model attempts | Closed trades | Model net | Always-attempt net | Cash |
|---|---:|---:|---:|---:|---:|
| XLV | 0 | 0 | $0.00 | −$21.17 | $0.00 |
| XLK | 6 | 0 | $0.00 | −$18.42 | $0.00 |
| XLE | 3 | 3 | −$1.87 | −$20.71 | $0.00 |

All six XLK attempts were rejected by the original sizing budget.
XLV produced no attempts, and XLE's losses per trade exceeded its
always-attempt control. All accounts completed without a halt. No
sector passed the evidence floor. The earlier positive XLK account
replay therefore has no confirmation under the same risk budget on
this later window.

The three sector snapshots each contained 16,200 regular minutes.
Run hashes and event traces are under `data/v1-sector-later-replay/`.

## XLK sizing rejection breakdown

The 0.2% planned-loss budget was $2.00 per trade. Cash could
cover five or six shares and the 30% notional cap permitted one
share on every attempt. The cap-to-stop distance plus the original
conservative fee estimate exceeded the planned-loss budget each time.

| Date | Entry cap | Stop | Planned loss for one share with fee estimate |
|---|---:|---:|---:|
| November 6 | $167.47 | $165.47 | $2.03 |
| November 18 | $164.27 | $161.95 | $2.36 |
| November 20 | $158.57 | $156.23 | $2.37 |
| November 23 | $162.66 | $159.90 | $2.80 |
| November 24 | $158.50 | $156.51 | $2.02 |
| November 25 | $151.80 | $148.39 | $3.44 |

All six decisions reproduced zero allowed whole shares using the
existing sizing API. This audit leaves the planned-loss budget fixed.
Reproduce with
`uv run --no-sync python data/v1-sector-later-replay/xlk_budget_audit.py`.
