# Opening-to-close momentum screen

Register before replay. Test an XLF adaptation of the opening-to-close
effect reported for SPY. Use a long XLF signal at 15:30 ET when SPY's
10:00 close exceeds the preceding regular-session close. Skip shortened
sessions and reset prior context at split boundaries. Require positive
volume and causal availability. Use the XLF 15:30 entry cap and a
protective stop at the low of the preceding 30 completed minutes.

The first eligible resting fill is the minute ending 15:32. The order
expires after the 15:45 bar, halfway through the final half hour. Use
the existing adverse trade-through rule, protective stop timing, 5 bps
slippage plus XLF spread, and scheduled 15:55 exit. Require positive
one-share net and better net per scored date than always attempt in both
approved splits before portfolio replay. No holdout or forward data.

[Gao et al., Market intraday momentum](https://doi.org/10.1016/j.jfineco.2018.05.009)

## Results

The one-share adaptation lost $21.21 on 180 exploration fills and
$4.67 on 39 validation fills. Always attempt lost $36.10 and $9.60
respectively. The candidate reduced activity and total loss, and
failed the positive-net requirement in both windows. It did not
advance to portfolio replay. These outcomes concern the stated
long-only XLF adaptation under simulated trading costs.
Reproduce with
`uv run --no-sync python data/v1-opening-to-close-momentum/screen.py`.

## Earlier execution replay

Register before computing. Apply the same rule and complete late-bar
requirement to the 2022–2024 Phase 2 research archive. Preserve the
original exploration spread, per-side slippage, sell fees, entry cap,
stop trigger and 15:55 exit. Compare against always attempt on the
same eligible dates. The directional test used different price marks
and did not model fills. Require positive net and a per-date advantage
here to pass the earlier execution screen.

The rule attempted 289 of 496 eligible sessions and filled 280. It
lost $24.73, or $0.050 per eligible date. Always attempt lost $43.85,
or $0.088 per eligible date. The rule reduced aggregate losses by
trading less and failed the positive-net requirement. The earlier
directional pattern did not produce positive modeled net with the
registered execution rules.

Reproduce with
`uv run --no-sync python data/v1-opening-to-close-momentum/earlier_screen.py`.

## Weekly matched-frequency comparison

Register before computing. Use the saved one-share traces and
match the positive-morning rule's number of attempts in each ISO
week. The expected net of a uniform matched schedule is the sum
of each week's mean eligible net times its observed attempt count.
Keep expired orders at zero. Report the exact expectation, observed
candidate net, and their difference across all three windows.
This retrospective comparison matches activity while preserving
the underlying execution outcomes.

| Window | Signal net | Matched expected net | Signal minus matched |
|---|---:|---:|---:|
| Exploration | −$21.21 | −$20.42 | −$0.79 |
| Validation | −$4.67 | −$5.02 | +$0.34 |
| Earlier | −$24.73 | −$25.79 | +$1.06 |

Once weekly activity is matched, the differences are small, change
sign across windows, and leave the signal negative throughout.
Reproduce with
`uv run --no-sync python data/v1-opening-to-close-momentum/matched.py`.

## XLF confirmation of positive SPY mornings

Register before computing. Among the existing positive-SPY-morning
attempts, retain sessions where XLF also rose from its previous
regular close to 10:00. Compare against the remaining positive-SPY
mornings using the original XLF execution records. Require timely,
positive-volume XLF price marks and adjacent exchange sessions.
Advancement requires positive net and a per-fill lead in both
examined splits.

| Split | Confirmed fills | Confirmed net | Confirmed net per fill | Comparison net per fill |
|---|---:|---:|---:|---:|
| Exploration | 132 | −$15.06 | −$0.114 | −$0.128 |
| Validation | 30 | −$3.83 | −$0.128 | −$0.094 |

All positive-SPY-morning attempts were eligible, and the two cohorts
reconciled to their source totals. Confirmation lost money in both
splits and underperformed per fill in validation. It failed the
advancement gate. Reproduce with
`uv run --no-sync python data/v1-opening-to-close-momentum/confirmation.py`.
