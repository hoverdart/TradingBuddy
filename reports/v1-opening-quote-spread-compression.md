# XLF opening spread compression

On the existing strict ten-quote decision samples at the primary
250 ms feature delay, compare the mean displayed spread in the last
five observations with the first five. A strict contraction is the
candidate. Other usable dates form the comparison. Evaluate the
fixed-clock displayed quote benchmark at the existing 0, 2 and
5 bps additional slippage scenarios. Require positive net and higher
net per date than the control in both original windows at 2 bps.
Report the later archive separately. This tests a price-spread feature
with the original event-time availability assumptions.

| Window | Compression / eligible dates | Displayed net | Net +2 bps | Net +5 bps |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 4/168 | +$0.03 | −$0.05 | −$0.17 |
| Validation | 0/38 | — | — | — |
| Later | 0/34 | — | — | — |

The spread rarely narrowed across these samples. The four exploration
signals lost money at the registered stress, and there was no
validation or later comparison for the candidate.

Reproduce with
`uv run python data/quarantine/opening-imbalance-change-later/spread_compression.py`.
