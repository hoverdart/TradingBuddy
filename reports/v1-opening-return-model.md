# Opening-structure model with a normalized return target

Register before fitting. Use the earlier training dates, ten opening
features, stop-aware fills, frozen costs, and ridge penalty from the
existing dollar-net model. Train on net per share divided by the
entry cap and expressed in basis points. Preserve zero for an
expired entry. This normalization makes outcomes in different price
regimes comparable. The fitted score must be strictly positive to
attempt entry.

Score original exploration and validation without refitting, and
report realized dollar net for comparability to the always-attempt
control. Require positive net and more net per scored day than the
control in each split before portfolio replay. The current forward
model remains fixed. Later historical, prospective, and holdout data
are outside scope.

## Screen and portfolio gate

The model passed the one-share screen with +$0.59 on nine exploration
fills and +$0.44 on one validation fill. Before portfolio replay,
register the same opening-range stop portfolio and gate as the dollar
model. Require positive net, better net per trade than always attempt,
and no terminal halt or unresolved position on both splits.

## Portfolio results

The normalized model netted +$0.53 on nine exploration trades and
+$1.82 on one validation trade. All positions closed and no terminal
halt occurred. The always-attempt control lost $30.07 and $29.16 and
halted early in both splits. The portfolio research gate passed, but
the validation trade was the same one selected by the original dollar
model. A positive margin of $0.53 in exploration and one overlapping
validation trade do not establish a stronger candidate. No examined
later window or prospective outcomes were consulted. The model and
account ledger are under `data/v1-opening-return-model/`.
