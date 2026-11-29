# XLF after a steepening Treasury yield curve

Test whether a steepening Treasury curve supports intraday XLF longs.
At 10:00 ET use the 10-year minus 2-year H.15 yield spread on the
third and fourth preceding exchange sessions. Require both series
on both exact dates, and enter only if the spread increased. The lag
allows for ordinary publication delays without filling gaps. The
archived FRED download is a current vintage, so this is a descriptive
screen and cannot verify historical publication or correction timing.

Compare against the same entry on eligible flat or flattening days.
Preserve the frozen XLF one-share resting cap, 10:02–10:30 entry
window, 15:55 exit, 5 bps per side, modeled spread, and fees. Require
positive net and higher net per fill than the control in both examined
windows for further consideration. The earlier window is descriptive.

| Window | Steepening fills | Steepening net | Steepening net per fill | Control net per fill |
| --- | ---: | ---: | ---: | ---: |
| Earlier | 199 | −$14.16 | −$0.0712 | −$0.1021 |
| Exploration | 129 | −$18.40 | −$0.1426 | −$0.0981 |
| Validation | 25 | −$5.83 | −$0.2333 | −$0.1071 |

The steepening cohort lost money in every window and lagged its
comparison in both required windows. Each split skips its first four
sessions because the calculation uses only dates within that split.
Usable decision and exit bars are required in both cohorts.

Reproduce with `uv run python data/v1-xlf-yield-curve/screen.py`.
[FRED H.15 Treasury series](https://fred.stlouisfed.org/graph/?id=DGS2%2CDGS5%2CDGS10)

## Yield-move attribution

On the existing opportunities, group steepening by whether the
10-year yield rose and whether the 2-year yield fell. Keep the
original fill and net calculations. Report every observed group.
This is a descriptive breakdown of a failed screen.

| Window | 10-year rose | 2-year fell | Fills | Net | Net per fill |
| --- | --- | --- | ---: | ---: | ---: |
| Earlier | No | Yes | 90 | −$3.79 | −$0.0421 |
| Earlier | Yes | No | 83 | −$7.20 | −$0.0867 |
| Earlier | Yes | Yes | 26 | −$3.18 | −$0.1222 |
| Exploration | No | Yes | 46 | −$6.61 | −$0.1437 |
| Exploration | Yes | No | 67 | −$10.70 | −$0.1596 |
| Exploration | Yes | Yes | 16 | −$1.10 | −$0.0684 |
| Validation | No | Yes | 11 | −$3.36 | −$0.3051 |
| Validation | Yes | No | 10 | −$1.24 | −$0.1242 |
| Validation | Yes | Yes | 4 | −$1.23 | −$0.3086 |

Every group lost money in each window. The group where both yields
contributed had the smallest loss per fill in exploration and the
largest in validation. This breakdown reconciles each original row
and uses the same current-vintage source.

Reproduce with `uv run python data/v1-xlf-yield-curve/yield_move_attribution.py`.

## Price and execution attribution

On existing modeled fills, measure the 10:00-to-15:55 close move
and reconcile it to net after the entry cap, adverse exit mark,
spread, slippage, and fees. Keep all original signals and fills.
Report mean dollars per share in each cohort.

| Window | Curve | Gross per fill | Execution adjustment per fill | Net per fill |
| --- | --- | ---: | ---: | ---: |
| Earlier | Steepened | +$0.01463 | −$0.08578 | −$0.07116 |
| Earlier | Flat or flattened | −$0.01329 | −$0.08881 | −$0.10210 |
| Exploration | Steepened | −$0.02740 | −$0.11524 | −$0.14264 |
| Exploration | Flat or flattened | +$0.01306 | −$0.11118 | −$0.09812 |
| Validation | Steepened | −$0.12398 | −$0.10931 | −$0.23329 |
| Validation | Flat or flattened | +$0.00755 | −$0.11463 | −$0.10708 |

The steepening cohort lagged at the close reference prices in both
examined windows. The earlier window differed. The comparison is
conditional on modeled fills and reproduces the original trace.

Reproduce with `uv run python data/v1-xlf-yield-curve/price_attribution.py`.
