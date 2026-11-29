# Relative strength across the eligible sectors

Register before replay. Use the entire pre-existing liquidity-screen
eligible group of XLF, XLV, XLK and XLE. At 10:00 compare each
instrument's open-to-decision change. Attempt one share in the
leader, breaking ties in the registered liquidity order. Compare
against the equal-weight expected outcome of choosing one member
uniformly on the same date. Keep the existing sector-specific spread,
5 bps slippage, cap and stop-aware exit labels. Keep no fills at zero.

For the paired historical screen, require all members to have the
same date's comparable label. Report results separately in the
earlier training archive, exploration, and validation. This rule
has no fitted coefficients. Require positive net and better
per-date net than the uniform control in both approved splits
before any portfolio replay. No original holdout or forward data.

| Window | Common dates | Leader fills | Leader net | Uniform expected net |
|---|---:|---:|---:|---:|
| Earlier | 491 | 466 | −$122.71 | −$110.71 |
| Exploration | 316 | 301 | −$91.93 | −$76.17 |
| Validation | 82 | 81 | −$14.36 | −$17.00 |

The leader lost money in all windows. It lagged the uniform
comparison in the earlier and exploration windows, including
when net was expressed relative to each instrument's entry cap.
It failed the gate for portfolio replay. Reproduce with
`uv run --no-sync python data/v1-sector-opening-relative-strength/screen.py`.

## Rank-by-rank diagnostic

Register before computing. Keep the same dates, sector inputs and
execution outcomes, and report results at all four opening ranks.
Report net per candidate day both in dollars and in basis points
of the respective entry cap. Use fixed liquidity priority for
ties at every rank. This comparison is descriptive across the
same examined dates.

| Window | Rank 1 | Rank 2 | Rank 3 | Rank 4 |
|---|---:|---:|---:|---:|
| Earlier | −24.14 bps | −19.35 bps | −21.72 bps | −23.07 bps |
| Exploration | −22.57 bps | −17.60 bps | −18.87 bps | −19.83 bps |
| Validation | −21.03 bps | −17.85 bps | −27.59 bps | −20.46 bps |

All ranks lost money. The second rank had the smallest normalized
loss across the examined windows. The strongest and weakest ranks
did not show a consistent ordering. The leader result reproduced
exactly, and the average of rank totals reconciled with the uniform
comparison in each split.

Reproduce with
`uv run --no-sync python data/v1-sector-opening-relative-strength/ranks.py`.

## Carrying forward the previous opening leader

Register before computing. On each common eligible date, attempt
the ETF that led the previous exchange session's 10:00 ranking.
Use the saved ranks only when the prior session is adjacent and
also has a complete record. Compare with the uniform control over
the same four members on the scored date. Keep all costs and
execution outcomes fixed. Require positive net and a per-date
advantage in both approved splits before portfolio replay.

| Window | Prior-leader fills | Prior-leader net | Uniform expected net | Opening leaders that repeated |
|---|---:|---:|---:|---:|
| Earlier | 457 | −$108.44 | −$107.12 | 117 / 481 |
| Exploration | 290 | −$52.01 | −$73.15 | 79 / 300 |
| Validation | 79 | −$19.96 | −$16.99 | 23 / 81 |

The candidate lost money in all three windows. Its relative
advantage in exploration did not carry to validation or the
earlier window. The rule failed the portfolio-replay gate.

Reproduce with
`uv run --no-sync python data/v1-sector-opening-relative-strength/prior_leader.py`.

## Broad-market confirmation

Register before computing. On the same eligible dates, attempt
the same-day sector leader only when SPY's 10:00 close is above
its regular open. Compare the SPY-confirmed leader with both
the uniform sector outcome on those dates and the leader on
other eligible dates. Keep the underlying execution records
unchanged. Require positive net and an advantage over the
matched uniform control in both approved splits.

| Split | Confirmed fills | Confirmed net | Uniform net on the same dates |
|---|---:|---:|---:|
| Exploration | 163 | −$40.44 | −$29.31 |
| Validation | 47 | −$6.82 | −$11.63 |

Every original date had the required SPY marks. The SPY-confirmed
leader lost less per date than on nonconfirmed days in both splits,
but lost money in both and lagged the matched uniform comparison
in exploration. It did not advance.

Reproduce with
`uv run --no-sync python data/v1-sector-opening-relative-strength/market_confirmation.py`.

## Repeated leadership

Register before computing. On the prior-leader screen's adjacent
dates, trade only when the same ETF leads at 10:00 on both sessions.
Use the current date's existing stop-aware label and compare with
a uniform sector choice on those same dates. Use the other
prior-leader dates as an activity comparison. Require positive net
and an advantage over the matched uniform control in both approved
splits. No indicators or execution settings are refitted.

| Window | Repeat fills | Repeat net | Uniform net on the same dates |
|---|---:|---:|---:|
| Earlier | 113 | −$37.82 | −$30.65 |
| Exploration | 74 | −$19.84 | −$19.65 |
| Validation | 22 | −$4.74 | −$3.60 |

Repeating leaders lost money and trailed the uniform comparison
in all windows. The subset and its complement reconciled to the
original prior-leader screen. The candidate failed the gate.
Reproduce with
`uv run --no-sync python data/v1-sector-opening-relative-strength/repeat.py`.
