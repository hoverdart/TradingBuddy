# XLF and the level of the Treasury curve

Test whether the absence of a 2-year/10-year inversion is a useful
background condition for intraday XLF longs. Use the 10-year minus
2-year H.15 yield spread from the third preceding exchange session,
with the same publication lag as the steepening test. A spread of
zero or greater qualifies. Compare with strictly inverted dates.
Use the existing 10:00 decision, one-share resting cap and costs for
the initial bar benchmark, and the existing 250 ms quote pair as an
independent execution sensitivity on quote-covered signal dates.
Read only the approved exploration and validation prices and the
existing historical quote benchmark. Require positive net and a
per-date quote advantage in both windows before further evaluation.
Current FRED vintages leave historical revisions unverified.

| Window | Eligible noninverted dates | Inverted dates | Bar net (fills) | Displayed quote net (dates) |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 322 | 0 | −$36.36 (309) | −$4.43 (313) |
| Validation | 80 | 0 | −$11.18 (79) | −$2.96 (76) |

The curve never inverted on an eligible signal date in either window.
The rule was therefore equivalent to offering an entry on every
eligible date. Its net was negative in both execution benchmarks,
and the proposed comparison could not be evaluated.

Reproduce with `screen.py` and `quotes.py` under
`data/v1-xlf-yield-curve-level/`.

## Earlier regime comparison

Apply the unchanged lag, curve classification, and bar execution
to the pre-existing 2022–2024 raw SIP archive. Compare both regimes
using the same one-share costs. This is a descriptive historical
comparison using the existing date reservation and current-vintage
yields. The fixed-clock quote archive does not cover this period.

| Curve | Eligible dates | Modeled fills | Bar net | Net per fill |
| --- | ---: | ---: | ---: | ---: |
| Noninverted | 18 | 18 | −$1.40 | −$0.0781 |
| Inverted | 473 | 447 | −$40.77 | −$0.0912 |

Both regimes lost money. The noninverted group was small and its
slightly lower loss per fill does not establish an executable edge.
Taken together, the earlier and later windows have different
regime coverage, which limits cross-window comparison.

Reproduce with `uv run python data/v1-xlf-yield-curve-level/earlier.py`.
