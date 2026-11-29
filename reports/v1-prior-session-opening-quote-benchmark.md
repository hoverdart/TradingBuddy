# Prior-session conditions at displayed opening prices

Use the frozen prior closing divergence and prior-session volume
confirmation signals. Join their original eligible dates, including
missed resting orders, to the existing fixed-clock SIP quote
benchmark. Compare each signal with its original control on usable
quote dates. Use the 10:02 ask and 15:55 bid with the existing fee
and 0, 2, and 5 bps of added slippage per side. Require positive
net and a higher net per date at 2 bps in both prior research
windows before considering prospective evaluation. The quote
benchmark supplies displayed prices without any fill guarantee.

Both signals met the 2 bps gate in the two original windows.
Before promotion, apply the unchanged rules and quote benchmark
to the existing September–November archive as a replication check.
Use only exact prior sessions within that archive.

| Rule | Window | Signal quote dates | Displayed net | Net +2 bps | Net +5 bps | Net per date at +2 bps, signal / control |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Closing divergence | Exploration | 33 | +$2.29 | +$1.62 | +$0.60 | +$0.0490 / −$0.0487 |
| Closing divergence | Validation | 17 | +$1.38 | +$1.03 | +$0.51 | +$0.0606 / −$0.0942 |
| Closing divergence | Later | 5 | +$0.05 | −$0.06 | −$0.22 | −$0.0120 / −$0.0762 |
| Volume confirmation | Exploration | 82 | +$3.25 | +$1.57 | −$0.96 | +$0.0191 / −$0.0941 |
| Volume confirmation | Validation | 16 | +$1.83 | +$1.51 | +$1.02 | +$0.0941 / −$0.1958 |
| Volume confirmation | Later | 9 | −$1.34 | −$1.54 | −$1.85 | −$0.1713 / +$0.0694 |

The closing-divergence rule kept a relative advantage in the later
archive but lost money at 2 bps. The volume rule lost money and
trailed its later comparison even at the displayed marks. This
replication does not support promoting either rule.

Reproduce with `check.py` and `later.py` under
`data/v1-prior-session-opening-quote-benchmark/`.

## Week concentration at two basis points

Keep each rule's original quote-covered signal dates and remove
one ISO week at a time from the 2 bps net. Report the count of
positive outcomes and the remaining net range. This measures
concentration in the two original windows.

| Rule | Window | Weeks with signals | Positive omissions | Remaining net range |
| --- | --- | ---: | ---: | ---: |
| Closing divergence | Exploration | 28 | 28/28 | +$0.84 to +$2.57 |
| Closing divergence | Validation | 10 | 10/10 | +$0.13 to +$1.48 |
| Volume confirmation | Exploration | 49 | 48/49 | −$0.15 to +$2.42 |
| Volume confirmation | Validation | 11 | 11/11 | +$0.44 to +$2.13 |

The closing-divergence gains survived every single-week omission
in the two original windows. That finding does not resolve the
negative September–November result or the earlier bar-replay
failure. The exploration volume result was sensitive to one week.

Reproduce with
`uv run python data/v1-prior-session-opening-quote-benchmark/weekly.py`.

## Earlier closing-divergence quote protocol

Use every closing-divergence signal from the existing 2022–2024
replay. For each, select the first eligible non-signal session in
the same ISO week by exchange date. Reuse that control for other
signals in the same week. Freeze the pairs before collecting quotes.
Include a matched pair only if both dates have qualifying 250 ms
quotes. Collect the same five-second windows and report 0, 2 and
5 bps of added slippage per side. This retrospective archive was
previously used for a bar replay.

The collector verified 140 quote snapshots for 70 unique dates.
Of the 38 frozen signal-control pairs, 36 had both qualifying
quotes, representing 31 distinct control dates.

| Added slippage per side | Signal net | Matched control net | Signal less control |
| --- | ---: | ---: | ---: |
| 0 bps | −$2.54 | −$0.58 | −$1.96 |
| 2 bps | −$3.07 | −$1.11 | −$1.96 |
| 5 bps | −$3.87 | −$1.91 | −$1.96 |

The earlier quote benchmark agrees with the earlier bar replay:
the rule lost money and trailed its control. Controls share a
week but may fall on a different weekday, and reused controls
are counted once per matched pair.

Reproduce with `evaluate.py` under
`data/quarantine/prior-closing-divergence-earlier-quotes/`.

## Consistent same-week divergence controls

Apply the older archive's matching rule to exploration, validation,
and September–November. Select the first eligible non-signal date
in each signal's ISO week before checking quote availability.
Keep the 250 ms quote mark and 2 bps stress. Drop pairs with a
missing mark. This makes the four period comparisons consistent.

| Window | Matched / planned | Signal net | Matched control net | Difference |
| --- | ---: | ---: | ---: | ---: |
| Earlier 2022–2024 | 36/38 | −$3.07 | −$1.11 | −$1.96 |
| Exploration | 33/35 | +$1.62 | −$0.74 | +$2.36 |
| Validation | 17/18 | +$1.03 | −$1.62 | +$2.65 |
| September–November | 5/5 | −$0.06 | −$1.57 | +$1.51 |

The later relative advantage remained when matched by week, but
the later absolute result stayed negative. The earlier window
remained negative on both measures. The comparison does not
balance weekday or count reused controls as independent evidence.

Reproduce with `same_week.py` and `later_matched.py` under
`data/v1-prior-session-opening-quote-benchmark/`.

## Earlier and later week sensitivity

Use the existing matched quote pairs at 2 bps. Remove all pairs
from one signal week at a time, including the control contribution
for each pair. Report the remaining candidate net and its lead
over the controls. Keep the original pairs fixed.

| Window | Signal weeks | Remaining net range | Remaining lead range | Omissions with positive net and lead |
| --- | ---: | ---: | ---: | ---: |
| Earlier 2022–2024 | 31 | −$3.32 to −$2.18 | −$2.33 to −$1.09 | 0/31 |
| September–November | 2 | −$1.00 to +$0.94 | −$0.21 to +$1.72 | 1/2 |

No one-week omission rescued the earlier result. The later
five-pair result came from just two weeks with opposite net signs.
The ranges describe sensitivity and do not change eligibility.
