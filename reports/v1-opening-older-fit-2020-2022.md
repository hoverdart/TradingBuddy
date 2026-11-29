# Frozen older opening fits on the 2020–2022 archive

Register before evaluating. Apply both saved 2016–2018 fits
from the pre-2020 test to the adjacent September 30, 2020
through September 29, 2022 archive. Keep model coefficients,
normalization, strictly positive signal, and opening features
fixed. Use the original XLF bar replay, spread and slippage,
fees, risk constraints, and independent $1,000 accounts.
Compare cash and always-attempt on the same eligible dates.
Require positive net, a per-trade lead over the control,
at least 20 closes, and no terminal halt.

Some other model recipes used this archive for training.
It is a chronological out-of-sample extension for these exact
fits. Treat it as examined for the broader research program.
The original holdout and prospective windows remain outside scope.

| Arm | Attempts | Closed trades | Net | Terminal halt |
|---|---:|---:|---:|---|
| Combined | 28 | 25 | −$13.95 | None |
| Signed volume | 33 | 30 | −$17.84 | None |
| Always attempt | 500 | 68 | −$29.48 | Drawdown |
| Cash | 0 | 0 | $0.00 | None |

Both models cleared the 20-close floor. Both lost money and
lost more per trade than the halted control. The controls
reconciled exactly between models on all 500 scored dates.
Neither saved fit passed the chronological extension.

Reproduce with
`uv run --no-sync python data/v1-opening-older-fit-2020-2022/replay.py`.

## Matched activity comparison without account halts

Register before computing. Use the same 2020–2022 predictions
and common complete one-share label dates. Reconstruct the
original cap, stop, expiry, costs, and zero-for-no-fill labels.
Match the number of attempts within each ISO week across
10,000 uniform random schedules with seed 20261128. Calculate
the exact expected matched net and the share at least as good
as the model. The same weekly activity is given retrospectively
to each comparison schedule.

| Model | One-share net | Matched expectation | Central 95% matched interval | Matched schedules at least as good |
|---|---:|---:|---:|---:|
| Combined | −$2.89 | −$3.20 | −$5.10 to −$1.17 | 37.52% |
| Signed volume | −$3.89 | −$3.76 | −$5.85 to −$1.56 | 53.08% |

The 499 complete one-share dates included every model attempt.
Neither observed result is unusual relative to matched schedules.
The one-share analysis holds trade labels fixed and does not
inherit the always-attempt account's halt.

Reproduce with
`uv run --no-sync python data/v1-opening-older-fit-2020-2022/matched.py`.

## Decision-bid entry sensitivity

Register before collecting. Keep the original 2016–2018 fits
and their saved 2020–2022 signal dates. Collect the existing
decision-bid quote window on the union of both signals. Use the
same delay, freshness and bid-cap rules as the decision-bid
study, with sizing computed from the original cap. Use matching
quote-eligible dates for the comparison, and reproduce the
unrestricted original account first. No refitting or forward data.

| Model | Matched original net (closes) | Decision-bid net (closes) |
|---|---:|---:|
| Combined | −$14.51 (24) | −$12.89 (19) |
| Signed volume | −$18.40 (29) | −$15.93 (24) |

Both models lacked a qualifying decision quote on December 2,
2021, a profitable original close. On the remaining common
signals, the bid cap reduced aggregate losses but increased
loss per close for both models. Reproduce with
`uv run --no-sync --env-file .env python data/v1-opening-at-mark-entry/bid_cap_later.py --middle --original-sizing`.

Realized budget overruns fell from seven to four for combined and
from seven to three for signed volume on the common quote dates.
