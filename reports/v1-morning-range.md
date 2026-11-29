# XLF morning range screen

Register two long-only candidates before computing outcomes. At 11:00 ET,
require 90 complete and positive-volume XLF minutes since the full-session
open. Define a wide morning as a high-to-low range of at least 0.50% of the
open. Use a half-percentage-point threshold as a round research assumption,
independent of observed strategy results.

- **Wide up morning:** close above the opening price.
- **Wide down morning:** close below the opening price.

Compare each candidate to same-direction mornings below the range threshold.
Enter at the bar ending 11:02 and exit at the bar ending 12:32, using the
frozen adverse bounds, 5 bps slippage per side, sampled spread, sell fees, and
entry cap. One share per eligible date. Report pre-cost execution-window close
movement across opportunities and net per filled trade. Require positive
aggregate net and higher net per fill than the directional control on both
research splits before considering full portfolio replay.

This is a one-share diagnostic on previously examined data. It omits cash
settlement and portfolio stops. Holdout is outside the experiment.

## Results

| Split | Wide-morning candidate | Filled / eligible | Net | Average pre-cost move |
|---|---|---:|---:|---:|
| Exploration | Up | 73 / 157 | −$8.70 | −2.27 bps |
| Exploration | Down | 76 / 131 | −$5.04 | +2.93 bps |
| Validation | Up | 26 / 46 | −$4.41 | −8.41 bps |
| Validation | Down | 19 / 35 | −$3.38 | −8.66 bps |

Neither rule met the positive-net requirement. Validation offered no quiet
up mornings and one quiet down morning, so its directional controls cannot
support a useful estimate of range effects. The wide-down signal's modest
pre-cost exploration move changed sign in validation. The per-date file is
`data/v1-morning-range/screen.json`. No holdout data was read.
