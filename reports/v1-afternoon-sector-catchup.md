# XLF afternoon catch-up with sector breadth

At 14:00 ET, when XLF fell over the preceding half hour, test buying
if at least two of the three other fixed eligibility ETFs (XLV,
XLK and XLE) rose over that same half hour. Use the close at each
endpoint. Require usable context bars and retain the same causal
XLF eligibility, one-share 14:02–14:30 resting order, 15:55 exit,
and costs as the afternoon signed-volume test. Compare with the
other eligible declining-XLF days. Impose no volume signal filter.

Require positive net, higher net per fill than the control, and no
unresolved candidate exit on both approved historical windows.

| Window | Signals | Fills | Net | Net per fill | Control net per fill |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 34 | 33 | −$4.11 | −$0.12465 | −$0.09572 |
| Validation | 13 | 12 | −$0.94 | −$0.07794 | −$0.06414 |

The candidate lost money and underperformed the comparison in both
windows. Neither cohort had an unresolved exit. The sector archives
were verified against their SIP reservations. Each XLF date and
simulated outcome matched the signed-volume screen before grouping.

Reproduce with `uv run python data/v1-afternoon-sector-catchup/screen.py`.
