# Opening-structure model trade quote audit

Register before retrieving the quote windows. Cover all closed model trades
in the three examined windows at the primary cost setting. Retrieve raw
SIP XLF quotes during the simulated entry minute and in the one second
before the exit execution minute starts. At entry, require an uncrossed
positive displayed ask with sufficient size for the whole order, at or
below the registered cap. At exit, take the latest valid bid with enough
size and use the lower bid at tied timestamps. Compare bid minus fixed
5 bps slippage with the simulated exit price. Preserve misses.

The audit verifies displayed-price support on the recorded trades. It
does not simulate receipt, routing, priority, or access to quoted size.
No original fills, forward rules, or gate decisions change. Neither the
ongoing forward window nor the original holdout is in scope.

## Results

| Window | Audited trades | Entry and exit supported | Median quote-reference net minus modeled net |
|---|---:|---:|---:|
| Exploration | 8 | 8 | +$0.077 |
| Validation | 1 | 1 | +$0.019 |
| Later historical | 6 | 6 | +$0.120 |

Every audited entry had at least one displayed ask at or below the cap
with size for the simulated order, and every exit had a usable displayed
bid within the specified lookback. This lends support to the modeled
price assumptions for these dates. It does not show that all quoted
sizes would have been available at real order arrival. The archived
minute and one-second quote windows, hashes, script, and audit are
under `data/quarantine/opening-model-trade-quote-audit/`.
