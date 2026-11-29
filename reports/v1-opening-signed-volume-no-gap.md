# Signed-volume opening model without overnight gaps

Register before fitting. Keep the signed-volume model's two directional
volume features and remove both raw overnight gaps. Keep the original
eligibility, 2022–2024 training rows, penalty, positive score, entry,
stop and costs. This compares the signed-volume recipe with and without
gap inputs under the same screen. Require positive one-share net
and better net per date than always attempt in both approved splits
before portfolio replay. No later, forward or original holdout data.

## Results

The no-gap signed-volume model earned $1.56 on nine exploration
fills and selected no trades on the 82 validation dates in the
one-share replay. The model failed the validation gate and did
not proceed to portfolio replay. Together with the no-gap
combined fit, this shows that neither retained a positive
validation signal after omitting the gaps. Artifacts are under
`data/v1-opening-signed-volume-no-gap/`.
