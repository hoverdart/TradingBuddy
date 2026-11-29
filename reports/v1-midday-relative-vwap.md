# XLF relative VWAP at midday

Register before replay. Use the existing Phase 2 midday opportunity
set and fixed one-share XLF entry, exit and costs. At 13:00 ET,
retain sessions where SPY is at or below its own VWAP. Buy XLF
when it is strictly above its own VWAP, and compare against the
remaining eligible trades. Calculate both VWAPs from completed
regular-session minute typical prices weighted by volume. Require
positive net, higher net per fill than the comparison, and no
unresolved exits in both splits before portfolio replay.

| Split | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 33 | −$4.84 | −$0.147 | −$0.137 |
| Validation | 5 | −$0.71 | −$0.141 | −$0.089 |

The candidate lost money and underperformed per fill in both
splits. There were no unresolved exits. It stops at the screen.
Reproduce with
`uv run --no-sync python data/v1-midday-relative-vwap/screen.py`.
