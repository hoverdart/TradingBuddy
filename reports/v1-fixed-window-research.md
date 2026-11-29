# XLF fixed-window research screen

Registered November 28, 2026 before reading the outcomes of these rules.
Use only checksum-bound XLF exploration and validation data. These splits
have already been examined. They are research evidence for this screen.

- **Late momentum.** If the 10:00 ET close exceeds the previous regular
  session close, enter at the 15:32–15:33 bar and exit at 15:54–15:55.
  Decisions occur at 15:31 and 15:53.
- **Midday reversal.** If the 12:00 ET close is below the 11:00 close,
  enter at the 12:01–12:02 bar and exit at 13:01–13:02. Decisions occur
  at 12:00 and 13:00.

Skip early closes, reject unusable execution bars, and apply frozen adverse
OHLC pricing, research spread, 5 bps per side, and regulatory fees. Use one
share and the 10 bps entry cap. Record every eligible date with zero for
cash and rejected buys. The control attempts the same trade on the negative
signal dates. Report a separate pre-cost close-to-close comparison for signal
and control dates. Requiring both splits to show positive net result and
higher net per filled trade than the control is the screen gate. A pass
would warrant the full portfolio replay and fresh confirmation. This screen
does not calculate portfolio drawdown, stops, or settlement.

The momentum window is inspired by a study of broad-market ETF returns.
The reversal rule is a separate hypothesis motivated by evidence of short
horizon liquidity-driven reversal. The XLF rules and execution model differ
from the published studies.
[Market intraday momentum](https://www.sciencedirect.com/science/article/pii/S0304405X18301351)
[Intraday patterns in the cross-section of stock returns](https://onlinelibrary.wiley.com/doi/full/10.1111/j.1540-6261.2010.01573.x)

## Results

| Rule | Split | Signal fills | Signal total | Control fills | Control total | Signal / control net per fill |
|---|---|---:|---:|---:|---:|---:|
| Late momentum | Exploration | 120 | −$12.87 | 82 | −$9.32 | −$0.107 / −$0.114 |
| Late momentum | Validation | 29 | −$3.54 | 18 | −$2.60 | −$0.122 / −$0.145 |
| Midday reversal | Exploration | 84 | −$8.87 | 97 | −$11.05 | −$0.106 / −$0.114 |
| Midday reversal | Validation | 23 | −$2.81 | 20 | −$2.02 | −$0.122 / −$0.101 |

Both rules failed the screen. Late momentum lost before costs on signal
dates on both splits, with mean execution-window close moves of −0.21 and
−2.74 bps. Midday reversal averaged +1.48 bps before costs in exploration
and −4.76 bps in validation. This divergence weakens the case for replaying
the rule as a portfolio. All fills, rejects, and price observations are in
`data/v1-fixed-window-research/screen.json`. The current holdout was untouched.
