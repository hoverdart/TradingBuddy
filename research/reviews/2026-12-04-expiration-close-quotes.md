# Monthly expiration and closing quote conditions

C10 asks whether a future late-day XLF decision needs a new
quote check near the close on standard monthly options expiration
days. Ni, Pearson and Poteshman study how underlying stock prices
cluster around option strikes at expiration. The proposed quote
check tests a separate question using underlying equity book
updates. [Ni, Pearson and Poteshman](https://doi.org/10.1016/j.jfineco.2004.08.005)

## Historical observation design

The OCC calendar identifies October 16 and November 20 as the
two monthly expiration Fridays before December 18. Each date is
paired with the full session one week earlier, October 9 and
November 13. On each date the audit compares 3:49–3:50 with
3:59–4:00 p.m. Eastern for SPY and XLF. The upper endpoints are
excluded. The final window ends at NYSE Arca's scheduled equity
close. Weekly options can also expire on comparison Fridays.
[OCC 2026 expiration calendar](https://www.optionseducation.org/getcontentasset/78d096fb-a61e-4120-b84a-35b631b58c4b/dfc3d011-8f63-43f6-9ed8-4b444333a1d0/2026-expiration-calendar-12-16-final.pdf) · [NYSE Arca trading hours](https://www.nyse.com/trade/hours-calendars)

Each second contributes at most one spread from its latest
unambiguous two-sided book. The audit leaves gaps in the series
when no eligible book is present. It compares the change in
median spread from the reference minute to the final minute
on each date. IEX and SIP were requested and retained separately.
These are exchange event-time observations from later historical
retrievals.
[Historical quotes API](https://docs.alpaca.markets/us/reference/stockquotes-1) · [C10 audit](../../scripts/audit_expiration_close_quotes.py)

## Historical observations

All 16 symbol-windows per feed supplied eligible books. IEX
returned 130,219 records across 23 pages and supplied 933 of 960
eligible seconds. SIP returned 242,573 records across 34 pages
and supplied 945 of 960 eligible seconds.

| Expiration | Feed | ETF | Expiration final minus reference (bp) | Comparison final minus reference (bp) | Difference between dates (bp) |
| --- | --- | --- | ---: | ---: | ---: |
| October 16 | IEX | SPY | +0.458 | +0.193 | +0.265 |
| October 16 | SIP | SPY | −0.0003 | −0.128 | +0.128 |
| October 16 | IEX | XLF | −0.004 | +0.002 | −0.006 |
| October 16 | SIP | XLF | −0.004 | +0.002 | −0.006 |
| November 20 | IEX | SPY | −0.268 | +0.663 | −0.931 |
| November 20 | SIP | SPY | −0.215 | −0.0002 | −0.215 |
| November 20 | IEX | XLF | +0.012 | −0.004 | +0.016 |
| November 20 | SIP | XLF | +0.012 | −0.004 | +0.016 |

Relative to the comparison day, SPY's final-minute spread
change was higher in October and lower in November on both
feeds. XLF's within-session median changed by less than 0.02 bp
in all eight feed-date cases. The XLF IEX gaps still varied
within a session. On October 16 the longest gap fell from
2.297 s in the reference minute to 1.038 s in the final minute.
Two pairs establish coverage and describe the quotes around these
clocks. The role of expiration and the original local receipt
times remain unresolved.

The two reports are retained under
`data/quarantine/expiration-close-quotes-v1/` in the private
forward archive.

| Report | SHA-256 |
| --- | --- |
| IEX | `3dddf826b6ce9db3211e036fc36a59f893deaf5b114df762435d2c6540305721` |
| SIP | `16e6fea744b18e64d32745976ff0c683ac5cd7297937bc7b796a846fb0275d03` |

```sh
uv run --no-sync python scripts/audit_expiration_close_quotes.py --feed iex --retain
uv run --no-sync python scripts/audit_expiration_close_quotes.py --feed sip --retain
```

## December comparison

December 18 and December 11 are the corresponding prospective
Friday pair. December 18 is a compound observation. The standard
monthly expiration coincides with the scheduled SPY ex-date and
the quarterly Select Sector index reweighting after the equity
close. Keep these calendar facts with any quote receipts. A
future comparison that seeks to identify a monthly-expiration
effect needs separate observations in non-quarterly months.
[OCC expiration calendar](https://www.optionseducation.org/getcontentasset/78d096fb-a61e-4120-b84a-35b631b58c4b/dfc3d011-8f63-43f6-9ed8-4b444333a1d0/2026-expiration-calendar-12-16-final.pdf) · [State Street SPY schedule](https://www.ssga.com/library-content/products/fund-data/etfs/us/distribution/SPDR_Dividend_Distribution_Schedule.pdf#page=3) · [S&P Select Sector methodology](https://www.spglobal.com/spdji/en/documents/methodologies/methodology-sp-us-indices.pdf#page=13)
