# XLF before scheduled Fed announcements

Register before computing. Test a long XLF after 10:00 and out by
13:55 ET on the second day of a regularly scheduled FOMC meeting.
Use the official meeting calendar and exclude unscheduled votes,
minutes releases, and sessions outside the three examined archives.
The exit is before the scheduled statement. This is an intraday
adaptation of the pre-announcement drift hypothesis.

Use the existing one-share, 10:02–10:30 resting-entry convention,
trade-through rule, 10 bps cap, spread, 5 bps additional slippage,
fees and adverse 13:55 exit. Match each eligible meeting date with
other eligible days of the same weekday and calendar month in its
split. Compare net across the same number of attempts. Register
positive net and a lead over the matched expectation in both
approved splits before advancing. Report sparse samples explicitly.

- [Federal Reserve meeting calendars](https://www.federalreserve.gov/monetarypolicy/fomccalendars.htm)
- [Federal Reserve announcement timing](https://www.federalreserve.gov/newsevents/pressreleases/monetary20240809a.htm)
- [Lucca and Moench, The Pre-FOMC Announcement Drift](https://www.newyorkfed.org/research/staff_reports/sr512.html)

| Window | Matched decision dates / fills | Pre-announcement net | Matched expected net |
|---|---:|---:|---:|
| Earlier | 16 / 16 | −$1.55 | −$1.35 |
| Exploration | 11 / 11 | −$1.54 | −$1.77 |
| Validation | 2 / 2 | −$0.68 | −$0.35 |

All calendar-selected events had matched controls and filled
under the modeled rule. Net was negative in every window.
Validation included only two events. This XLF implementation
failed the gate for portfolio replay.

Reproduce with
`uv run --no-sync python data/v1-xlf-pre-fed-announcement/screen.py`.

## Post-announcement aligned reaction

Register before computing. On the same meeting calendar,
consider dates when XLF and SPY are both above their 14:00
closes at 14:30 ET. Enter XLF using the existing one-share
resting convention over 14:32–15:00 and scheduled 15:55 exit.
Use the same costs and cap. Compare against the same aligned
reaction on nonmeeting dates of the same month and weekday.
Require positive net and a lead over the matched expectation
in both approved splits, and report counts when controls are
unavailable. The dates use the official source above.

| Window | Aligned meetings | Matched fills | Candidate net | Matched expected net |
|---|---:|---:|---:|---:|
| Earlier | 9 | 8 | −$2.20 | −$0.37 |
| Exploration | 4 | 3 | −$0.66 | −$0.13 |
| Validation | 0 | 0 | $0.00 | Unavailable |

One earlier aligned meeting had no eligible weekday/month
control. The rule lost money in both windows where it traded and
produced no signal in validation. It did not advance.
Reproduce with
`uv run --no-sync python data/v1-xlf-pre-fed-announcement/post.py`.

## Before-cost directional comparison

Register before computing. On the same meeting calendar, compare
XLF and SPY price movement from the regular open and from 10:02
through 13:55. Require common available marks across both ETFs
and use the same weekday/month meeting controls. Report the
matched directional spread in basis points. This tests price
movement before fill assumptions or costs.

The table reports meeting-day mean minus matched nonmeeting mean.

| Window | SPY open to 13:55 | SPY 10:02 to 13:55 | XLF open to 13:55 | XLF 10:02 to 13:55 |
|---|---:|---:|---:|---:|
| Earlier | +9.09 bps | +0.47 bps | +12.79 bps | −6.98 bps |
| Exploration | +11.99 bps | −1.47 bps | +38.21 bps | +0.84 bps |
| Validation | −32.83 bps | −31.52 bps | −14.23 bps | −19.49 bps |

The positive opening-to-13:55 difference in the two larger
windows largely disappeared or flipped by the 10:02 entry mark.
XLF's absolute 10:02-to-13:55 mean was negative in all windows.
The validation estimate still rests on two events.

Reproduce with
`uv run --no-sync python data/v1-xlf-pre-fed-announcement/direction.py`.
