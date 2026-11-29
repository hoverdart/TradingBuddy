# XLF month-boundary research screen

Register before grouping trades. The candidate enters on the first or last
exchange session of each calendar month. The control enters on other dates.
Use the exchange calendar including the dates adjacent to the split so a
split boundary does not become a month boundary. Reuse the registered
one-share 10:00 resting-entry and 15:55 exit evidence for eligible dates.
The inherited evidence requires a valid previous close and SPY context;
the rule itself uses only the calendar. Keep all costs and execution
assumptions fixed. Require positive net both splits and better per-fill
net than the control. This is conditional research on examined dates.
Reserved windows are outside scope.

## Results

| Split | Boundary fills / eligible | Boundary net | Boundary / control net per fill |
|---|---:|---:|---:|
| Exploration | 25 / 29 | −$2.90 | −$0.1159 / −$0.1221 |
| Validation | 8 / 8 | +$0.27 | +$0.0343 / −$0.1615 |

The candidate's net was negative in exploration, so it failed the
registered gate. Validation's $0.27 profit came from eight fills.
The dates, flags, and reproduction script are under
`data/v1-month-boundary/`.
