# At-mark entry trade attribution

Compare the saved original and at-mark portfolio traces by date.
Separate changes on shared closes from orders that newly filled
or stopped filling. Keep the independent runs' actual share counts.

| Window | Model | Change on shared closes | Effect of dropped closes | Total improvement |
|---|---|---:|---:|---:|
| Exploration | Combined | +$2.74 | −$1.88 | +$0.86 |
| Exploration | Signed volume | +$2.20 | −$1.88 | +$0.32 |
| Validation | Both | +$0.20 | $0.00 | +$0.20 each |
| 2018–2020 | Combined | +$2.82 | $0.00 | +$2.82 |
| 2018–2020 | Signed volume | +$2.37 | $0.00 | +$2.37 |
| September–November 2026 | Both | +$1.17 | +$0.42 | +$1.59 each |

No comparison added a closed trade. Shared exit timestamps did not
change. Share counts changed on several exploration and older
closes, so these differences combine entry price effects and sizing.
The lower cap improved shared-trade net in every comparison.
It also missed a winner in exploration and avoided a loss in the
recent replay. The forward entry rule remains fixed. Reproduce from
the saved traces with
`python3 data/v1-opening-at-mark-entry/attribution.py`.
