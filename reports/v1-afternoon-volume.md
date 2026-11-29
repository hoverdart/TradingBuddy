# XLF afternoon volume screen

Register two candidates before calculating outcomes. At 14:00 ET, compare
volume from 13:30 to 14:00 against 13:00 to 13:30. Require all 60 bars to
be on time and positive volume. Classify the latest window as elevated
when it has at least twice the preceding volume, a fixed round-number
definition. Test buying elevated-volume declines and elevated-volume
advances separately, using the direction of the latest half-hour close
change. For each rule, compare against below-threshold sessions with the
same direction. Flat changes and early closes are outside scope.

Buy on the bar ending 14:02 ET and sell on the bar ending 15:55, using
one share, the frozen cap, adverse OHLC bounds, spread, 5 bps slippage
per side, and sell fees. Require positive net and higher net per fill
than the control in both existing research splits. Report gross close
moves across eligible dates. This screen omits portfolio stops and
settlement. Reserved data are outside scope.

## Results

| Split | Signal direction | Filled / eligible | Net | Candidate / control net per fill |
|---|---|---:|---:|---:|
| Exploration | Advance | 9 / 10 | −$2.37 | −$0.2638 / −$0.1067 |
| Validation | Advance | 0 / 2 | $0.00 | unavailable / −$0.1415 |
| Exploration | Decline | 4 / 9 | −$0.17 | −$0.0428 / −$0.0787 |
| Validation | Decline | 2 / 2 | −$0.27 | −$0.1353 / −$0.1048 |

Neither rule passed. The fixed volume definition produced only four signal
dates in validation and two fills. Below-threshold controls were much more
common. The decline rule's lower loss per fill in exploration did not repeat
in validation. Runnable code and per-date results are in
`data/v1-afternoon-volume/`.
