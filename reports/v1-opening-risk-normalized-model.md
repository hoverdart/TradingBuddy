# Opening model trained on risk-normalized outcomes

Register before fitting. Keep the original opening features, ridge
penalty, 2022–2024 training dates, execution assumptions and protective
stop. In training only, express each realized one-share net in units
of the initial entry-cap-to-stop distance. Nonfills remain zero.
Fit a single model and attempt only when predicted risk-normalized
net is positive. Measure evaluation outcomes in original dollars.

The short-list criterion remains positive one-share net and greater
net per scored date than always-attempt in exploration and validation.
Later, forward and original holdout data are excluded.

## Results

The 495-row fit selected eleven exploration fills for −$0.48 and seven
validation fills for −$0.61 in the one-share screen. It attempted more
trades on both splits than the original model and failed the positive
net requirement on both. It did not reach portfolio replay. Reproduce
with `uv run --no-sync python data/v1-opening-risk-normalized-model/screen.py`.
