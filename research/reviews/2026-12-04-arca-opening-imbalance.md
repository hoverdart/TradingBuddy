# NYSE Arca core opening imbalance

C8 asks whether the pre-open order imbalance contributes information
beyond the indicative match price in a later comparison at a common
regular-session decision time. Challet and Gourianov study how indicative
prices, matched volume, and imbalances evolve in U.S. opening and closing
auctions. The proposed price-only comparator and receipt rules are
TradingBuddy's design. State Street identifies NYSE Arca as the listing
exchange for both SPY and XLF.
[Auction study](https://arxiv.org/abs/1802.01921) · [SPY listing](https://www.ssga.com/us/en/institutional/etfs/state-street-spdr-sp-500-etf-trust-spy) · [XLF listing](https://www.ssga.com/us/en/intermediary/etfs/state-street-financial-select-sector-spdr-etf-xlf)

## Source and auction clocks

NYSE Arca schedules core opening imbalance publication from 8:00 a.m.
Eastern. At 9:29 the exchange stops accepting cancellation requests
for market-on-open and limit-on-open orders. At 9:29:55 the imbalance
freeze begins and the exchange stops accepting new orders of those types.
The scheduled core auction is at 9:30. The exchange defines a separate
message code for the core opening auction, early open, reopening, and
close. Its projected auction time and freeze fields are separate from
the auction's later execution record.
[NYSE auction schedule](https://www.nyse.com/trade/auctions) · [Current Pillar order imbalance specification](https://www.ice.com/publicdocs/nyse/data/NYSE_Pillar_Order_Imbalances_Client_Specification_v2.2n.pdf#page=7)

The published feed can skip a second when the calculated fields are
unchanged. A recorded message can establish a neutral imbalance.
Channel and subscription evidence must establish capture continuity.
Databento documents an Arca matching-engine timestamp and its own
capture-server timestamp. A live rehearsal would also bind the local
receipt and availability time. A historical download supplies its own
retrieval time.
[Databento Arca normalization](https://databento.com/docs/datasets/arcx-pillar#imbalance-normalization) · [NYSE TAQ order imbalances](https://www.nyse.com/market-data/historical/taq-order-imbalances)

## Quantity basis changed on November 13, 2025

Databento documents a change to the basis for paired shares, total
imbalance and market imbalance in its Arca data. Before November 13,
2025, those quantities refer to the indicative match price. Beginning
with the November 13 session they refer to the reference price. Each
record needs its Eastern session date and the price field that matches
that basis. To compare across the change, a future protocol would need
a sufficiently uniform definition or separate analyses by basis.
[Databento field mapping](https://databento.com/docs/datasets/arcx-pillar#imbalance-normalization)

The synthetic checks hold all input prices and quantities constant and
change the session across the documented boundary. The interpreter
reports the corresponding quantity basis, preserves the original side
and freeze state, and leaves the basis unavailable when its price is
undefined. A core opening update arriving one nanosecond late leaves
the earlier observation empty. An expected auction status and verified
execution are separate evidence. This check interprets one normalized
receipt. The future live collector would need to verify symbol mapping,
continuity, and transport provenance before selecting a receipt.
[Receipt interpreter](../../src/tradingbuddy/research/arca_opening_imbalance.py) · [Synthetic checks](../../tests/test_arca_opening_imbalance.py)

## Prospective comparison

One future comparison could hold the eligible sessions, decision clock,
indicative price information, later quote requirements and exit policy
common, and add the observed imbalance only to the challenger. Match the
baseline and challenger on the available inputs at the same decision time.
The observation time, persistence definition, threshold, risk checks,
and exit policy remain open. The existing broker's minute bars and
historical auction endpoints cover different data products. A local Arca
imbalance stream receipt remains unverified.
[Databento live imbalance offering](https://databento.com/blog/NYSE-imbalance-feeds) · [Alpaca historical auctions](https://docs.alpaca.markets/us/reference/stockauctions-1)

The exchange currently lists public NYSE Arca TAQ sample files for
July 1 and July 2, 2026. These dates fall within the sealed v0 holdout
range. The core opening receipt checks use synthetic inputs.
[NYSE Arca sample directory](https://ftp.nyse.com/Historical%20Data%20Samples/TAQ%20NYSE%20ARCA%20ORDER%20IMBALANCES/) · [v0 split dates](../../configs/experiment_v0.yaml)

## Public packet sample from June 2018

An older exchange sample provides a separate check of the historical
wire format. The compressed archive was received on December 4, 2026
at 14:03:02.666440 UTC. Its packet times span June 5, 2018 from
17:59:52.756286 to 21:34:10.693763 UTC. Replay verified 432,136 complete
packets on one captured UDP channel and resolved 8,574 Arca symbol
mappings. It found 410,863 closing imbalance messages, 3,271 messages
marked as early opening, and zero marked as core opening. SPY and XLF
both had symbol mappings. Neither symbol had any imbalance message
in the sample. The packet archive establishes message coverage in that
file. A prospective core opening stream and its local receipt times
remain unverified.
[Exchange packet sample directory](https://ftp.nyse.com/Real%20Time%20Data%20Samples/Arca%20XDP/) · [Historical XDP common specification](https://www.nyse.com/publicdocs/nyse/data/XDP_Common_Client_Specification_v2.1e.pdf) · [Historical imbalance message specification](https://www.nyse.com/publicdocs/nyse/data/XDP_Integrated_Feed_Client_Specification_v2.1b.pdf#page=17)

| Retained artifact | SHA-256 |
| --- | --- |
| Compressed exchange sample | `e9f2787585f9ba01912df681c998a99f65e49cc64c1f8979a103e8c67a50ee3b` |
| Local download receipt | `0081bb9a8e233855eae6a6f7e5a14a3bb47a7f60fc4a903052d39926c90482a3` |
| Coverage report | `7b7015b7adae0a6094a48bae0c76a5ddbde1647d71c9a10eb265c7b2d2701269` |

The private archive is under `data/quarantine/arca-imbalance-sample-v1`.

```sh
uv run --no-sync python scripts/audit_arca_imbalance_sample.py --retain
```
