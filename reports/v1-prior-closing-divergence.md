# Prior closing half-hour divergence

Register before computing. Test whether XLF recovers intraday after
it fell during the preceding session's last half hour while SPY rose.
Use the close of the minute ending 30 minutes before the scheduled
close and the scheduled closing-minute price, including early closes.
Require both bars in both instruments to be known on time and have
positive volume. This minute-bar signal does not identify auction trades.

Use the fixed one-share XLF resting entry, scheduled exit, and costs
from the Phase 2 market-gap screen. Compare against other eligible
sessions and require positive net and a higher net per fill in both
examined splits before portfolio replay.

| Split | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 35 | −$1.00 | −$0.029 | −$0.133 |
| Validation | 18 | −$0.62 | −$0.034 | −$0.173 |

The signal improved net per fill by $0.105 and $0.138, respectively.
The primary cap failed the positive-net requirement in both splits.
Reproduce with
`uv run --no-sync python data/v1-prior-closing-divergence/screen.py`.

## Decision-mark cap sensitivity

Register before replay. Hold the signal and all eligible dates fixed.
Apply the existing cap at the 10:00 close rounded down to the cent.
Reproduce the primary fills and preserve the expiry, trade-through
rule, costs, and scheduled exit. Report the same candidate and
comparison metrics. Treat the result as an execution diagnostic on
examined windows.

The lower cap lost $1.27 on 27 exploration fills and gained $0.38
on 15 validation fills. The comparison averaged losses of $0.112
and $0.140 per fill, respectively. The lower cap removed eight
exploration fills that had earned $1.58 combined at the original
cap. The result remained negative in exploration.

Reproduce with
`uv run --no-sync python data/v1-prior-closing-divergence/at_mark.py`.

## Earlier chronological replication

Register before replay. Use the 2022–2024 Phase 2 XLF and SPY
archives, the same prior closing half-hour rule, and the same
eligibility, price and timing assumptions. Evaluate both previously
registered caps independently. Report net and net per fill versus
the comparison. Leave the forward models unchanged.

| Cap | Candidate fills | Candidate net | Candidate net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Original | 36 | −$4.37 | −$0.121 | −$0.084 |
| Decision mark | 30 | −$3.30 | −$0.110 | −$0.071 |

The signal fired on 38 of 496 eligible sessions. Both versions
lost money and lagged their comparison per fill. The more recent
validation gain at the decision mark did not replicate.

Reproduce with
`uv run --no-sync python data/v1-prior-closing-divergence/earlier.py`.

## Fixed-fill execution attribution

Register before running. On original-cap fills, measure the price move
from entry-minute close to exit-minute close. Compare the candidate
and its control in each window. Reconcile close movement, entry
premium, exit drag and fees to recorded net. Keep the fill set fixed.

| Window | Candidate close move per fill | Comparison close move per fill | Candidate modeled net |
|---|---:|---:|---:|
| Exploration | +$0.095 | −$0.007 | −$1.00 |
| Validation | +$0.099 | −$0.052 | −$0.62 |
| Earlier | −$0.024 | +$0.013 | −$4.37 |

The fixed-fill directional advantage reversed in the earlier window
before applying the entry premium, exit drag, or fees. The replay
reconciled all 865 filled candidate and comparison records to
the stored totals. Reproduce with
`uv run --no-sync python data/v1-prior-closing-divergence/attribution.py`.
