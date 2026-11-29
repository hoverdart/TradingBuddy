# Reserved later historical data

Collected raw SIP minute bars for XLF and SPY from September 30 through
November 27, 2026. The window begins on the first session after the existing
holdout period ends and closes on the latest completed session as of
November 28. Dates use calendar availability only.

Both verified snapshots contain all 16,200 expected regular-session
minutes across 42 sessions, including the shortened November 27
session. The reservation manifest binds the source snapshots and records
daily coverage. It is under
`data/quarantine/confirmation-20260930-20261127/reservation.json`.

Collection stayed in quarantine. Only session coverage was measured.
There was no strategy evaluation or price-performance analysis on this
window. It is later historical data and is distinct from a forward
observation period beginning after a strategy is frozen.
