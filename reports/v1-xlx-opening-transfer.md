# Opening strategy transfer to XLK and XLE

Register both sectors and both fits before scoring. Apply the frozen
combined XLF fit directly to each sector's opening features and SPY
context. Separately refit the unchanged recipe on each sector's
2022–2024 stops-and-costs outcomes. Score the original chronological
exploration and validation splits. Use each sector's measured spread
from the original liquidity screen and the existing 5 bps slippage.
Keep the zero score threshold and the original fill, stop and exit
rules. Report every arm. Require positive one-share net and higher
net per date than always attempt on both splits before portfolio
replay. These are shared calendar periods. No forward or holdout data.

Only the XLK-specific refit passed both one-share screens. Before
running its portfolio, register independent $1,000 accounts using
the original sizing, fee, risk, settlement and protective-stop rules
with the traded symbol set to XLK. Use the same signals and control
dates. Require positive net, better net per trade than always attempt
and no terminal halt in both splits.

## One-share results

| Instrument | Fit | Exploration net (fills) | Validation net (fills) |
|---|---|---:|---:|
| XLK | Sector refit | +$7.49 (28) | +$4.17 (10) |
| XLK | Frozen XLF | +$20.33 (3) | $0.00 (0) |
| XLE | Sector refit | +$1.17 (4) | $0.00 (0) |
| XLE | Frozen XLF | −$0.27 (7) | −$0.67 (5) |

## XLK portfolio results

| Split | XLK closes | XLK net | Always-attempt net | Cash |
|---|---:|---:|---:|---:|
| Exploration | 5 | +$2.04 | −$26.13 | $0.00 |
| Validation | 7 | +$0.54 | −$20.57 | $0.00 |

The XLK refit completed both windows without a halt and cleared the
historical gate. The risk budget blocked 23 of 29 exploration attempts
and 3 of 10 validation attempts. The exploration control halted on
drawdown. Its validation control completed. None of the seven closed
XLK validation trades was the shared XLF April 2 trade. These are
separate instruments on the same examined calendar splits, so the
XLK result warrants further testing rather than a profitability claim.

XLK and XLE had a December 5, 2025 share split. The fit used raw
bars and the XLK refit skipped the ex-date. Sizing was evaluated
at each day's actual raw price. The split remains a confound for
cross-period comparisons. See the
[original listing review](phase-1-listing-review.md).
The fitted models and traces are under `data/v1-xlx-opening-transfer/`.

## Split-date sensitivity

On December 5, 2025 the raw overnight gaps were −49.77% for XLK
and −50.10% for XLE. Dividing the previous closes by the declared
2-for-1 ratio before calculating the gap gives +0.47% and −0.20%.
Recomputing the scores with only that input changed left all four
model decisions at skip. The split distorted the score magnitude
without directly contributing a traded date to these results. This
does not test longer-running effects on share sizing. Reproduce with
`uv run --no-sync python data/v1-xlx-opening-transfer/split_sensitivity.py`.
