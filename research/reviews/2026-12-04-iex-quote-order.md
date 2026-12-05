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

## Same-session Alpaca clock and size comparison

Two separate Alpaca historical IEX requests covered the first 11 whole
seconds of the August 22, 2023 sample. None of the Alpaca timestamps
matched a native event, native send, or Databento capture timestamp
exactly for the same symbol. The comparison then searched for the
earliest and latest possible matches of the full ordered bid and ask
price series. It compared size only at positions where both matches
agreed. This aligns all 1,051 Alpaca rows uniquely within the two
retained sequences, with one additional native XLF quote in the window.

| Symbol | Native quotes | Alpaca quotes uniquely aligned | Both sizes equal floored 100-share lots | Aligned native quotes with a partial lot | Median Alpaca timestamp after native event |
| --- | ---: | ---: | ---: | ---: | ---: |
| SPY | 979 | 979 | 979 | 507 | 294.929 µs |
| XLF | 73 | 72 | 72 | 7 | 307.018 µs |

The observed size mapping agrees with Alpaca's historical round-lot
documentation and the applicable 100-share convention. The spot check
uses historical IEX REST data from 2023. Alpaca's original local frame
receipts and the units of the December 2026 live stream remain unverified.
The observed offsets describe these aligned sequences.
[Alpaca historical quote size fields](https://docs.alpaca.markets/us/reference/stockquotesingle-1)
· [SEC pre-November 2025 round-lot methodology](https://www.sec.gov/featured-topics/market-structure-analytics/market-activity-report-methodology)

```sh
uv run --no-sync python scripts/audit_iex_historical_quote_clocks.py --retain
```

The comparison receipt has SHA-256
`ea5cf2261738f8fee9619b2094f0f2f16acf48e7336c449dc55fca078deefc9d`.

On December 4, 2026, the Alpaca WebSocket and historical IEX records
contained the same six quote terms across all 28,164 shared event
timestamps in the selected windows. Their ordering differed at 677
of the 1,312 shared timestamps with multiple distinct books. This
comparison records what each Alpaca endpoint delivered. Native
sequence numbers for those December updates remain unverified.
[Same-event quote order comparison](2026-12-04-iex-displayed-size.md#size-values-and-book-order-at-exact-event-times)
