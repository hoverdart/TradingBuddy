# Fractional sizing for the sector funding control

Whole-share sizing left gaps between the target budget and invested
dollars, even when every sector received a share. This diagnostic uses
the same 45 complete 2019 SIP quote vectors and every three-fund subset.
It applies today's fractional precision to the archived asks. Alpaca
introduced fractional trading in 2021, so this is a sizing comparison
with today's precision, separate from historical broker eligibility.
[Whole-share exposure audit](2026-12-03-sector-exposure-matching.md) · [Alpaca launch announcement](https://alpaca.markets/blog/fractional-trading/)

## Sizing and results

On each snapshot, divide $1,000 across the eleven-fund control and
across each three-fund subset. Separately, size the eleven-fund control
to the actual amount representable by each prior three-fund whole-share
basket. Floor the total to cents and distribute leftover cents one per
sleeve in ticker order. For the quantity check, divide each cent budget
by the archived ask and round down to nine decimal places in shares.
Test both grids against a $1 buy-size check and displayed ask size
under the historical round-lot convention. The last step is a quote
capacity check. [Alpaca fractional precision](https://docs.alpaca.markets/us/docs/fractional-trading) · [Archived quote lot convention](2026-12-03-sector-spread-and-funding.md)

| Allocation | Cases | Every sleeve met both size checks | Smallest sleeve | Largest notional cash gap |
| --- | ---: | ---: | ---: | ---: |
| Eleven funds, $1,000 | 45 | 45 | $90.90 | $0.00 |
| Three funds, $1,000 | 7,425 | 7,425 | $333.33 | $0.00 |
| Eleven funds, matched to whole-share three-fund basket | 7,425 | 7,425 | $70.96 | $0.00 |

All matched budgets in this archive were already on the cent grid. The
largest individual sleeve difference from its exact equal-dollar target
was below one cent. The largest cash gap after the quantity truncation
was below $0.000001 in the ask arithmetic. These figures describe initial
sizing, with fees, broker rounding, available cash across rebalances and
actual execution outside the measurement.

## Broker observation

All eleven `GET /v2/assets/{symbol}` responses from Alpaca's paper
endpoint on December 3 Pacific time identified an active, tradable,
fractionable US equity. The read captures asset flags at that time.
Alpaca documents day-only time in force for fractional US-dollar orders,
without opening-auction or immediate-or-cancel eligibility in that table.
A comparison that requires the entire basket at a shared timestamp
still needs a partial-fill and cancellation convention, including cash
settlement for mismatched legs. v0 keeps its whole-share cash model.
[Asset endpoint](https://docs.alpaca.markets/us/reference/get-v2-assets-symbol_or_asset_id) · [Alpaca time-in-force table](https://docs.alpaca.markets/us/docs/orders-at-alpaca#fractional-orders-usd)

## Reproduction

`uv run --no-sync python scripts/audit_sector_fractional_funding.py`
replays the quote and whole-share archives. The arithmetic receipt
SHA-256 is `7e413382e9094313c1506a8c47377cc92a0dfe1ead578089f560095b3e4b8134`.
`uv run --no-sync --env-file .env python scripts/audit_sector_fractional_funding.py assets`
records a new read-only asset observation. The original observation
receipt SHA-256 is `372e51c8e28dc928998e4d432cc931046c862c3ddc33ec832daa5f3d046ba1eb`.
Both receipts are stored in ignored quarantine storage.
