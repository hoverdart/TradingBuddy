# Signed-volume exploration matched-frequency diagnostic

Register before computing. Within each ISO week of exploration, match
the signed-volume model's count of attempts and use the same scored
dates as the choice set. Enumerate up to 10,000 schedules exactly;
otherwise sample 1,000 uniformly with replacement using seed 20261128.
Use the registered portfolio runner, starting cash, and 5 bps costs.
Report the fraction matching or exceeding the candidate and the net
range. Retrospective weekly counts condition this diagnostic on
activity. Forward and holdout data are outside scope.

## Results

There were 781,250 possible schedules. All 1,000 sampled replays
resolved. The controls averaged nine closed trades, matching the
challenger's count. The median control finished at −$4.51, with a
central 95% range of −$12.24 to +$5.15. The challenger finished at
+$4.86. Thirty-two controls (3.2%) met or exceeded that net. This is
an exploration diagnostic using outcomes from model development, so
the comparison motivates fresh observation and does not establish a
repeatable advantage. Reproduce with
`uv run --no-sync python data/v1-opening-signed-volume-exploration-frequency/audit.py`.
