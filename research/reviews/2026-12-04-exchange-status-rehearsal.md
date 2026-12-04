# Exchange trading-status evidence and entry readiness

Alpaca's status stream distinguishes CTA halt and resume messages.
Its UTP codes distinguish a volatility pause, return to quoting and
return to trading. The rehearsal treats the CTA limit-status code as a
blocked condition until an explicit resumption arrives. Informational
CTA messages such as price indications leave the governing status in
place. [Alpaca real-time stock data](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

The replay chooses the newest exchange event among status messages
already received on the current subscription. A late older message
can fill in historical context. The earlier comparison remains
bound to the original cutoff. Equal event timestamps with conflicting
states produce an unresolved status. A connection restart requires a
status receipt on the new subscription. [Status projection](../../src/tradingbuddy/research/alpaca_trading_status.py)

In the synthetic journal, the exchange halt denied entry, and a later
trading-resumption receipt cleared the exchange check for a new decision.
A repeat of the blocked decision stayed denied. Quotation resumption,
delayed-feed evidence and a reconnected stream without fresh status
each kept entry blocked. The operator halt still latched the journal
after the exchange resumed. [Offline status tests](../../tests/test_alpaca_trading_status.py)

At 09:13 UTC on December 4, read-only preflight checks confirmed SPY
and XLF status subscriptions on IEX and delayed SIP. Neither connection
received a status message during its 1.5-second observation. The test
endpoint authenticated and omitted `FAKEPACA` from its acknowledged
status subscriptions. These checks establish subscription behavior.
Actual receipt timing for a market halt and resumption remains open.
[Alpaca subscription protocol](https://docs.alpaca.markets/us/docs/streaming-market-data)
