# XLF opening model with sector breadth

Register before fitting. Add one feature to the original XLF and SPY
opening model: the fraction of XLV, XLK and XLE trading above their
own regular-session opening prices at 10:00 ET. These are the other
three ETFs in the fixed eligibility group. Require complete, usable
first-30-minute bars for each. Keep the original labels, 2022–2024
training dates, ridge penalty, execution costs and zero threshold.

Require positive one-share net and superior net per scored date versus
always attempt on both approved splits before portfolio replay.
Do not read later, forward or holdout data.

The one-share screen passed (+$1.35 exploration and +$0.44
validation). The portfolio stage keeps the original XLF runner and
independent $1,000 accounts. Require positive net, better net per
trade than always attempt and no terminal halt in both splits.

## Portfolio results

The sector-breadth fit earned $4.98 on eight exploration trades and
$1.82 on the sole validation trade. Both accounts completed without
a terminal halt. Always attempt lost $30.07 and $29.16 before its
drawdown halts. The challenger cleared the numerical historical
gate. It replaced February 12, 2025 with April 24, 2025, a winner
also selected by the signed-volume fit. All seven other exploration
attempts and the April 2, 2026 validation attempt matched the
original combined model. This gives no new positive validation date.
The fit and replay are under `data/v1-opening-sector-breadth/`.

## Examined later-window diagnostic

On the September–November 2026 extract, all 40 eligible dates and
all seven entry attempts matched the original combined model.
Both replays therefore produced identical portfolio events in all
arms. The model closed six trades for +$5.18 and completed the
window without a halt. Sector breadth supplied no incremental
decision in this window. See the
[registered diagnostic](v1-opening-sector-breadth-later.md) and
`data/v1-opening-sector-breadth-later/`.
