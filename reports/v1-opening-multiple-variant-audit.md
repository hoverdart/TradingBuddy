# Selection sensitivity across opening variants

Register before calculation. Include every saved fitted XLF opening
model using the exact original eligible dates, outcome labels, and
filled flags in both historical splits. This scope keeps the one-share
execution and exposure opportunity comparable. Use zero for
unattempted sessions. Pool exploration and validation net in matched
ISO-week blocks, preserving shared trade outcomes among variants.

Divide each model's total by the square root of the sum of its
squared weekly totals. Apply the same random sign to a given week
across all models. In 10,000 draws, seed 20261128, report the fraction
where the largest model statistic meets the observed maximum.
Also report the corresponding single-model fraction for the observed
leader. This is a descriptive symmetry reference, conditional on
examined windows and model choices. It does not establish a formal
significance level or change the forward registration.

## Results

Twenty-nine models shared the original outcome and eligibility rows
across 87 split-specific ISO-week blocks. Sector breadth had the
highest observed normalized score, 1.618, and +$1.79 one-share net
across the two splits.

- When considering its own statistic alone, 523 of 10,000 sign
  assignments (5.23%) matched or exceeded its result.
- When considering the maximum statistic across all 29 models,
  4,038 assignments (40.38%) matched or exceeded it.

The simultaneous sign flips retain correlation from overlapping
trade dates. The comparison shows how much the apparent extremity
depends on focusing on the best outcome after examining many
variants. Week-level independence and sign symmetry are reference
assumptions. Reproduce with
`uv run --no-sync python data/v1-opening-multiple-variant-audit/audit.py`.
