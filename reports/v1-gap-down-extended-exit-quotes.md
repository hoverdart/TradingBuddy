# Extended gap-down exit quote sensitivity

Register before retrieving new quote windows. From the existing v1
resting-limit screen, include every filled gap-down research date. Select
one filled small-gap control per candidate in the same split, without
replacement. Process candidates in date order and pick the nearest unused
control by absolute calendar days, with earlier dates winning ties.

Retrieve raw SIP XLF quotes from one second before 15:54 ET through 15:54 ET
on those dates. Keep only exchange events strictly before 15:54. Take the
latest valid uncrossed bid of at least one share. For equal timestamps use
the lower bid. Keep the original resting entry at the cap and compute a
separate exit sensitivity using the displayed bid less 5 bps additional
slippage and the same regulatory sell fee. The bid already includes spread.
Report modeled and quote-reference net on supported pairs. Preserve each
missing quote and unmatched pair. This is a conditional sensitivity using
historical exchange timestamps. It cannot establish when an order could
see or execute on the bid. The original gate and reserved windows are
unchanged. No strategy execution is enabled by these quotes.

## Results

| Split | Supported / selected pairs | Candidate original | Candidate quote reference | Control original | Control quote reference |
|---|---:|---:|---:|---:|---:|
| Exploration | 36 / 37 | −$1.19 | −$0.38 | −$5.43 | −$4.83 |
| Validation | 13 / 15 | +$2.11 | +$2.26 | −$2.19 | −$2.00 |

The quote reference improved candidate results in both splits, while the
same supported exploration trades still had negative net. Missing quote
observations excluded three pairs. The wider audit did not clear the
gate or establish realizable fills. Raw quote snapshots, checksums, the
reproduction script and the pair-level audit are in
`data/quarantine/gap-down-extended-exit-quotes/`.
