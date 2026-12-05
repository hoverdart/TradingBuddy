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
sizes, venue codes and a market timestamp. The first receipt pilot
uses SPY IEX quotes. Extending the study to consolidated quotes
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

## What later IEX history can reconstruct

The same-feed comparison builds the same 60-boundary grid from the
historical page bundle using its exchange event timestamps. It compares
that retrospective projection with the books actually received by each
boundary. The comparison records changes in book availability, event
time and displayed terms. It becomes available after the last historical
page arrives. The original stream remains the evidence for local receipt
times. [Comparison audit](../../scripts/audit_iex_queue_coverage.py)

| One-second boundary result | Count |
| --- | ---: |
| Same latest event and displayed books | 9 |
| History selected a newer event with the same availability status | 49 |
| History selected a conflicting book where the stream had a usable book | 2 |

The two availability differences occurred at 3:29:31 and 3:29:47 p.m.
Eastern. At 3:29:25 p.m. both views had conflicting sizes, at different
event times. A replay one microsecond before the terminal page kept the
comparison pending. The comparison receipt has SHA-256
`681bb4e0727abb9156174907a84f99a58cb64e79d58fc18df6c0e1a89783208b`.

## December 4 late-morning replication

The stored 11:10–11:11 a.m. Eastern transport preflight supplied a
second minute on the same feed, with SPY and XLF checked separately.
The verifier reproduced the original WebSocket receipt and compared
it with each symbol's saved historical pages. Every boundary used the
same one-second rule as the afternoon pilot.

| Boundary check | SPY | XLF |
| --- | ---: | ---: |
| Stream quotes received by the minute cutoff | 10,111 | 1,463 |
| Unambiguous live book from the completed second | 59 | 57 |
| Unambiguous live book from an earlier second | 0 | 1 |
| Conflicting latest live books | 1 | 2 |
| Same latest event and displayed terms in both views | 38 | 52 |
| Newer historical event with the same availability status | 21 | 7 |
| Usable historical book where the live book conflicted | 1 | 1 |

At 11:10:20 a.m. for SPY and 11:10:05 a.m. for XLF, live quotes at
the latest visible timestamp agreed on prices and differed on sizes.
Each historical view selected a newer usable book. The exact quotes
first arrived in the stream 3.561 ms after the SPY boundary and
9.327 ms after the XLF boundary. In the afternoon SPY pilot the
availability discrepancy went the other way at two boundaries. These
observations cover quote delivery and field agreement in two minutes.

The XLF historical response completed at `16:14:42.550451 UTC`.
The SPY comparison became available after its second page at
`16:14:44.474142 UTC`. The retained receipt has SHA-256
`3939c7ccdb5ef09017d25ede93ef1199e7e213d263ab0c8c0640ddf5aa8e4bfb`.

```sh
uv run --no-sync python scripts/audit_iex_queue_coverage.py --preflight \
  --compare-history-as-of 2026-12-04T16:14:44.474142Z --retain
```

## Size values and book order at exact event times

The comparison matched the bid and ask prices, venue codes and sizes
at each event timestamp shared by the timely WebSocket receipts and
later IEX historical response. It tested size agreement only where
each source supplied one distinct, usable IEX book with the same
prices. The audit also checked equal-time book sets, multiplicity and
the order in which the distinct books first appeared.

| December 4 window Eastern | Symbol | Shared timestamps | Eligible size pairs agreeing as recorded | Shared timestamps with conflicting books | Conflicting book sets in a different order |
| --- | --- | ---: | ---: | ---: | ---: |
| 11:10–11:11 a.m. | SPY | 9,776 | 9,495 | 281 | 149 |
| 11:10–11:11 a.m. | XLF | 1,392 | 1,325 | 67 | 29 |
| 3:29–3:30 p.m. | SPY | 16,996 | 16,032 | 964 | 499 |
| Total | | 28,164 | 26,852 | 1,312 | 677 |

All eligible pairs agreed on both raw size values. Zero pairs agreed
after multiplying the stream sizes by the dated CTA round lot of 40
shares for SPY and 100 shares for XLF. This supports a share-count
interpretation for the checked stream values under Alpaca's historical
REST schema. Alpaca's WebSocket schema still labels the size fields in
round lots. An independent native December 4 capture remains open.
[Alpaca historical quote sizes](https://docs.alpaca.markets/us/reference/stockquotesingle-1)
· [WebSocket quote fields](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#quotes)

The two sources agreed on the set of distinct books at every shared
timestamp. Multiplicity differed at 105 timestamps. In the afternoon
the historical archive also contained 26 timestamps absent from the
stream by the cutoff. The live archive provides the original local
arrival order. TradingBuddy received the CTA file at 8:14:56.802635 p.m.
Eastern, after both windows. The retained comparison receipt has
SHA-256 `4a9bbdd0727786c4e73e7df36028ae5178c4903c20e8c46f891530f31c0167ac`.
[Dated CTA source](2026-12-04-odd-lot-quote-fields.md#dated-lot-sizes-and-quote-increments)

```sh
uv run --no-sync python scripts/audit_iex_quote_size_reconciliation.py --retain
```

## December 7 to 10 opening observations

The follow-up uses the 9:30–10:00 a.m. Eastern IEX capture already
scheduled for XLF and SPY on each of four consecutive sessions.
It checks 1,800 fixed second boundaries per ETF and records fresh,
older, missing, unusable and conflicting displayed books. The receipt
projection keeps the latest event and all distinct books at that
event within each second. Identical copies retain the earliest local
receipt. An event exactly on a boundary first qualifies at the next
second.

The archive-only audit is scheduled for 11:05 a.m. Eastern, after
the existing historical quote retrieval. It requires the original
verified quote capture. A later historical comparison becomes visible
per ETF when its terminal page arrives. Each ETF retains a separate
coverage report. The December 4 market-opening archive was classified
as `quotes_not_subscribed`. The scheduled December 7 capture remains
pending. The full-window fixture verified all 1,800 boundaries and
the earlier one-minute receipts reproduced byte for byte.

```sh
uv run --no-sync python scripts/audit_iex_queue_coverage.py \
  --opening-session 2026-12-07 --retain
```
