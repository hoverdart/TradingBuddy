# XLF cross-asset context screen

Register two long-only XLF candidates using SPY as context. Decisions occur
at 11:00 ET on full sessions. Compare each instrument's 10:00 and 11:00
completed raw SIP minute closes.

- **Relative strength in a rising market.** Enter when SPY's change is
  positive and XLF's change exceeds SPY's.
- **Sector recovery in a rising market.** Enter when SPY's change is
  positive and XLF's change is negative.

For both rules, the control attempts the same trade on other eligible
SPY-positive sessions. The entry execution minute ends at 11:02 and the
scheduled exit execution minute ends at 15:02. Apply the frozen spread,
5 bps per-side slippage, adverse high/low prices, entry cap, and sell fees.
Each fill is one share. Skip unavailable inputs and report rejected entries
separately. Report net across opportunities, net per fill, and pre-cost
execution-window close moves, including rejects in the latter. A candidate
must have positive net and beat its control per fill in both splits to
advance to portfolio replay. This is an exploratory screen on previously
examined dates. It does not simulate stops, settlement, or portfolio risk.
Only the approved exploration and validation snapshots are in scope.

## Results

| Split | Rule | Signal fills / opportunities | Signal net | Signal / control net per fill |
|---|---|---:|---:|---:|
| Exploration | Relative strength | 32 / 68 | −$2.22 | −$0.0695 / −$0.1052 |
| Validation | Relative strength | 9 / 18 | −$1.22 | −$0.1357 / −$0.0689 |
| Exploration | Sector recovery | 34 / 51 | −$4.73 | −$0.1392 / −$0.0675 |
| Validation | Sector recovery | 9 / 17 | −$1.03 | −$0.1145 / −$0.0795 |

Neither rule passed. Mean pre-cost execution-window close movement on
signal dates was negative in all four rows. In validation, both rules also
lagged their controls per fill. Only nine validation trades filled for each
candidate. Per-date opportunities, cap rejects, and verified snapshot
checksums are in `data/v1-cross-asset-context/screen.json`.
