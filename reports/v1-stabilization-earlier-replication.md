# Earlier replication of stabilization with an opening-range stop

Register before accessing earlier OHLCV. Use all exchange sessions in
the collected 2022-09-30 through 2024-09-27 window. Bind the two raw SIP
snapshots to the reservation checksums. No refitting or changes to
signals, sizing, fees, stop, cap, entry timing or risk rules. This is
a backward-in-time replication on previously unexamined data.

Regenerate candidate and control dates from the earlier XLF overnight
gap and SPY open-to-10:00 stabilization. Require full sessions for
entry, a valid immediately prior XLF close, and complete on-time
opening half-hours. Keep gaps unfilled. Start an independent $1,000
cash account in each arm. A positive result and a per-trade advantage
with no terminal halt would add replication evidence. It cannot undo
the prior exploration failure or establish fresh forward confirmation.
Both reserved windows are outside scope.

## Results

| Arm | Eligible signals | Trades closed | Sessions processed | Net | Terminal halt |
|---|---:|---:|---:|---:|---|
| Stabilization | 36 | 34 | 501 | −$14.32 | None |
| Other gap-down days | 43 | 38 | 462 | −$30.06 | Drawdown |
| Cash | 0 | 0 | 501 | $0.00 | None |

The candidate lost $0.4211 per closed trade versus $0.7911 for the
control. The control halted earlier, so the full-arm comparison has
unequal exposure windows. Neither held an unresolved position. The
candidate again failed the positive-net requirement. The runnable
replication, cohort dates, and account trace are in
`data/v1-stabilization-earlier-replication/`.
