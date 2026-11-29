# XLF failed breakdown into the final hour

Freeze the low of the 30 completed bars ending 14:31–15:00 ET.
From 15:01 through 15:15, wait for a completed close strictly below
the low, followed by a completed close strictly above it. The first
reclaim triggers a single long attempt. Keep the original final-hour
entry cap, two-minute latency, 15:30 entry cutoff, 15:55 exit and
one-share costs. Compare with the unconditional 15:00 attempt on
the same eligible dates, requiring contiguous usable bars through
the signal window for the paired comparison.

Require positive net, higher net per fill than the control, and zero
unresolved candidate exits in both previously examined windows.

| Window | Eligible sessions | Signals | Fills | Net after costs | Net per fill | Control net per fill |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exploration | 329 | 68 | 64 | −$7.70 | −$0.1204 | −$0.1224 |
| Validation | 83 | 7 | 7 | −$0.99 | −$0.1416 | −$0.1215 |

There were no unresolved exits. The rule lost money in both windows
and trailed the control per fill in validation. It failed the gate.

Reproduce with `uv run python data/v1-final-hour-failed-breakdown/screen.py`.

## Combined first-signal diagnostic

Replay the first of the two final-hour signals on each paired eligible
date, comparing the first upside breakout with the first failed
breakdown reclaim. Allow one intent per session. Abstain on a tie and
keep the selected attempt's result even if it never fills. Assess this
as a one-share screen using the same already examined windows.

| Window | Breakout-only fill dates | Reclaim-only fill dates | Shared fill dates | First-signal attempts | First-signal fills | First-signal net |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Exploration | 96 | 59 | 5 | 166 | 160 | −$17.85 |
| Validation | 28 | 7 | 0 | 35 | 35 | −$3.91 |

The distinct fill dates increased trade count, but the combined
first-signal rule lost money in both windows. No exit was unresolved.
The replay assumes the same complete 15:15 observation window as the
two parent screens.

## Decision-time availability check

Keep the range, triggers, order rules and costs fixed. Require the
30 range bars at 15:00, then inspect each subsequent bar in order.
Stop watching after the first missing or unavailable bar, and retain
any signal observed before it. The unconditional control requires only
the range bars at its decision. Compare with the retrospective screen.

The decision-time replays matched both original JSON traces byte for
byte, including eligible dates, decision offsets, fills, exits, and
net. The full-window requirement had no effect on these samples, and
the combined first-signal calculation also retains the same inputs.
Reproduce with `causal.py` in each parent screen's data directory.

## Decision-price cap sensitivity

Keep both causal signals and the existing exit and costs. Set the
buy limit to the completed decision close rounded down to cents.
Preserve latency and the requirement for an adverse trade-through.
Replay the 15:00 control with the same cap convention. This is a
historical execution sensitivity. Recompute fills under the new cap.

| Window | Candidate | Original fills | Decision-price fills | Decision-price net | Net per fill | Same-cap control net per fill |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | Breakout | 101 | 51 | −$4.79 | −$0.094 | −$0.124 |
| Validation | Breakout | 28 | 18 | −$1.43 | −$0.079 | −$0.115 |
| Exploration | Reclaim | 64 | 34 | −$3.45 | −$0.102 | −$0.124 |
| Validation | Reclaim | 7 | 3 | −$0.31 | −$0.104 | −$0.115 |

The signal dates and decision times were unchanged. Every fill at the
stricter cap was among the original fills. Both signals beat the
same-cap control per fill while retaining negative net. Neither
strategy passed the profitability gate. Reproduce with
`decision_price.py` in each parent screen directory.

## Attribution at the decision-price cap

Keep the stricter modeled fills fixed and compare the 15:55 close
with the actual decision close for each fill. Report the sum of
these gross moves and the difference between gross and net.

| Window | Candidate | Decision-to-exit gross | Net less gross | Net |
| --- | --- | ---: | ---: | ---: |
| Exploration | Breakout | −$1.6123 | −$3.1770 | −$4.7893 |
| Validation | Breakout | −$0.3400 | −$1.0896 | −$1.4296 |
| Exploration | Reclaim | −$1.1723 | −$2.2822 | −$3.4545 |
| Validation | Reclaim | −$0.1150 | −$0.1967 | −$0.3117 |

Both gross sums were negative in both windows. The diagnostic is
conditional on modeled fills and uses the decision close as its price
reference. The difference includes all modeled execution adjustments.
The scripts reconcile results to the stricter-cap replay, row for row.
Reproduce with `cap_attribution.py` in each parent screen directory.

## Filled and missed signal comparison

On every signal date with a usable 15:55 bar, measure the move from
the decision close to that bar's close. Compare the filled and missed
groups under the same decision-price limit. Price moves on missed
signals are descriptive and exclude execution.

| Window | Rule | Filled signals | Mean move when filled | Missed signals | Mean move when missed |
| --- | --- | ---: | ---: | ---: | ---: |
| Exploration | Breakout | 51 | −$0.03161 | 52 | +$0.04277 |
| Validation | Breakout | 18 | −$0.01889 | 10 | +$0.05000 |
| Exploration | Reclaim | 34 | −$0.03448 | 34 | +$0.03821 |
| Validation | Reclaim | 3 | −$0.03833 | 4 | −$0.02250 |

All signal dates had a usable exit reference. The model filled on the
group with the weaker mean move in all four comparisons. This pattern
is conditional on the price path and cannot establish what a different
order would have filled at. Reproduce with `fill_selection.py` in
each parent screen directory. Both scripts reconcile the original
strict-cap outcomes row for row.

## Immediate-execution sensitivity

Keep the causal signals and use the bar ending two minutes after the
decision. Model the buy at that bar's high plus the existing spread
and slippage adjustment, without a resting limit. Require a usable
entry bar. Keep the original 15:55 exit and sell fee. Run the same
execution for the unconditional control. This is a one-share research
sensitivity using bar prices. The frozen entry cap remains in force
for the registered strategy.

| Window | Signal | Fills | Net after costs | Net per fill | Immediate control net per fill |
| --- | --- | ---: | ---: | ---: | ---: |
| Exploration | Breakout | 103 | −$10.21 | −$0.0991 | −$0.1129 |
| Validation | Breakout | 28 | −$2.88 | −$0.1030 | −$0.1135 |
| Exploration | Reclaim | 68 | −$7.40 | −$0.1088 | −$0.1129 |
| Validation | Reclaim | 7 | −$0.94 | −$0.1346 | −$0.1135 |

Every signal received a simulated fill and no exit was unresolved.
Neither rule produced positive net. Reproduce with `immediate.py`
in each parent screen directory.

## Immediate-entry price attribution

On the same immediate fills, use the entry and exit bar closes as
reference prices. Separate the gross close-to-close move from the
combined high/low execution marks, spread, slippage, and fees.

| Rule | Window | Gross | Execution adjustment | Net |
| --- | --- | ---: | ---: | ---: |
| Breakout | Exploration | +$0.6094 | −$10.8165 | −$10.2071 |
| Breakout | Validation | +$0.0871 | −$2.9716 | −$2.8845 |
| Reclaim | Exploration | −$0.0494 | −$7.3522 | −$7.4016 |
| Reclaim | Validation | −$0.2050 | −$0.7369 | −$0.9419 |

The breakout gross averaged about $0.0059 and $0.0031 per share in
exploration and validation. Modeled execution averaged about $0.105
and $0.106 per share, respectively. The reclaim lost money at the
reference closes in both windows. Reproduce with
`immediate_attribution.py` in each parent screen directory. The
scripts reconcile every net outcome to the immediate-entry replay.
