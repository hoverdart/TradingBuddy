# XLF afternoon VWAP research screen

Register two long-only rules at 14:00 ET on full sessions. Require all 270
completed session minutes to be visible with positive volume. Calculate
session VWAP using completed minute typical price (high, low, close mean)
weighted by volume.

- **Pullback above VWAP:** 14:00 close is above VWAP but below the 13:30 close.
  Control: other above-VWAP sessions.
- **Recovery below VWAP:** 14:00 close is below VWAP but above the 13:30 close.
  Control: other below-VWAP sessions.

Execute on bars ending 14:02 and 15:55 under the frozen one-share adverse
high/low fill model, with the original 10 bps entry cap, sampled spread,
5 bps per-side slippage, and sell fees. Count all opportunities and report
gross execution-window close movement, fills, and net. Require positive
net and higher net per fill than the control in both research splits.
This exploratory screen omits settlement and portfolio stops. No holdout
data is in scope.

## Results

| Rule | Split | Filled / eligible | Total net | Candidate / control net per fill | Mean pre-cost move |
|---|---|---:|---:|---:|---:|
| Pullback above VWAP | Exploration | 37 / 58 | −$3.06 | −$0.0827 / −$0.1067 | +2.15 bps |
| Pullback above VWAP | Validation | 7 / 13 | −$1.00 | −$0.1423 / −$0.1588 | +1.14 bps |
| Recovery below VWAP | Exploration | 28 / 55 | −$4.60 | −$0.1644 / −$0.0725 | −11.49 bps |
| Recovery below VWAP | Validation | 8 / 17 | −$1.21 | −$0.1506 / −$0.0851 | −7.51 bps |

Neither candidate passed. The above-VWAP pullback had positive gross movement
on both splits and smaller modeled loss per fill than its control. The gross
moves were small compared with the prescribed costs. The seven validation
fills leave substantial uncertainty. The below-VWAP recovery was negative
before costs and underperformed its control per fill on both splits.
The executable diagnostic and per-date results are under
`data/v1-afternoon-vwap/`. The reserved holdout was not accessed.
