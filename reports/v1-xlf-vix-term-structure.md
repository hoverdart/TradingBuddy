# XLF recovery after volatility curve inversion

Test whether stress concentrated in the next nine days identifies a
tradable opening recovery. Require the preceding exchange session's
VIX9D close strictly above its VIX close. At 10:00 ET require both
XLF and SPY above their respective opens. Compare the same opening
signal on dates without an inversion. Use the existing one-share
resting execution from the VIX direction test. Require positive net
and higher net per fill in exploration and validation. The daily
Cboe files are current historical vintages and the earlier window is
descriptive.

| Window | Inverted fills | Inverted net | Net per inverted fill | Comparison net per fill |
| --- | ---: | ---: | ---: | ---: |
| Earlier | 50 | −$2.88 | −$0.0577 | −$0.0553 |
| Exploration | 20 | +$2.26 | +$0.1131 | −$0.1346 |
| Validation | 7 | −$1.36 | −$0.1938 | −$0.1495 |

The exploration lead reversed in validation. The rule failed both
validation criteria. Each window skips its first session because
only prior observations within that window are used.

Reproduce with `uv run python data/v1-xlf-vix-term-structure/screen.py`.
[Cboe volatility index history](https://www.cboe.com/tradable_products/vix/vix_historical_data/)

## Leave-one-week-out check

Keep the original inverted-curve fills and omit each represented
ISO week in turn. Summarize the range of remaining net and how often
it remains positive. Group by week so nearby fills leave together.

| Window | Weeks with fills | Remaining net range | Positive omissions |
| --- | ---: | ---: | ---: |
| Earlier | 33 | −$4.1804 to −$2.0378 | 0/33 |
| Exploration | 12 | +$0.0262 to +$3.1266 | 12/12 |
| Validation | 5 | −$1.6273 to −$0.2633 | 0/5 |

No single omitted week changed the sign in either required window,
although the least favorable exploration omission left only three
cents. Validation remains a five-week sample.

Reproduce with `uv run python data/v1-xlf-vix-term-structure/weekly_sensitivity.py`.

## Price attribution

On the same modeled fills, compare each decision close with the
15:55 close and reconcile the price move to net. Keep the original
signals, fill model, and comparison. Use dollars per filled share.

| Window | Volatility curve | Gross per fill | Execution adjustment per fill | Net per fill |
| --- | --- | ---: | ---: | ---: |
| Earlier | Inverted | +$0.02953 | −$0.08719 | −$0.05765 |
| Earlier | Other | +$0.02992 | −$0.08526 | −$0.05535 |
| Exploration | Inverted | +$0.22748 | −$0.11436 | +$0.11313 |
| Exploration | Other | −$0.02189 | −$0.11270 | −$0.13459 |
| Validation | Inverted | −$0.08690 | −$0.10691 | −$0.19381 |
| Validation | Other | −$0.03850 | −$0.11098 | −$0.14948 |

The direction and control lead both reversed at the reference
prices, while modeled execution adjustments were similar in the
two cohorts. The breakdown reconciles every original screen row.

Reproduce with `uv run python data/v1-xlf-vix-term-structure/price_attribution.py`.

## Broad-market attribution

On the same fills, compare the XLF and SPY close-to-close moves
from 10:00 to 15:55 in basis points. Require a usable SPY exit
reference and report coverage. The simple XLF-minus-SPY
difference is descriptive and uses no hedge or SPY execution.

| Window | Curve | Paired fills | XLF mean (bps) | SPY mean (bps) | XLF less SPY (bps) |
| --- | --- | ---: | ---: | ---: | ---: |
| Earlier | Inverted | 50/50 | +10.31 | +20.50 | −10.19 |
| Earlier | Other | 122/122 | +7.70 | +2.30 | +5.40 |
| Exploration | Inverted | 20/20 | +51.05 | +49.88 | +1.17 |
| Exploration | Other | 87/87 | −3.95 | +0.57 | −4.52 |
| Validation | Inverted | 7/7 | −17.71 | −6.07 | −11.64 |
| Validation | Other | 30/30 | −6.78 | +6.15 | −12.93 |

Exploration gains largely coincided with positive SPY moves.
Both ETFs fell on inverted-curve validation fills, with XLF falling
further. Validation relative underperformance was comparable in the
other cohort. The script reconciles the original fill trace exactly.

Reproduce with `uv run python data/v1-xlf-vix-term-structure/market_attribution.py`.
