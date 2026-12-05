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
uses historical IEX REST data from 2023. The observed offsets describe
these aligned sequences. The separate December 2026 comparison below
uses original local stream frame receipts.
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

## One-second quote paths at their receipt cutoffs

The coverage check uses 60 consecutive one-second intervals in each
of the existing December 4 captures. Each right boundary admits
frames received by that time and quote events strictly before it.
A path requires a visible seed from before the interval, at least one
in-interval update and a single usable IEX book at each event time in
the path. The latest-book check uses just the newest visible event.
Exact same-time book repeats count as one book. The one-second grid
describes coverage. C14's decision horizon stays unresolved.

| Eastern window | Symbol | Seconds with a usable latest book | Seconds with a conflicting update | Seconds with a conflicting seed | Seconds with an unambiguous path |
| --- | --- | ---: | ---: | ---: | ---: |
| 11:10–11:11 a.m. | SPY | 59 | 56 | 0 | 4 |
| 11:10–11:11 a.m. | XLF | 58 | 30 | 1 | 29 |
| 3:29–3:30 p.m. | SPY | 59 | 60 | 3 | 0 |

Every window lacked a seed for its first second because the audit
starts at the first market timestamp covered by the archive. One XLF
second had no timely update. The exclusion counts can overlap. A
later-arriving book can change the carry-in at a later cutoff. It
cannot change an earlier result. The verified transport receipts
establish local visibility. Exchange sequence and event completeness
still require native evidence.

IEX's public HIST index returned HTTP 403 at 9:16:04 p.m. Eastern on
December 4. The exchange's download page also reported that direct
historical packet downloads were unavailable. Databento lists IEX TOPS
history and an MBP-1 sequence field. The December comparison still
needs an entitled sample with its IEX-specific sequence verified.
[IEX HIST download status](https://iextrading.com/trading/market-data/#hist-download)
· [Databento IEX TOPS catalog](https://databento.com/datasets/IEXG.TOPS)
· [Databento MBP-1 schema](https://databento.com/docs/schemas/mbp-1)

```sh
uv run --no-sync python scripts/audit_iex_quote_path_coverage.py --retain
```

The retained coverage report has SHA-256
`df80c7dffd0d37c0aea27bf9488c5f27fcd06528c49b589b567a97575f888abd`.

## Competing sizes between unchanged quotes

At unchanged bid and ask prices, the event contribution defined by
Cont, Kukanov and Stoikov reduces to the change in bid size minus the
change in ask size. Across a run of identical prices on both sides,
intermediate sizes cancel when summed. The future C14 calculation
could use this property for a conflict between visible books with
those same prices and venues. It would still require an unambiguous carry-in
and final book, and all competing updates would have to be usable.
[The Price Impact of Order Book Events, section 2.1](https://arxiv.org/pdf/1011.6402#page=4)

For example, start with a bid of 10 shares at $100, observe competing
sizes of 20 and 30 at that price, and end with 50 at $100. With the
ask fixed, both orders give the same 40-share change. If the final
50 shares instead arrive at $101, the two orders give 70 or 60
shares under the equation. The latter case remains unresolved under
this check, as does a tied final book with no visible successor.

| Eastern window | Symbol | Seconds with an unambiguous path | Seconds after also accepting bracketed fixed-price ties |
| --- | --- | ---: | ---: |
| 11:10–11:11 a.m. | SPY | 4 | 9 |
| 11:10–11:11 a.m. | XLF | 29 | 54 |
| 3:29–3:30 p.m. | SPY | 0 | 0 |

These are counts under a sufficient condition for the visible sum to
be independent of tied rows' order. The audit evaluates quote fields
and receipt times. The size-change calculation above uses synthetic
data. The result leaves exchange sequence and completeness open, and
the C14 registration remains unchanged.

```sh
uv run --no-sync python scripts/audit_iex_quote_path_coverage.py \
  --count-fixed-price-ties --retain
```

The retained report including the fixed-price counts has SHA-256
`c3a98da2dd2a3e61ce84d4223e635aa1b5acb7b3677d02697b9ccd60da11dc71`.

## Size ties at a better price than their neighbors

The fixed-price check has a second sufficient condition when one of
the neighboring quotes changes price. Require competing books to
agree on the bid and ask prices within the tie. On each side where
the size changes, the tied bid must be at least as high as both
neighboring bids, and the tied ask must be at least as low as both
neighboring asks. A side with constant size needs no comparison to
its neighboring prices. The same unambiguous endpoints and receipt
cutoff apply.

On the bid, an incoming move to a higher price adds the first size
inside the tie. A later move to a lower bid subtracts the last size.
Equal-price boundary steps include those same terms. They cancel the
intermediate differences regardless of the order inside the tie. A
lower ask has the analogous cancellation with reversed signs. If a
variable side has a more competitive neighbor, the check abstains.
The audit compares quote fields for coverage on the existing
December 4 windows and the scheduled full openings.
[The Price Impact of Order Book Events, section 2.1](https://arxiv.org/pdf/1011.6402#page=4)

| Eastern window | Symbol | Seconds with fixed-price ties allowed | Seconds with size-only ties allowed under the broader condition |
| --- | --- | ---: | ---: |
| 11:10–11:11 a.m. | SPY | 9 | 12 |
| 11:10–11:11 a.m. | XLF | 54 | 55 |
| 3:29–3:30 p.m. | SPY | 0 | 2 |

Synthetic fixtures tested both orders of a tie against the paper's
event contribution. The archived result counts intervals that meet
the structural conditions. Source event completeness and the original
exchange sequence remain unresolved.

```sh
uv run --no-sync python scripts/audit_iex_quote_path_coverage.py \
  --count-size-only-ties --retain
```

The retained report has SHA-256
`f815a19061c874689cdd0fcf2aef5c5bae8b51720f575e6c2143bda06539fff4`.

## Full-opening follow-up

The same one-second coverage and both size-tie checks can read the
existing verified 30-minute opening archive. They wait for the
archive receipt before reporting any of its 1,800 cutoffs per symbol.
The December 4 full-opening connection did not subscribe to quotes.
The December 7 opening capture was pending at the December 4 check.

The local LaunchAgent `org.tradingbuddy.iex-quote-path-opening-dec07-10`
is loaded for 11:15 a.m. Eastern on December 7–10. It reads the
existing capture and retains the coverage report when verification is
available. The updated deployment reproduced the December 4 report
containing both tie counts byte for byte and returned `pending` for
December 7. A launchd check exercised the off-date guard and exited 0.
The first scheduled opening report remains pending.

```sh
uv run --no-sync python scripts/audit_iex_quote_path_coverage.py \
  --opening-session 2026-12-07 --count-size-only-ties --retain
```
