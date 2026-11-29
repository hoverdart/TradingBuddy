# Historical quote audit of the resting-entry proxy

Register before joining quotes. Use only archived SIP quote samples dated
in exploration. Select dates with corresponding XLF gap-down resting-entry
or small-gap control rows. Compare each original cap with valid displayed
asks of at least one share from 10:01 ET until 10:30 ET, end exclusive.
For bar fills, also record whether a qualifying ask appears before the
bar fill's publication time. Exclude crossed, invalid, or undersized
quotes. Preserve unavailable quote sample dates as unobserved.

An ask at or below cap corroborates a displayed price. Exchange event
timestamps cannot establish contemporaneous receipt, venue access, order
arrival, or queue priority. The audit does not change strategy outcomes,
substitute fills, or access either reserved window.

## Results

| Cohort | Sampled / eligible dates | Bar fills on sampled dates | Displayed ask at cap before bar fill |
|---|---:|---:|---:|
| Gap down | 7 / 39 | 6 | 6 |
| Small-gap control | 50 / 249 | 50 | 50 |

Every sampled bar fill had a valid displayed ask at or below cap before
the bar fill timestamp. The sampled gap-down no-fill also had no qualifying
ask during the window. The result corroborates the price proxy on these
dates. Only seven gap-down dates were sampled, and historical quote arrival
and fill probability remain unresolved. The strategy gate is unchanged.
The runnable audit and per-date evidence are in
`data/v1-resting-quote-audit/`.
