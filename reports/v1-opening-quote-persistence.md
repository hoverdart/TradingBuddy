# Opening-entry quote persistence

Register before computing. Reuse all unique archived entry quote
windows from the primary and signed-volume audits. Measure the union
of displayed periods when a valid ask at or below the cap showed
enough size. Count time from each eligible quote to the next update,
capped by the minute end, and do not backfill before the first quote.
If updates share a timestamp, require all tied updates to qualify.
Also measure the longest uninterrupted eligible period. This checks
display duration and provides no routing or queue-priority evidence.
No new, forward or holdout data are used.

## Results

Across 17 entry minutes, the median total eligible display time was
59.53 seconds and the minimum was 17.48 seconds. The median longest
unbroken period was 37.36 seconds. Every minute contained an unbroken
eligible period of at least 5.64 seconds.

The two trades unique to signed volume had 21.50 and 26.31 seconds
of total eligible display, including uninterrupted periods of
10.67 and 23.96 seconds. The reconstructed quotes support more than
fleeting display at the tested caps. This is historical top-of-book
data and supplies no actual execution evidence. Reproduce with
`uv run --no-sync python data/v1-opening-quote-persistence/audit.py`.
