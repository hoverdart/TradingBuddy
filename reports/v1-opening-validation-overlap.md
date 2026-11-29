# Validation overlap across opening-model variants

Audit saved XLF `v1-opening-*/screen.json` artifacts that expose
a fitted model and individual validation predictions in the common
one-share format.
Where those variants also have a portfolio replay, reconcile the
closed-trade count and compare dates across positive accounts.
Other strategy families and differently structured ablation artifacts
are outside this inventory. The audit uses saved traces only.

| Stage | Variants audited | Positive validation variants | Positive variants with one trade | Distinct closed dates in positive variants |
|---|---:|---:|---:|---:|
| One-share screen | 28 | 15 | 14 | 7 |
| Portfolio replay | 8 | 7 | 7 | 1 |

April 2, 2026 is the sole validation trade in all seven positive
portfolio replays. The same day accounts for fourteen of the fifteen
positive one-share screens. The remaining positive one-share
screen was the quadratic model, whose exploration screen failed.

The number of positive variants overstates the amount of validation
evidence. Keep the scheduled prospective comparison as the test on
new sessions. Reproduce from saved artifacts with
`python3 data/v1-opening-validation-overlap/audit.py`.

## Experiment inventory

Net is after modeled trading costs. A dash means no separate portfolio
replay was saved. The four models with positive portfolio net in both
windows all share the same validation trade.

| Opening variant | Exploration one-share net (fills) | Validation one-share net (fills) | Portfolio exploration / validation net |
|---|---:|---:|---:|
| at mark trained | −$0.27 (14) | +$0.49 (1) | — |
| direction model | +$0.99 (2) | $0.00 (0) | — |
| downside model | +$0.99 (2) | $0.00 (0) | — |
| expanding stop aware | −$0.13 (8) | +$0.44 (1) | — |
| fill conditional model | +$0.20 (9) | +$0.44 (1) | −$1.58 / +$1.82 |
| huber model | $0.00 (0) | $0.00 (0) | — |
| interaction model | +$0.50 (8) | +$0.44 (1) | — |
| no gap model | +$0.33 (7) | $0.00 (0) | — |
| noon exit model | −$1.51 (6) | +$0.38 (1) | — |
| pooled training | $0.00 (0) | $0.00 (0) | — |
| portfolio label model | −$0.13 (4) | $0.00 (0) | −$0.74 / $0.00 |
| prior context model | +$0.11 (10) | +$0.44 (1) | −$2.36 / +$1.82 |
| quadratic model | −$2.84 (16) | +$0.34 (6) | — |
| rank feature model | $0.00 (0) | $0.00 (0) | — |
| realized volatility | −$0.30 (7) | +$0.44 (1) | — |
| recency training | $0.00 (0) | $0.00 (0) | — |
| relative volume model | +$0.47 (8) | +$0.44 (1) | −$0.31 / +$1.82 |
| return model | +$0.59 (9) | +$0.44 (1) | +$0.53 / +$1.82 |
| risk normalized model | −$0.48 (11) | −$0.61 (7) | — |
| risk unit target | +$0.67 (3) | $0.00 (0) | — |
| signed volume ensemble | +$0.39 (8) | +$0.44 (1) | +$2.30 / +$1.82 |
| signed volume model | +$0.88 (9) | +$0.44 (1) | +$4.86 / +$1.82 |
| signed volume no gap | +$1.56 (9) | $0.00 (0) | — |
| signed volume pooled | $0.00 (0) | $0.00 (0) | — |
| structure model | +$0.50 (8) | +$0.44 (1) | +$0.12 / +$1.82 |
| to close trained model | $0.00 (0) | $0.00 (0) | — |
| volume persistence model | −$0.00 (10) | +$0.44 (1) | — |
| xlv context | −$0.07 (8) | +$0.44 (1) | — |
