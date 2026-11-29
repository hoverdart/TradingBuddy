# Price support for the influential October 2022 training row

Register before checking. Reconstruct the October 13, 2022 one-share
training label using the original XLF SIP snapshot and opening recipe.
Verify the saved net. Retrieve SIP XLF quotes in the modeled entry
minute and the second before the modeled exit minute. Apply the
existing displayed-size and price checks. This audits the label
that most affected the prior warm-up diagnostic. It does not change
the training sample, frozen fits or holdout.

## Results

The raw bars reproduced the +$1.4311 one-share label exactly within
the saved floating-point precision. The entry cap was $30.10 and the
scheduled exit bar ended at 15:55 ET. Both sides had displayed
quote support. Using the recorded exit bid less the registered
slippage gave +$1.4542 net at the entry cap, about $0.023 more than
the bar label. The influential label reconciles and had plausible
displayed prices. The audit does not show actual order execution
or make the session representative of other dates. Snapshots and
code are under `data/quarantine/opening-influential-training-trade/`.
