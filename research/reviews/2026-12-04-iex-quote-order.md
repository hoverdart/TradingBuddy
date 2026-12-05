# Order flow from displayed IEX quote changes

C14 asks whether changes to the displayed best bid and offer provide
information for a later decision beyond the latest bid and ask sizes.
Cont, Kukanov and Stoikov studied the relationship between order-flow
imbalance and price changes within the same interval. This proposal
would close the input window before the decision and use the same
subsequent observation window for both comparisons. The threshold,
horizon and exits remain open.
[Cont, Kukanov and Stoikov, The Price Impact of Order Book Events](https://doi.org/10.1093/jjfinec/nbt003)

An event-level comparison needs an ordered sequence of best-price and
displayed-size changes. IEX's native TOPS feed carries its transport
sequence on IEX-TP. The Alpaca WebSocket quotes carry the event time and
quote terms. The 11,574 archived records in this check shared one field
layout, with no exchange sequence field. The TradingBuddy archive
records the local receipt time of each delivered frame.
[IEX TOPS specification](https://storage.googleapis.com/assets-bucket/exchange/assets/IEX%20TOPS%20Specification%20v1.66.pdf#page=3)
· [Alpaca stock quote stream schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#quotes)

## Quote-order audit

The audit reused the December 4 IEX transport preflight from 11:10 to
11:11 a.m. Eastern. It read the original verified envelopes, limited
to quotes locally received by the end of that minute. A book means its
bid and ask prices, sizes and venues. Repeats are additional records
with the same six terms at the same event time.
[Original IEX preflight](2026-12-04-iex-displayed-size.md#december-4-late-morning-replication)

| Symbol | Quote records | Distinct event timestamps | Size-only conflicts | Price or venue conflicts | Repeated books |
| --- | ---: | ---: | ---: | ---: | ---: |
| SPY | 10,111 | 9,776 | 219 | 62 | 46 |
| XLF | 1,463 | 1,392 | 67 | 0 | 1 |

Event timestamps never decreased in recorded delivery order within
either symbol. Despite that ordering, 281 SPY timestamps and 67 XLF
timestamps carried multiple distinct books. Three SPY timestamps
initially showed one book and gained a competing book at a later local
receipt. The other conflicting timestamps already had more than one
book at their first local receipt. The result documents data coverage
for the proposed study.

```sh
uv run --no-sync python scripts/audit_iex_quote_order.py --retain
uv run --no-sync python scripts/audit_iex_quote_order.py \
  --opening-session 2026-12-07 --retain
```

The retained one-minute report has SHA-256
`7cfb5d687fe54cd0784366db33897528c568667c320fdf6ef7f4ea57fc2abe7e`.
The December 7 follow-up uses the existing opening capture and was
pending at this check. IEX's HIST page currently reports that direct
historical packet downloads are unavailable.
[IEX HIST download status](https://iextrading.com/trading/market-data/#hist-download)

## Native IEX sequence check

Databento's public IEX TOPS packet sample for August 22, 2023 supplied
an independent check of native sequence fields. The audit read its
first 4 MiB of compressed data, covering about 11.234 seconds of vendor
receipts after 9:30 a.m. Eastern. It checked message lengths, sequence
numbers, and stream byte offsets across all 144,585 complete segments
on the observed channel. All 144,584 adjacent pairs were continuous.
The message sequences ran from 239,977 through 396,277.
[Databento IEX TOPS dataset](https://databento.com/docs/datasets/iexg-tops)
· [IEX-TP sequence and offset fields](https://storage.googleapis.com/assets-bucket/exchange/assets/IEX_Transport_Specification.pdf#page=5)

The excerpt carried 147,213 quote messages, including 1,034 for SPY and
76 for XLF. No symbol had a repeated or decreasing quote event timestamp
in that excerpt. A synthetic IEX-TP case put two different books at
one event timestamp and recovered their distinct native sequences. It
also rejected a gap in either the sequence or byte offset.

The August 2023 capture has Databento's hardware receipt clocks. The
December 2026 Alpaca conflicts still need same-session native evidence.
The exchange's separately advertised 2018 TOPS example link returned
HTTP 401 when checked.
[IEX specifications and example links](https://www.iex.io/resources/trading/market-data)

```sh
uv run --no-sync python scripts/audit_iex_native_tops.py --retain
```

The retained sequence report has SHA-256
`0a8eb173d6f52e622f48162349431e5e21feabb881f76e958a0b847608f34d83`.
