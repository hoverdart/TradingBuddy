# Displayed bid and ask size on IEX

C11 asks whether displayed size at the best bid and ask helps explain
the direction of the next midquote move on the same venue. Gould and
Bonart studied the normalized difference `(bid size − ask size) /
(bid size + ask size)` on Nasdaq order-book data. Their sampling clock
was defined between successive midquote changes. TradingBuddy's proposed
comparison would sample on a fixed clock chosen before the next move,
and compare models with and without the size input on the same
eligible observations. [Gould and Bonart](https://arxiv.org/abs/1512.03492)

IEX describes its top-of-book quotes as aggregate displayed interest at
each best price. The Alpaca stream provides separate bid and ask prices,
sizes, venue codes and a market timestamp. The proof below uses only
IEX quote receipts for SPY. Extending the study to consolidated quotes
would require a separate feed definition and size convention. An eventual
execution study would also need the price and liquidity available at the
order's actual arrival. [IEX historical data description](https://iextrading.com/trading/alerts/2017/014/) · [Alpaca quote schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#quotes)

## December 4 receipt coverage

The feasibility check reused the already archived 3:29–3:30 p.m.
Eastern C3 window. At each second boundary, it used only quotes with an
earlier market event and a local receipt by the boundary. Both venue
codes had to identify IEX, both displayed sizes had to be positive
integers, and the bid had to be below the ask. Distinct books sharing
the latest visible event time left the boundary unresolved.

| Check | December 4 result |
| --- | ---: |
| SPY quote receipts by the minute cutoff | 18,055 |
| Boundaries with an unambiguous book from the completed second | 59 of 60 |
| Boundaries with a conflicting latest book | 1 |
| Largest exchange event age among usable boundaries | 263.976 ms |

At 3:29:25 p.m. Eastern the latest event was
`20:29:24.953366122 UTC`. Two IEX quotes shared the same prices and
event timestamp but gave different displayed size pairs. That boundary
could support a price-only input, while the size input was unresolved.
This pilot checked input availability, with the outcome label and
strategy still untested. [Receipt audit](../../scripts/audit_iex_queue_coverage.py)

```sh
uv run --no-sync python scripts/audit_iex_queue_coverage.py --session 2026-12-04 --retain
```

The retained receipt SHA-256 is
`b47bd82d9852b8cff02ab77fba58f8a7f943334aba53ea9c6386c00ecb2fa29e`.
