# Displayed-price benchmark on scheduled news days

Use the original aligned CPI and weekly claims signals, and keep their
same-month-and-weekday and same-week controls, respectively. Join their
eligible sessions to the existing 250 ms fixed-clock quote benchmark.
For each release with both a quote pair and a matched quote-covered
control, compare its displayed ask-to-bid net against the mean control
net. Use the original benchmark's one-share sell fee and two additional
slippage stresses. Require positive net and a lead over matched controls
in both windows at zero added slippage. The historical quote benchmark
does not establish fills.

| Rule | Window | Quote-covered / aligned releases | Matched | Displayed net | Control net | Net +2 bps | Net +5 bps |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CPI | Exploration | 4/5 | 1 | +$0.36 | +$0.02 | +$0.34 | +$0.31 |
| CPI | Validation | 0/0 | 0 | — | — | — | — |
| Claims | Exploration | 19/19 | 15 | −$2.00 | −$0.11 | −$2.31 | −$2.77 |
| Claims | Validation | 8/8 | 8 | +$0.36 | +$0.10 | +$0.20 | −$0.05 |

The claims rule gained in validation at displayed prices but still
lost and trailed control in exploration. The CPI comparison had
only one matched exploration event and no validation opportunity.
Neither meets the two-window gate. The quote benchmark excludes
days without a usable quote pair in either required role.

Reproduce with `cpi.py` and `claims.py` under
`data/v1-news-opening-quote-benchmark/`.

## Published claims filters

On the existing quote-matched claims events, apply each previously
specified release-content filter independently. One requires a
reported week-over-week decline. The other requires the reported
level below the four-week average published exactly seven days
earlier. Keep each event's original quote controls. Exclude events
without the source inputs needed by their rule. Use the same
two-window gate and slippage cases.

| Filter | Window | Selected / comparable | Displayed net | Control net | Net +2 bps | Net +5 bps |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| Reported decline | Exploration | 9/15 | −$2.59 | −$0.55 | −$2.78 | −$3.05 |
| Reported decline | Validation | 4/8 | +$0.59 | −$0.38 | +$0.51 | +$0.39 |
| Below prior average | Exploration | 6/11 | −$1.10 | −$0.27 | −$1.22 | −$1.40 |
| Below prior average | Validation | 5/8 | −$0.11 | +$0.43 | −$0.21 | −$0.36 |

Neither filter passed the two-window gate. The reported decline
filter retained the same conflicting signs as the bar replay. The
prior-average filter lost money and trailed controls in both windows.

Reproduce with
`uv run python data/v1-news-opening-quote-benchmark/claims_filters.py`.
