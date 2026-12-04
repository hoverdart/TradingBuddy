# Can the eleven sector funds share one quote clock?

The first data pilot found a usable quote for each fund within five seconds
of the proposed opening mark. That check allowed each fund to succeed at a
different time. A portfolio would need a complete set that is visible and
valid when the same decision is made for the candidate and both controls.
[First sector data pilot](2026-12-03-sector-data-pilot.md)

## Evidence checks

- **January 2, 2019 SIP event-time audit.** At one, two, three, four and
  five seconds after 9:32 a.m. Eastern, use the most recent event for each
  fund within the original half-open window. At an equal timestamp require
  identical records. A crossed quote, zero depth or conflicting latest event
  blocks that name. A newer unusable quote supersedes an older usable one.
  An event can be up to two seconds old. This is the existing freshness
  rehearsal limit applied as a diagnostic. Original SIP receive times are
  unknown, so a complete vector is an upper bound on live availability.
- **December 4, 2026 IEX capture.** Use the first exchange session after this
  design was written. Request the eleven latest quotes in one IEX batch at
  9:32:01 a.m. Eastern or as soon after that as the scheduler allows.
  Require the entire response by 9:32:05 and all eleven
  observations to be valid and at most two seconds old at receipt. A missing
  fund blocks the joint snapshot. An event before the regular open, after
  local receipt or from another day also blocks that name. Record the local
  send and receipt times and retain the exact response. The trial uses one
  attempt. An out-of-session preflight tests transport and is evaluated
  separately. [Alpaca latest quotes](https://docs.alpaca.markets/us/reference/stocklatestquotes-1)

The SIP archive and IEX capture answer separate questions. Both are structural
data checks. A complete snapshot identifies displayed quotes at their observed
clock and leaves fills, cost, strategy parameters and economic effects open.

## Verified December 3

| Seconds after 9:32 a.m. Eastern | Funds with usable latest SIP event |
|---:|---:|
| 1 | 10/11 |
| 2 | 11/11 |
| 3 | 11/11 |
| 4 | 11/11 |
| 5 | 11/11 |

At one second, XLY had conflicting records at its latest timestamp. A
subsequent update cleared the conflict by the two-second cutoff. The other
cutoffs each use their own latest events. The audit verified the original
quote archive against the preceding pilot's coverage manifest.

Two after-hours IEX preflights returned HTTP 200 and accounted for all eleven
funds. The first classified seven observations as stale and four as unusable.
The second verified that the installed private deployment could make the
request. The December 4 launchd job is loaded for **6:31 a.m. Pacific** and
waits for the request window opening at **6:32:01 a.m.** The in-session result
is pending.

```sh
uv run --no-sync python scripts/probe_sector_quote_clock.py historical
uv run --no-sync python scripts/probe_sector_quote_clock.py verify --session 2026-12-04
```

The verifier rebuilds availability from the retained response and clock
metadata. Exit 0 is a qualified batch. Exit 3 is a published batch attempt
that missed a requirement. Missing or unverifiable evidence exits 2. The
separate preflight mode reports transport and quote shape. The raw captures
stay in the private quarantine archive.
