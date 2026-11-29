# XLF opening recovery after a rise in VIX

Test whether a higher VIX close in the preceding exchange session
followed by a positive first half-hour in both XLF and SPY identifies
a profitable intraday recovery. Compare the prior two exchange
sessions' VIX closing values, requiring both exact dates. Compare
aligned opening signals on rising-VIX dates against those on flat
or falling VIX dates. Keep the existing XLF one-share 10:02–10:30
resting entry, original cap, adverse 15:55 exit, spread, slippage,
and fees. Require positive net and a per-fill lead in exploration
and validation. The earlier window and current Cboe history are
descriptive. This screen does not verify historical data revisions.

| Window | Rising-VIX fills | Rising-VIX net | Rising-VIX net per fill | Control fills | Control net per fill |
| --- | ---: | ---: | ---: | ---: | ---: |
| Earlier | 70 | −$5.41 | −$0.0773 | 102 | −$0.0414 |
| Exploration | 53 | −$4.38 | −$0.0827 | 54 | −$0.0938 |
| Validation | 10 | −$2.68 | −$0.2678 | 26 | −$0.1304 |

The rule lost money in every window and failed the two-window gate.
Usable exit bars are required for the comparison. The first two
sessions of each window are excluded because VIX inputs use only
dates within that window.

Reproduce with `uv run python data/v1-xlf-vix-reversal/screen.py`.
[Cboe VIX historical data](https://www.cboe.com/tradable_products/vix/vix_historical_data/)

## Price attribution

Compare the 10:00 and 15:55 closes for each modeled fill. Keep the
same candidate and control fills, and report gross, execution
adjustment, and net per share.

| Window | Prior VIX move | Gross per fill | Execution adjustment per fill | Net per fill |
| --- | --- | ---: | ---: | ---: |
| Earlier | Rising | +$0.00899 | −$0.08633 | −$0.07734 |
| Earlier | Flat or falling | +$0.04409 | −$0.08547 | −$0.04138 |
| Exploration | Rising | +$0.02967 | −$0.11235 | −$0.08268 |
| Exploration | Flat or falling | +$0.01986 | −$0.11366 | −$0.09379 |
| Validation | Rising | −$0.15535 | −$0.11243 | −$0.26778 |
| Validation | Flat or falling | −$0.02095 | −$0.10947 | −$0.13042 |

The rising-VIX group narrowly led before costs in exploration and
substantially lagged in validation. Validation had ten rising-VIX
fills. The breakdown reconciles the original replay row for row.
Reproduce with `uv run python data/v1-xlf-vix-reversal/price_attribution.py`.
