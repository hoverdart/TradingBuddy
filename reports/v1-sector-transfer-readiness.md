# Data readiness for the remaining eligible sectors

The original non-performance liquidity screen ranked XLF, XLV, XLK
and XLE among the eligible instruments. XLF and XLV already have
transfer inputs. Collect XLK and XLE to complete this fixed group.
Use raw SIP one-minute data for each over the same September 30,
2022 to May 29, 2026 span. Check coverage separately for training,
exploration and validation, leaving gaps unfilled. Exclude the
original holdout and forward dates. This step checks metadata and
coverage only.

## Verified coverage

| Instrument | Training missing / expected | Exploration missing / expected | Validation missing / expected |
|---|---:|---:|---:|
| XLK | 5 / 194,670 | 23 / 129,360 | 0 / 32,370 |
| XLE | 4 / 194,670 | 0 / 129,360 | 0 / 32,370 |

Both raw SIP snapshots verified, with unique timestamps and no
out-of-calendar regular minutes. The exact missing dates, request
bounds and checksums are in
`data/quarantine/xlk-xle-transfer/reservation.json`. No outcomes were
calculated in this collection step.
