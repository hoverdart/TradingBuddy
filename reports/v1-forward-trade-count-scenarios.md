# Trade-count scenarios for the three forward arms

Register before computing. Read only eligible-session and completed
trade counts from saved replays for the three registered arms.
For each arm, use the pooled historical rate and the recent
September–November rate as separate fixed-rate scenarios. Compute
the expected count and the chance of reaching 20 over 126 independent
scored sessions. Also integrate uncertainty in the rate under a
Jeffreys beta prior, leaving session independence assumed. These
are count scenarios, with no prediction of profitability and no
changes to the 20-trade rule.

## Results

| Arm | Pooled trades / dates | Pooled expected trades | Recent trades / dates | Recent expected trades | Chance of 20 at fixed recent rate | Chance integrating recent-rate uncertainty |
|---|---:|---:|---:|---:|---:|---:|
| Combined | 15 / 450 | 4.20 | 6 / 40 | 18.90 | 42.9% | 48.3% |
| SPY only | 12 / 450 | 3.36 | 4 / 40 | 12.60 | 2.6% | 19.6% |
| Signed volume | 16 / 450 | 4.48 | 6 / 40 | 18.90 | 42.9% | 48.3% |

For all three arms the pooled chance is below 0.001% under both
calculations. The recent period was much more active, and the
difference between the scenarios is larger than any distinction
between combined and signed volume. The assumptions ignore clustering,
regime changes, and forward ineligibility. The calculation explains
why an inconclusive count is plausible and does not justify changing
the registered horizon. Reproduce with
`python3 data/v1-forward-trade-count-scenarios/audit.py`.

## Joint recent-rate scenario

Use the same 40 recent eligible dates for each model. Record the
three-arm closed-trade pattern on each day. For 126 independent draws
from those observed joint patterns, compute the exact probability of
at least one arm, and of all arms, reaching 20 closes. Track counts
up to 20 and collapse higher values into the same state. This
preserves the observed concurrent fills and assumes daily patterns
are independent over time. It measures frequency only.

The 40 recent sessions included 33 with no model close, one with
only the SPY model, three with the combined and signed-volume models,
and three with all three. Under this joint scenario, at least one
model reaches 20 closes in **43.1%** of windows and all three reach
20 in **2.4%**. Treating the same marginal rates as independent
across models would yield 68.3% and 0.5%, respectively. The marginal
rate calculations reproduce the original fixed-rate scenario.

This scenario uses only four observed daily patterns from a short
period. Actual forward overlap and serial clustering can differ.
Reproduce with
`uv run python data/v1-forward-trade-count-scenarios/joint_recent.py`.

## Five-session block sensitivity

Keep consecutive sessions together to preserve short-run clustering.
Use each recent date once as a possible start for a five-session
block, wrapping at the sample boundary. Draw 25 blocks independently
and one independent daily pattern to span 126 sessions. Evaluate the
same count gates with the same capped-state calculation.

| Recent scenario | Combined | SPY only | Signed volume | At least one | All three |
| --- | ---: | ---: | ---: | ---: | ---: |
| Joint daily patterns | 42.9% | 2.6% | 42.9% | 43.1% | 2.4% |
| Joint five-session blocks | 43.7% | 5.8% | 43.7% | 43.7% | 5.8% |

The probability that at least one arm reaches 20 was similar in
both scenarios. The all-model result was more sensitive to keeping
recent sessions together. The 40 dates leave substantial uncertainty
about longer-run clustering. Neither scenario evaluates profitability
or changes the frozen protocol.

Reproduce with
`uv run python data/v1-forward-trade-count-scenarios/joint_block_recent.py`.
