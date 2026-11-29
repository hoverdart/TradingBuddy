# SIP quote audit of signed-volume additions

Register before quote collection. Compare the exploration traces and
audit all closed trades added by signed volume. Use the original
XLF SIP quote audit: any uncrossed, positive, sufficiently sized ask
at or below the cap during the simulated entry minute, and the latest
sufficiently sized bid in the second before the exit execution minute,
using the lower bid on a timestamp tie and 5 bps exit slippage.
Report support and the quote-reference net alongside simulated net.
Displayed quotes do not establish queue priority or fills. Use no
forward or holdout data.

## Results

| Trade date | Eligible ask updates | Cap | Exit bid | Quote-reference net | Simulated net |
|---|---:|---:|---:|---:|---:|
| December 20, 2024 | 1,142 | $47.94 | $48.49 | +$2.61 | +$2.56 |
| April 24, 2025 | 1,132 | $47.66 | $48.29 | +$3.62 | +$3.59 |

Both entries and exits had displayed-price and size support. Recorded
quote updates can repeat a displayed price. Quote-reference net is
calculated at the cap and the displayed exit bid less slippage. The
reference exceeded the simulated trade by $0.05 and $0.03 respectively.
This strengthens the price plausibility of the two historical trades.
The quote snapshots, verified checksums, and script are under
`data/quarantine/opening-signed-volume-quote-audit/`.
