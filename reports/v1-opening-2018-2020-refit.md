# Opening recipes refit just before 2020–2022

Register before fitting. Fit the unchanged combined opening and
signed-volume recipes on September 30, 2018 through September 29,
2020. Score September 30, 2020 through September 29, 2022 without
updates. Keep the feature construction, one-share stop-aware training
labels, exploration standardization, ridge penalty of 10, positive
expected-net rule, and portfolio execution unchanged.

Compare against cash, always attempt, and the saved older fits on
the same evaluation block. Require positive portfolio net, at least
20 closed trades, no terminal halt, and higher net per trade than
always attempt. This is an examined historical chronology. Neither
the original holdout nor the forward archive is in scope.

| Model | Saved older fit net (closes) | Refit net (closes) | Refit net per close |
|---|---:|---:|---:|
| Combined | −$13.95 (25) | −$6.20 (6) | −$1.03 |
| Signed volume | −$17.84 (30) | −$7.21 (8) | −$0.90 |

Both recipes used 492 complete training labels and scored the
same 500 dates as the saved fits. The always-attempt control
reproduced −$29.48 on 68 closes and halted on drawdown. Neither
refitted model halted. Both reduced aggregate losses through
fewer trades, worsened average loss per close, and failed the
profit and trade-count requirements.

Reproduce with
`uv run --no-sync python data/v1-opening-older-fit-2020-2022/refit.py`.

## Decision-bid execution check

Register before collecting. Apply the same decision-bid cap
and original-cap sizing to both refitted 2020–2022 signal sets.
Collect quotes only for the fixed signals and use the previously
registered latency and validity rules. Reconcile the original
accounts before replay. Require the original net and risk gates.

| Model | Original net (closes) | Decision-bid net (closes) |
|---|---:|---:|
| Combined | −$6.20 (6) | −$6.63 (4) |
| Signed volume | −$7.21 (8) | −$7.26 (6) |

All refitted signals had a qualified quote. The bid cap worsened
both nets, prevented two closes per model, and stopped neither
account. Both still failed the original advancement criteria.
Reproduce with
`uv run --no-sync --env-file .env python data/v1-opening-at-mark-entry/bid_cap_later.py --middle --refit --original-sizing`.

Realized budget overruns fell from two to zero for combined and
from three to zero for signed volume.

## Quote-supported entry sensitivity on expired orders

Register before replay. For each previously audited expired
bid-cap attempt, allow an additional hypothetical fill at the cap
when all quotes at a timestamp are valid and displayed supply is
sufficient for the position for at least one continuous second.
Observe the offer after the existing 250 ms assumed delay.
Record the fill on the corresponding completed minute and keep
all other caps, sizing, stop, costs and account rules fixed.
Retain the normal bar trade-through rule for all other attempts.
This is an optimistic price-availability diagnostic without
routing or queue evidence.

Both dates with displayed price support also had at least one
continuous second at sufficient size for each reconstructed
position. In this sensitivity, a quote run becomes eligible after
the full second is observed plus the modeled 250 ms delay.

| Model | Bid-cap baseline net (closes) | Quote-assisted net (closes) |
|---|---:|---:|
| Combined | −$6.63 (4) | −$4.89 (6) |
| Signed volume | −$7.26 (6) | −$5.67 (8) |

Both accounts still lost money. Crediting the quote evidence
improved the modeled results without demonstrating an execution
edge. Reproduce with
`uv run --no-sync python data/v1-opening-at-mark-entry/bid_quote_assisted.py`.
