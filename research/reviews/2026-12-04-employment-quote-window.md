# Employment Situation quote-liquidity feasibility

C7 asks whether a scheduled Employment Situation release calls for an
extra liquidity check before a regular-session XLF entry. A future
comparison would keep the decision clock, ordinary risk checks, exits
and costs common. The additional gate would apply only to eligible
release dates. The research question follows Federal Reserve work on
market reactions to macro announcements. New York Fed research also
documents changes in Treasury spreads around announcements. Both
motivate measuring quote quality directly for the ETFs under review.
[Federal Reserve announcement study](https://www.federalreserve.gov/econres/feds/macroeconomic-news-announcements-systemic-risk-financial-market-volatility-and-jumps.htm) · [New York Fed Treasury liquidity study](https://www.newyorkfed.org/research/staff_reports/sr27)

## Scheduled clock and reference date

BLS lists the November 2026 Employment Situation for December 4 at
8:30 a.m. Eastern, or 13:30 UTC. The program samples one minute on
each side of this scheduled time for XLF and SPY using historical SIP
quotes. The second window begins at 8:30 and ends just before 8:31.
The reference is the nearest prior full
Friday without an Employment Situation release. The calendar selected
November 20 because November 27 was an early close. Other news on the
reference date remains unverified.
[BLS release schedule](https://www.bls.gov/schedule/news_release/empsit.htm) · [NYSE trading calendar](https://www.nyse.com/trade/hours-calendars) · [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1)

The direct BLS calendar and release requests from the private collector
returned HTTP 403. The calendar entry was reviewed separately in the
published BLS schedule. This supplies the scheduled timestamp. The
first actual release receipt and the original market quote receipt
times remain unverified. The private schedule observation SHA-256 is
`00d254326c8fd8cdf4344f21948e732e19c0c97e847a7fb912cb2c076bf20dc2`.

## November 20 reference observations

One fully verified SIP response page supplied both symbols. All of
the updates below contained a two-sided, uncrossed quote with positive
displayed size. Median spreads weight each reported update equally.

| ETF | Updates before | Median spread before | Updates after | Median spread after |
| --- | ---: | ---: | ---: | ---: |
| SPY | 3,802 | 0.705 bp | 3,890 | 0.987 bp |
| XLF | 27 | 14.386 bp | 23 | 12.589 bp |

Replay reproduced the reference report. Its SHA-256 is
`4f8b6a1b096318a2041c6da2aaa4660db24ac8f4b58ea7e65db7af16a8e176d7`.
The December 4 SIP request is loaded for 8:48 a.m. Eastern, after the
historical feed delay. This premarket comparison measures source
coverage and spreads. A future regular-session study still needs
multiple release dates, matched controls, verified release receipts
and a frozen liquidity rule.

Replay the reference from the private archive with

```sh
uv run --no-sync python scripts/audit_employment_quote_window.py --reference-only
```

[Quote-window audit](../../scripts/audit_employment_quote_window.py) · [Boundary tests](../../tests/test_employment_quote_window.py)

## Live IEX receipt observation

On December 4, the read-only latest-quotes request for SPY and XLF
returned a subscription error for SIP and HTTP 200 for IEX. Both IEX
quotes carried December 3 event timestamps. A separate IEX WebSocket
preflight authenticated and acknowledged both quote subscriptions at
11:00:32.799 UTC. Replay reproduced that acknowledgement from the
original inbound frames. IEX lists 8:00 a.m. Eastern as the start of
its premarket session, which covers the planned quote windows.
[Alpaca latest quotes](https://docs.alpaca.markets/us/reference/stocklatestquotes-1) · [Alpaca stock stream](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data) · [IEX trading hours](https://www.iex.io/resources/trading/trading-hours-holidays)

The IEX observer is loaded to start at 8:28 a.m. Eastern. It saves
the original inbound quote frames and their local receipt times. For
each minute, replay counts event-time updates and the subset actually
received by that minute's end. An interrupted stream leaves a transport
flag in the report. In the fixture, each minute contained two events
and only one arrived by its boundary. Partial evidence remained
inspectable after a recorded connection interruption. The scheduled
IEX capture and historical SIP report use separate archives and give
separate coverage measurements.

The private IEX preflight frames SHA-256 is
`e3d78da2fd7d9b54cf05c3e952580d67b17e00b2b7b62a3cc3574f937b6609fe`.
Replay the acknowledgement with

```sh
uv run --no-sync python scripts/observe_employment_iex_quotes.py verify \
  --attempt iex-c3fab785859e43a0993b94706ee6fd66
```

[IEX observer](../../scripts/observe_employment_iex_quotes.py)
