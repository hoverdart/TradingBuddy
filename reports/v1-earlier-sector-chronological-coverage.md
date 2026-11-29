# Earlier sector data for chronological recipe tests

Register before collection. Use the remaining members of the
existing liquidity-screen eligible group, XLV, XLK, and XLE.
Collect raw SIP one-minute bars for September 30, 2018 through
September 29, 2022. Use the already registered 2018–2020 and
2020–2022 calendar boundaries and verify regular-minute coverage
separately. XLF and SPY in those windows already have verified
archives. The original holdout and forward archive are outside
scope. This step measures data coverage only.

| Symbol | 2018–2020 missing / expected | 2020–2022 missing / expected |
|---|---:|---:|
| XLV | 59 / 195,270 | 6 / 196,020 |
| XLK | 57 / 195,270 | 5 / 196,020 |
| XLE | 65 / 195,270 | 5 / 196,020 |

All three SIP snapshots verified with unique timestamps and no
out-of-calendar regular minutes. The exact missing dates and
checksums are in the local reservation. These archives feed the
[fixed three-sector recipe test](v1-earlier-sector-chronological-models.md).
