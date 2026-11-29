# Opening model with relative opening volume

Register before fitting. Add one input per instrument to the original
opening model. Use the log of first-30-minute volume divided by the
median first-30-minute volume of the preceding five exchange sessions.
Require all five preceding windows to be complete and available at the
same point in their sessions. Use no context across window boundaries
and leave gaps unfilled. Five sessions represent one trading week.

Fit the unchanged stop-aware ridge recipe on 2022–2024 and attempt on
positive scores. In both approved splits require positive one-share
net and higher net per scored date than always attempt before sizing
and replay. Exclude examined later, forward and holdout data.

The one-share screen passed (+$0.47 on eight exploration fills and
+$0.44 on one validation fill). The portfolio test uses the original
risk and settlement runner, independent $1,000 accounts and the
same costs. Require positive net, net per trade greater than always
attempt and no terminal halt in both splits.

## Portfolio results

The 486-row fit scored 324 exploration and 78 validation dates. With
portfolio sizing and risk rules, it lost $0.31 on eight exploration
trades and gained $1.82 on one validation trade. Both candidate
accounts finished without a halt. Always attempt lost $28.93 and
$27.03 before the respective drawdown halts. The challenger failed
the positive-net exploration requirement. Artifacts are under
`data/v1-opening-relative-volume-model/`.
