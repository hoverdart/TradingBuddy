# Prior-session high breakout

Register before replay. Use the high of the immediately preceding
regular session, requiring a complete, observable prior-session window
from the same split. On a full current session, select the first XLF
close crossing above that high between 10:01 and 11:00 ET. The
challenger also requires SPY above its previous regular-session
close at the same decision. Compare with all eligible XLF crosses.

Keep the morning breakout studies' one-share cap, adverse fills,
signal-minute stop, 20-minute horizon, and costs. Require positive
net and a per-fill advantage over the control on both splits. Use
no later, forward or original holdout data.

## Results

The confirmed rule lost $2.07 on 20 exploration fills and $0.46
on five validation fills in the one-share simulation. Both
per-fill results were slightly above the unfiltered control
(−$0.111 and −$0.094), but remained negative. The challenger
did not advance to portfolio replay. Reproduce with
`uv run --no-sync python data/v1-prior-session-high-breakout/screen.py`.
