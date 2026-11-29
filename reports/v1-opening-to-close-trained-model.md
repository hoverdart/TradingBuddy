# Late-day XLF model using opening structure

Register before fitting. Use the ten original 10:00 XLF and SPY
features, and fit one ridge model against the modeled outcome of a
15:30 XLF decision. Train on the original 2022–2024 window. The
frozen 15:32–15:45 resting-entry window, prior 30-minute low as
protective stop, and 15:55 scheduled exit match the earlier
opening-to-close screen. Preserve costs and the strictly positive
score rule. Use features known at 10:00 without updating them at 15:30.

Score exploration and validation without refitting. Require positive
one-share net and a per-date lead over always attempt in both
before an account replay. No later, forward, or holdout data.

## Results

The earlier fit produced no positive scores across 328 exploration
and 82 validation dates. Both windows stayed at cash. The control
nets were −$36.10 and −$9.60, matching the fixed-rule screen's
execution outcomes. The trained model failed the positive-net
requirement. Reproduce with
`uv run --no-sync python data/v1-opening-to-close-trained-model/screen.py`.
