# Opening-structure model on unseen later historical data

Register before opening the reserved OHLCV. Freeze the model coefficients,
feature scaling, portfolio runner, and reserved snapshot identities by
hash. Use the reserved September 30–November 27, 2026 window once for
this model. The original holdout remains sealed. This is an unseen
historical test, since the period predates the freeze.

Use the unchanged 10:00 feature timing, positive signal, opening-range
stop, original cap, resting entry, costs and account rules. Start independent
$1,000 model, always-attempt, and cash arms. The first day has no prior
close within this reservation and cannot score. Skip shortened sessions.
Report gross count, signal dates, closed trades, net and terminal halts.
A nonpositive net with filled trades fails the fresh profitability test.
Zero fills yield no profitability evidence. Positive net and a per-trade
advantage with no terminal halt would justify continuing to observe the
same model prospectively. This short window alone is too small to confirm
a strategy on the basis of one or a few trades.

## Results

| Arm | Opportunities | Closed trades | Net after modeled trading costs | Net per closed trade | Terminal halt |
|---|---:|---:|---:|---:|---|
| Frozen model | 7 | 6 | +$5.18 | +$0.8628 | None |
| Always attempt | 40 | 39 | −$8.58 | −$0.2199 | None |
| Cash | 0 | 0 | $0.00 | unavailable | None |

The fixed model met the criterion for prospective observation. Both arms
completed 42 sessions and all positions closed. The model skipped the
first session for lack of an in-window prior close and the shortened
session by rule. One of its seven entries expired. The six closed trades
and the exposure imbalance limit inference about repeatable profitability.
Treat this window as examined from now on. The original holdout was not
opened. The registration hashes, predictions and reconciled portfolio
events are under `data/v1-opening-structure-later/`.
