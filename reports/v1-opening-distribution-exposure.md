# Distribution dates and the opening signals

Register before joining. Request XLF and SPY corporate actions only
from September 30, 2022 through May 29, 2026. Verify snapshots and
join reported cash-dividend ex-dates to the existing exploration
and validation attempt dates. Report event overlap for the combined
and signed-volume models and summarize action coverage. Keep raw
SIP features and trading logic unchanged. This is a retrospective
diagnostic. Adjusting past decisions would require evidence the
event details were public by the relevant decision time. No original
holdout or forward data.

## Results

The verified vendor responses contained 14 in-range cash-dividend
ex-dates per symbol. One additional SPY action came back outside
the requested ex-date bounds and was excluded before joining.

Neither model attempted an XLF ex-date. The combined model also
attempted no SPY ex-date. Signed volume attempted one, December 20,
2024, in exploration. That trade was one of the two signed-volume
additions. Neither model attempted an ex-date in validation. This
identifies a specific exposure to investigate, without establishing
that the dividend drove the entry. Reproduce from the quarantined
snapshots with
`uv run --no-sync --env-file .env python data/quarantine/opening-distribution-exposure/audit.py`.

## Score sensitivity on December 20, 2024

The vendor-reported SPY cash distribution was $1.965548 per share.
Adding it to the opening price when computing the prior-close gap
changes the input from −0.742% to −0.407%. Holding the fitted
coefficients and all other inputs fixed moves the signed-volume score
from +$0.0089 to −$0.0065 per share equivalent, flipping the historical
attempt to a skip.

That one-decision change produces exactly the exploration attempt
set of the already replayed signed-volume ensemble under the same
portfolio runner. That trace finished at +$2.30 versus +$4.86 for the
unadjusted fit. This illustrates the sensitivity to the distribution
on that date. It does not implement an as-of announcement feed or
revise the forward feature. Reproduce the score calculation with
`uv run --no-sync python data/quarantine/opening-distribution-exposure/gap_sensitivity.py`.
