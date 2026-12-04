# Which trades enter the opening VWAP?

The December 1–3, 2026 pilot covers the first two regular-session
minutes of SPY and XLF, the three completed sessions in the forward
decision window at the time of collection. Both funds list on NYSE Arca,
which schedules its core open at 9:30 a.m. Eastern. The audit compares
historical Alpaca SIP trades, raw minute bars and auction records.
[SPY listing](https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy),
[XLF listing](https://www.ssga.com/us/en/intermediary/etfs/state-street-financial-select-sector-spdr-etf-xlf),
[NYSE Arca schedule](https://www.nyse.com/trade/trading-information)

Alpaca applies the strictest applicable condition on each trade. For
example, an odd lot can count toward volume and trade count while its
price stays outside the VWAP calculation. The official-open message `Q`
updates neither volume nor VWAP. An eligible opening trade `O` can
update both. The reconstruction follows the documented minute rules for
Tape B. [Alpaca bar aggregation](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

## Findings

- The archive contains 36,946 trade reports. All 12 minutes reproduced
  the reported volume, trade count and VWAP to six decimal places.
  Each minute's VWAP denominator was smaller than its reported volume.
- The Arca opening-trade and official-open records matched across the
  trades and auctions endpoints in all six symbol-sessions. The first
  minute's bar-open price equaled the Arca opening-trade price in one
  of the six. The Arca opening trade accounted for 12.5% to 39.2% of
  the volume eligible for the first-minute VWAP.
- Weighting the two published minute VWAPs by reported bar volume gave
  a different value from weighting all eligible trades directly in each
  of the six symbol-sessions. The largest absolute difference was 0.685
  cents per share. This compares two calculations over identical time
  windows. It establishes the price-definition difference in this sample.

## Candidate for a later test

The notebook's VWAP-recovery candidate can compare an auction-inclusive
eligible-trade VWAP with the same reference excluding the confirmed
primary opening-auction print. For each version, a candidate would
require an earlier completed minute closing below its reference and a
later completed minute closing at or above its reference. Each comparison
would use a reference constructed from earlier available observations.
The pair would use the same decision clock, entry and exit rules, and
execution assumptions. The wick rule can be compared separately once
both VWAP definitions are registered. The horizon, number of attempts,
and order rules remain open. [Candidate C1](../working-notebook.md#6-ideas-that-could-challenge-h1-and-h2-later)

Historical message timestamps establish how the records were assigned
to minutes in this audit. Original receipt times and correction history
at a decision cutoff still need prospective evidence. The registered
wick rule uses a completed-bar typical-price proxy, which has its own
definition. [V0 VWAP calculation](../../src/tradingbuddy/features.py)

## Reproduction

Three read-only Alpaca historical endpoints supplied nine snapshots and
twelve response pages. The private archive under
`data/quarantine/opening-vwap-definition-v1/` keeps request parameters,
UTC retrieval times, raw bytes, page hashes and continuation tokens.
The checksummed audit links the nine source snapshots and publishes the
arithmetic findings. [Historical trades](https://docs.alpaca.markets/us/reference/stocktrades-1),
[Historical bars](https://docs.alpaca.markets/us/reference/stockbars-1),
[Historical auctions](https://docs.alpaca.markets/us/reference/stockauctions-1)

```sh
uv run --no-sync python scripts/audit_opening_vwap_definition.py
```

`definition.json` SHA-256 is
`bb0d9ce7fb7a2df505423c9e505f04eeb984e10b3d6ccebb815f2a207a488636`.
