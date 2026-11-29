# XLV transfer data readiness

Select XLV as a research instrument because it ranked immediately after
XLF under the original non-performance liquidity screen. Use the same
first and last training, exploration and validation session dates as
the opening-structure experiment. Acquire a single raw SIP minute-bar
series from September 30, 2022 through May 29, 2026 and keep it in
quarantine. Compare observed regular minutes with the exchange calendar
separately for each window, with no interpolation. This step records data
readiness only. It excludes the original holdout and forward dates.

## Verified coverage

| Window | Sessions | Observed regular minutes | Expected | Missing |
|---|---:|---:|---:|---:|
| Training | 501 | 194,663 | 194,670 | 7 |
| Exploration | 334 | 129,360 | 129,360 | 0 |
| Validation | 83 | 32,370 | 32,370 | 0 |

The raw SIP snapshot verified, with unique timestamps and no extra
regular-session minutes. The seven training gaps span four session dates
and remain unfilled. The reservation records the date bounds and
snapshot checksum under
`data/quarantine/xlv-transfer-20220930-20260529/`.
