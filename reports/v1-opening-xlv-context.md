# XLF opening model with XLV context

Register before fitting. Add the five existing opening features from
XLV to the ten XLF and SPY features. XLV was selected by the original
non-performance liquidity ranking and represents a distinct sector.
Require all three same-calendar inputs at 10:00 ET. Reuse the original
XLF targets, cost assumptions, penalty and positive decision rule.
Fit only on 2022–2024 sessions and screen exploration and validation
without refitting. Require positive one-share net and an advantage
over always attempt per scored date in both before portfolio replay.
Use no later, forward or holdout bars.

## Results

The model fit 495 training rows. It lost $0.07 on eight exploration
fills and gained $0.44 on the same sole April 2 validation fill as the
original model. The amounts are one-share net after modeled costs.
XLV context did not clear the exploration gate, so the challenger did
not enter portfolio replay. Artifacts are under
`data/v1-opening-xlv-context/`.
