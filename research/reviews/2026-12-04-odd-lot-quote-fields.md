# Odd-lot price reference for small orders

C13 asks whether a long entry price check changes when it can consider a
better displayed odd-lot offer with enough shares for the proposed order.
The SEC's Rule 605 guidance defines a displayed reference that compares
the national best offer with the best odd-lot offer. The candidate would
hold the order size, clock, price rule and exit assumptions common. The
proposal needs a verified consolidated feed that supplies both references
and their local receipt times. [SEC Rule 605 FAQ](https://www.sec.gov/rules-regulations/staff-guidance/trading-markets-frequently-asked-questions/frequently-asked-questions-rule-605-regulation-nms)

The consolidated feeds began publishing the best odd-lot bid and offer in
May 2026. The SEC's January order deferred the broader odd-lot depth
requirement in Rule 600(b)(69)(ii) until the first business day of May
2028. The CTA quote specification describes the odd-lot fields separately
from protected round-lot quotes. A displayed price and size can change
before an order reaches the displayed venue. [SEC confirmation of SIP dissemination](https://www.sec.gov/files/rules/proposed/2026/34-105655.pdf#page=91)
· [SEC January order](https://www.sec.gov/files/rules/exorders/2026/34-104612.pdf#page=5)
· [CTA quote specification](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=34)

## What the retained Alpaca quotes contain

The field inventory used the existing December 4 IEX transport preflight
and the December 3 XLF historical SIP basket window. Those archives were
selected earlier for receipt and coverage checks. The IEX inventory used
quotes received by each window's cutoff. The historical request retained
three page clocks from the next day. Its original quote receipts are unknown.

| Archive | Event window Eastern | Symbol | Quote records | Price fields |
| --- | --- | --- | ---: | --- |
| December 4 IEX stream | 11:10–11:11 a.m. | XLF | 1,463 | `bp`, `ap` |
| December 4 IEX stream | 11:10–11:11 a.m. | SPY | 10,111 | `bp`, `ap` |
| December 3 historical SIP | 9:59–10:00 a.m. | XLF | 1,194 | `bp`, `ap` |

Every record in each sample had the same field layout for its endpoint.
Each layout supplied one bid and one ask, with no separate best odd-lot
prices or sizes. The sampled endpoints leave the two-price comparison
unresolved. Alpaca's REST reference describes shares from November 3,
2025, and its general CTA/UTP notice announces that change. The WebSocket
schema still labels size in round lots. A same-event comparison supports
the historical REST share convention for sizes in the checked IEX
stream windows. A native same-session check for a share-count gate is
still open.
[Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotesingle-1)
· [Alpaca size change](https://docs.alpaca.markets/us/v1.1/changelog/marketdata-bid-and-ask-size-display-change)
· [Alpaca WebSocket quote schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#quotes)
· [Same-event size reconciliation](2026-12-04-iex-displayed-size.md#size-values-and-book-order-at-exact-event-times)

## A bounded NYSE sample confirms the field format

The audit retrieved compressed bytes 0 through 65,535 of the May 1,
2026 CQS channel 1 BOLO file from NYSE's public sample directory. The
range contained 6,413 complete CTA records. It supplied a SIP publication
time, sequence number, update indicator, and separate participant,
price, and size fields per side. [NYSE sample directory](https://ftp.nyse.com/Reference%20Data%20Samples/Daily_TAQ_Quotes_with_OL_BOLO/20260501/SPLITS_US_ALL_BOLO/)
· [Daily TAQ BOLO file specification](https://www.nyse.com/publicdocs/nyse/data/Daily_TAQ_Client_Spec_v4.3.pdf#page=36)

| Side | Blank price and size | Zero price and size | Positive price and size |
| --- | ---: | ---: | ---: |
| Bid | 1,077 | 4,611 | 725 |
| Offer | 1,769 | 4,211 | 433 |

The specification distinguishes an unchanged side from an absent
best quote. The sample encodes the absent-side price and size as zero
together. An eventual book decoder must apply the update indicator and keep
those states distinct before measuring spreads. This is a file-format
sample from one channel. The current acquisition time is the only local
receipt clock it supplies. Matched XLF and SPY quotes and real-time BOLO
entitlement remain unverified.

```sh
uv run --no-sync python scripts/audit_odd_lot_quote_fields.py --retain
uv run --no-sync python scripts/audit_odd_lot_quote_fields.py --nyse-prefix --retain
```

The private `odd-lot-quote-fields-v1` archive retains both field audits
and the raw NYSE range receipt. The raw range receipt has SHA-256
`326bccaf239c5903fdf5046c92325f9af0466fe7f773a546e4003eed47d292c0`.

## Reconstructing CTA updates in publication order

The decoder applies the CTA indicator to each side separately. An
unchanged side keeps its previous state and publication time. A clear
records an explicitly absent quote. A side remains unknown until its
first update or clear. A replacement price with zero or missing size
supplies a price with insufficient size evidence. The TAQ timestamps
are nanosecond Eastern clocks. The audit converts them to UTC while
retaining the Eastern session date. [CTA indicator table](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=53)
· [Daily TAQ time format](https://www.nyse.com/publicdocs/nyse/data/Daily_TAQ_Client_Spec_v4.3.pdf#page=9)

The retained prefix reconstructed 6,412 rows across 5,769 complete
publication groups and 163 symbols. Sequence numbers decreased 161
times between different symbols within one SIP timestamp. They increased
within each symbol. The audit applies the whole equal-time group and
validates sequence order per symbol. It leaves the final group out because
the byte range may end before the last update at that timestamp.

At the last reconstructed group on channel 1, 71 symbols had a best odd-lot
bid with positive size and 65 had an offer with positive size. The other
bids and offers had been explicitly cleared.

CTA's Network B routing table puts SPY on line B8 and XLF on line B12.
Using the Network A lines first as the file-numbering assumption, the
audit retrieved the same 64 KiB prefix from NYSE files 20 and 24. Each
contained the corresponding ETF. The report keeps the channels separate.
[CTA symbol routing](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=25)

| File channel | Candidate observed | Reconstructed rows | Publication groups | Cross-symbol sequence reversals |
| --- | --- | ---: | ---: | ---: |
| 1 | Neither ETF | 6,412 | 5,769 | 161 |
| 20 | SPY | 7,181 | 6,247 | 282 |
| 24 | XLF | 6,904 | 6,249 | 132 |

These samples preserve SIP publication sequence within each symbol. The
first round-lot and NBBO bytes for the ETFs did not reach their symbol
records. The clock comparison below adds a bounded historical SIP check.

```sh
uv run --no-sync python scripts/audit_odd_lot_quote_fields.py \
  --nyse-prefix --decode-cta --retain
uv run --no-sync python scripts/audit_odd_lot_quote_fields.py \
  --nyse-prefix --nyse-channel 20 --decode-cta --retain
uv run --no-sync python scripts/audit_odd_lot_quote_fields.py \
  --nyse-prefix --nyse-channel 24 --decode-cta --retain
```

## Dated lot sizes and quote increments

The CTA Symbol File contains the primary listing venue, round-lot shares,
and minimum price increment indicator. CTA's current timestamped format
describes the next SIP session and can be regenerated after the first
evening release. The audit records the generation time from the filename,
the first locally observed listing, and the first verified body receipt.
When a newer file is listed, its fields become available after its own
body arrives. [CTA Symbol File specification](https://www.ctaplan.com/publicdocs/ctaplan/CTA_Symbol_File_Specification_ETH.pdf#page=3)

Six dated snapshots from April 29 through December 3 reported the same
assignments. SPY had 40 shares per round lot and XLF had 100. Both listed
NYSE Arca and a one-cent minimum quote increment. The two timestamped
December 3 editions had identical bodies. The local archive acquired
both editions on December 4 after the market closed. The earlier daily
files carry their dates without a generation clock in the name. These
retrospective receipts leave pre-open local availability unresolved.

On December 4, the 8:13:43 p.m. Eastern directory receipt still had no
December 4 file. At 8:17:40.021579 p.m. Eastern, the listing showed
`CTA.Symbol.File.20261204.201325.csv`. TradingBuddy received its body at
8:17:40.618081 p.m. Eastern. The first edition for the December 7 session
again reported 40 shares for SPY, 100 for XLF, and one-cent increments
for both. The CTA files establish the lot assignments. The same-event
Alpaca comparison supplies separate vendor evidence about the stream
size fields.

The scheduled 8:42 p.m. Eastern follow-up observed a regenerated
edition, `CTA.Symbol.File.20261204.203425.csv`. Its filename shows
8:34:25 p.m. Eastern. The local listing arrived at 8:42:03.975955 p.m.,
and the verified body arrived at 8:42:05.716616 p.m. The two editions
contained identical 7,732-row bodies. The revised audit receipt has
SHA-256 `07a353210b85e357d9613f524643104145de229382b56bdff017870efe0d917d`.
The initial audit receipt has SHA-256
`de2876a5be282b3da2be148027451d776ae3df05abcf99a4d46135e91b1531be`.

```sh
uv run --no-sync python scripts/observe_cta_symbol_file.py \
  --file-date 2026-12-04 --audit --as-of 2026-12-05T01:17:41.024069Z --retain
uv run --no-sync python scripts/observe_cta_symbol_file.py \
  --file-date 2026-12-04 --audit --as-of 2026-12-05T01:42:06.185615Z --retain
```

## Matching historical offer clocks

The first public A round-lot file excerpt and the NBBO excerpt both
began with ticker A. The audit used that shared first symbol as a
decoder control. It matched the two round-lot files with the CTA odd-lot
records on ticker, SIP publication timestamp, and message sequence.
For each exact match, it read the national offer from the national
fields and verified the accompanying venue quote. The audit withheld
each file's trailing timestamp group. [NYSE sample directory](https://ftp.nyse.com/Reference%20Data%20Samples/Daily_TAQ_Quotes_with_OL_BOLO/20260501/)
· [NYSE Daily TAQ NBBO field specification](https://www.nyse.com/publicdocs/nyse/data/Daily_TAQ_Client_Spec_v4.3.pdf#page=29)

Of 13 ticker A odd-lot publications, 12 had the matching round-lot and
NBBO message. Five of those carried both a national offer and a
positive-size odd-lot offer. The other seven lacked at least one offer.
Multiple updates at one publication clock stay ordered by sequence, so
a later clear cannot erase the earlier message from its own comparison.

A separate six-second Alpaca SIP request covered the common early
portion of the retained SPY and XLF CTA excerpts on May 1, 2026,
starting at 4:00 a.m. Eastern. Ticker A had two exact matches where
both Alpaca prices, sizes, and venues agreed with the native NBBO
fields. The selected ETFs had only the Alpaca historical reference at
their exact timestamp, so the audit withholds clocks carrying distinct
Alpaca books or more than one CTA update for the same symbol. The
eligible coverage uses one positive two-sided quote at each clock.
[Alpaca historical SIP feed](https://docs.alpaca.markets/us/docs/historical-stock-data-1)

| ETF | CTA publication groups | Exact clock matches | Unique usable quote matches | Matches with a positive-size odd-lot offer |
| --- | ---: | ---: | ---: | ---: |
| SPY | 631 | 107 | 100 | 18 |
| XLF | 136 | 64 | 51 | 51 |

At those 18 SPY clocks, the displayed odd-lot offers were 1 to 3 cents
below the matched Alpaca offers. At the 51 XLF clocks, they were 12 to
79 cents below. The sample spans the first six seconds of the early
session. Direct native NBBO corroboration for the ETF messages and
original local arrival times remain open.

```sh
uv run --no-sync python scripts/audit_cta_offer_reference.py --retain
uv run --no-sync python scripts/audit_alpaca_cta_quote_clock.py --retain
```

The retained native control receipt has SHA-256
`aee7eaf03a84eb99232382c539c7a1e0cbfa025f0a1e697f89f458a31de76d29`.
The historical clock comparison receipt has SHA-256
`f412199486d37688981596c8fcd3e535055723dee1a06980e0f41a6e2e257213`.

## Public CQS wire playback

CTA publishes two small CQS playback files. The legacy control passed
the published block checksum on all seven blocks. Five of seven blocks
passed in the odd-lot fixture. The two mismatches were the four-message
round-lot block at sequence 533 (stored 12,325, computed 12,385) and the
odd-lot block at sequence 22 (stored 14,345, computed 4,181).
[CTA playback files and notes](https://ftp.nyse.com/cta_playback_test_data/)
· [CQS block checksum specification](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=18)

The second block contains a single test quote for ABJO with BOLO
indicator `F`. The bid and offer are both carried in the originating
participant quote. Their share counts are 33 and 20, respectively. The
first mismatched block contains four `QK` messages with BOLO indicator
`L`, which marks both odd-lot sides absent. These files exercise field
layout. The failing checksums and the playback boundary leave
production packet integrity and live receipt timing unverified.
[CQS odd-lot message layout](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=43)
· [CQS BOLO indicator table](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=53)

```sh
uv run --no-sync python scripts/audit_cta_odd_lot_playback.py --retain
```

The report receipt has SHA-256
`0ff7bc168d8b24e48aeab0920982c1c6509b49a2020fe5ada35cd15173c6d067`.

## A production CQS packet sample

Databento publishes a raw CQS capture for September 21, 2026. The audit
read the first 4 MiB of the compressed A-side file and discarded any
partial trailing packet. All 72,419 complete CQS blocks passed CTA's
checksum, including the 54,034 blocks with the specified one-byte pad.
The vendor capture clocks ran from 9:30:00.000000782 to
9:30:00.092159462 a.m. Eastern.
[Databento CQS capture](https://sample-pcaps-dl.databento.com/cta/20260921/ny4-cta-cqs-a-20260921T133000.pcap.zst)
· [Databento capture clock documentation](https://databento.com/blog/cta-utp-sip-pcaps)
· [CQS block framing](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=15)

| ETF | Observed quote messages | Messages carrying both offers |
| --- | ---: | ---: |
| SPY | 883 | 6 |
| XLF | 153 | 0 |

The six SPY messages had a four-share odd-lot offer one cent below the
national offer, which showed either 80 or 200 shares. In all six, the
national offer came from the long NBBO appendage and the odd-lot offer
came from the participant quote identified by BOLO indicator `J`.
All 153 XLF quote messages carried BOLO indicator `L`, marking both odd-lot
sides absent at those updates. The hardware packet times belong to the
vendor's Secaucus capture. The HTTP receipt records TradingBuddy's
December acquisition. TradingBuddy's live receipt time remains unknown.
[CQS quote appendage order](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=45)
· [CQS BOLO indicator table](https://www.ctaplan.com/publicdocs/ctaplan/CQS_Pillar_Output_Specification_ETH.pdf#page=54)

```sh
uv run --no-sync python scripts/audit_cta_production_capture.py --retain
```

The report receipt has SHA-256
`1f6a1c207457f8adb1a5d0f0ce6df560339f542fd498481b1ac7da0b8c9a4f76`.
