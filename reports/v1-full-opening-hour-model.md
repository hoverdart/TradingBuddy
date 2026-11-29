# Full opening-hour XLF model

Register before fitting. Use the ten-feature earlier-only ridge recipe
at 10:30 ET rather than 10:00. Compute both symbols' gap, change since
open, range, VWAP distance and close location from the completed first
hour. Require on-time positive-volume inputs. This calendar-defined
decision allows one full hour of opening conditions to form.

Use the 10:30 close for the frozen cap, the preceding 30 minutes' low
as the stop, one-share resting execution in bars ending 10:32 through
11:00 and the original 15:55 flatten. Keep the stop trigger and delayed
adverse exit, costs, and completeness checks. Fit once on the earlier
2022–2024 window with the same penalty and positive-score rule. On both
examined research splits require positive net and more net per scored
date than always attempt before portfolio replay. Do not access the
later, prospective, or original holdout windows.

## Results

| Split | Scored | Model fills | Model net | Always-attempt net |
|---|---:|---:|---:|---:|
| Exploration | 328 | 7 | −$1.10 | −$35.84 |
| Validation | 82 | 4 | +$0.64 | −$8.39 |

The fit used 495 earlier sessions. The candidate failed the positive-net
gate in exploration. The sparse validation result does not warrant
portfolio replay. Frozen coefficients and date-level results are under
`data/v1-full-opening-hour-model/`.
