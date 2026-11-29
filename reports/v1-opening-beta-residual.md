# Beta-adjusted opening pullback

Register before replay. For each full session estimate XLF's beta to
SPY using the preceding 20 paired close-to-close daily log changes within
the same split. Require 21 consecutive paired, usable prior closes.
At 10:00, calculate each instrument's change since its prior close.
Among SPY-positive mornings, attempt the original XLF trade if the
XLF change minus beta times SPY's change is strictly negative.
Compare with all eligible SPY-positive mornings under identical
entry, stop, exit and one-share cost assumptions.

Require positive net and a per-date advantage over always attempt
in both approved splits before portfolio replay. No fit or threshold
is selected using evaluation outcomes. No forward or holdout data.

## Results

The one-share candidate lost $11.29 on 90 exploration fills and $1.28
on 13 validation fills. Always attempt on the same eligible dates
lost $22.18 and $6.14 respectively. The challenger failed the
positive-net requirement in both windows and did not advance to
portfolio replay. Reproduce with
`uv run --no-sync python data/v1-opening-beta-residual/screen.py`.
