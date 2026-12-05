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
schema still labels size in round lots. This check preserves the raw size
values and leaves IEX stream size units unresolved for a share-count gate.
[Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotesingle-1)
· [Alpaca size change](https://docs.alpaca.markets/us/v1.1/changelog/marketdata-bid-and-ask-size-display-change)
· [Alpaca WebSocket quote schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#quotes)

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
