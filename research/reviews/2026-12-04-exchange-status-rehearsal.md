# Exchange trading-status evidence and entry readiness

Alpaca's status stream distinguishes CTA halt and resume messages.
Its UTP codes distinguish a volatility pause, return to quoting and
return to trading. The rehearsal treats the CTA limit-status code as a
blocked condition until an explicit resumption arrives. Informational
CTA messages such as price indications leave the governing status in
place. [Alpaca real-time stock data](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

The replay chooses the newest exchange event among status messages
already received on the current subscription. A late older message
can fill in historical context. The earlier comparison remains
bound to the original cutoff. Equal event timestamps with conflicting
states produce an unresolved status. A connection restart requires a
status receipt on the new subscription. [Status projection](../../src/tradingbuddy/research/alpaca_trading_status.py)

In the synthetic journal, the exchange halt denied entry, and a later
trading-resumption receipt cleared the exchange check for a new decision.
A repeat of the blocked decision stayed denied. Quotation resumption,
delayed-feed evidence and a reconnected stream without fresh status
each kept entry blocked. The operator halt still latched the journal
after the exchange resumed. [Offline status tests](../../tests/test_alpaca_trading_status.py)

At 09:13 UTC on December 4, read-only preflight checks confirmed SPY
and XLF status subscriptions on IEX and delayed SIP. Neither connection
received a status message during its 1.5-second observation. The test
endpoint authenticated and omitted `FAKEPACA` from its acknowledged
status subscriptions. These checks establish subscription behavior.
Actual receipt timing for a market halt and resumption remains open.
[Alpaca subscription protocol](https://docs.alpaca.markets/us/docs/streaming-market-data)

## Scheduled resumption times and consolidated events

Nasdaq Trader's historical RSS responses listed 56, 69 and 160 notices
for December 1–3. All three enclosed counts matched their headers.
None listed SPY or XLF. Nasdaq describes the quote and trade resumption
fields as scheduled times. In 240 volatility-pause notices, the quote
field was the halt timestamp rounded down to the second. These fields
provide schedule evidence. [Nasdaq RSS guide](https://www.nasdaqtrader.com/Trader.aspx?id=TradeHaltRSS),
[Nasdaq field definitions](https://www.nasdaqtrader.com/Trader.aspx?id=TradeHaltCodes)

The historical SIP comparison used every Nasdaq-listed `T3` notice in
those responses with separate quote and trade times and a quote time at
or after the halt. Six notices qualified. Each listed a five-minute
interval before scheduled trading resumption. The historical endpoint
returned zero quote updates and zero trade reports in all six intervals.
It returned quotes for all six and trades for five in the first 30
seconds after the scheduled trade time. SXTPW had two quotes and zero
trade reports in that 30-second sample. [Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1),
[Alpaca historical trades](https://docs.alpaca.markets/us/reference/stocktrades-1)

The comparison establishes what those archives contained. It leaves
actual status transitions and subscriber receipt timing unresolved.
The private archive includes all three RSS responses and 12 fully
paginated SIP requests. Reproduce with
`uv run --no-sync python scripts/audit_halt_resumption.py`.
The `resumption-coverage.json` SHA-256 is
`243eb087964fcc14ddd5c861cf90d532d8723adc5ba8081f49b971cccf5b4bae`.

## Current public halt notices and their receipt times

Nasdaq Trader's current RSS feed covers Nasdaq-listed securities and
securities listed at other exchanges. The service updates once per
minute. The recorder serializes captures and checks for a full minute
since the previous request. It preserves the provider's publication
clock, the local receipt clock, the dated halt notice and any announced
quotation or trading resumption times.
[Nasdaq RSS guide](https://www.nasdaqtrader.com/Trader.aspx?id=TradeHaltRSS) · [Public notice observer](../../scripts/observe_nasdaq_halt_board.py)

The December 4 observation reached the host at 12:34:05.537689 UTC.
The feed's stated publication time was 12:34:02 UTC. All 22 notices
matched the declared count. Ten had December 3 halt dates, and the
oldest dated to February 2019. Neither SPY nor XLF appeared in this
snapshot. The current feed uses `Market` for the listing venue, while
the previous dated historical responses use `Mkt`. The shared parser
accepts both forms and the historical SIP comparison reproduced its
original receipt exactly.

The NYSE public board and Nasdaq's dated archive also identify two
NYSE Arca cases with matching halt times to the second. DMXU appeared
on December 2 at 10:00:03 a.m. Eastern, and DGZ on December 3 at
3:27:49 p.m. Eastern. The corresponding Nasdaq records preserve the
additional `.523` and `.716` seconds. Each pair listed the same
scheduled trading resumption. The NYSE landing page returned HTTP 200
to the host. Its raw HTML lacked the rendered current table, so the
NYSE comparison used the exchange's indexed dated views.
[NYSE December 2 board](https://www.nyse.com/trade/trading-halts?os=ios) · [NYSE December 3 board](https://www.nyse.com/trade/trading-halts?_sp=2980eaad-8285-462c-b0e8-b931e5c33441)

Replay retains a visible notice if it disappears from a later board
snapshot. It keeps a scheduled resumption separate from an actual
received status transition. The December 4 public observation leaves
the exchange status receipt unverified for both target symbols.
[Receipt tests](../../tests/test_nasdaq_halt_board.py)

```sh
uv run --no-sync python scripts/observe_nasdaq_halt_board.py audit \
  --as-of 2026-12-04T12:34:05.537689Z
```

The private snapshot receipt SHA-256 is
`856a53dd6c9a52674e414ccbdc654fa7d6c2ccdc9600303e88ab77d9ed1e7db6`.
The deployed auditor reproduced the 22 baseline notices. The December 4
capture job is loaded for 8:29, 8:31, 9:29, 9:31, 9:59 and 10:01 a.m.
Eastern, bracketing the employment, market-open and regular-entry clocks.

## Restart readiness after a trading resumption

The combined synthetic check uses a status receipt and a reconciled
account snapshot from the same decision cutoff. For this rehearsal,
the snapshot's event time must be at or after the local trading-resume
receipt. The order journal holds its committed receipts fixed through
the readiness write. A competing SQLite writer could acquire its own
reservation only after the check released the order journal.
[Combined readiness check](../../src/tradingbuddy/research/synthetic_resume_readiness.py)

The first synthetic resumption cleared the exchange condition while
three open shares still blocked the decision. After a cancellation and
another halt and resumption, an otherwise matching snapshot remained
too early. The next snapshot showed one held share, zero open shares
and $405 in settled cash. It cleared the combined check. A duplicate
copy of the same resume message preserved the earlier receipt time. The
already blocked decision stayed blocked, and a subsequent operator
halt withheld the confirmed balance from new decisions.
[Integrated rehearsal tests](../../tests/test_synthetic_order_journal.py)

## Wick-rule inputs after a halt

The existing H2 rule requires every minute from the open through its
current candle. A missing halt minute can therefore leave its session
VWAP unavailable after trading resumes. For a separate research
candidate, the synthetic rehearsal starts history at the first whole
five-minute boundary at or after receipt of both the halt and trade
resumption. It keeps H2's six prior candles plus a candidate candle.
The receipt builder requires all five positive-volume minute bars per
candle on the same observed feed. A future comparison would need to
decide how to handle zero-volume bars and whether to use post-resumption
VWAP. It would also need a separate account and order-readiness check.
[Original H2 rule](../../src/tradingbuddy/strategies/wick_rejection.py) ·
[Warmup rehearsal](../../src/tradingbuddy/research/resumed_wick_warmup.py)

A halt receipt one nanosecond after a boundary moved the start to the
following five-minute boundary, even though the trade resumption was
already visible. A late warmup minute made the evidence available one
microsecond after the last candle end. Rechecking the earlier cutoff
preserved the missing minute. A repeated resume left the original
start in place, and a second halt invalidated the warmup. Quote-only
status, conflicting exchange states, and a resumed state from a new
subscription without a visible halt each left the pair unverified.
[Status fixtures](../../tests/test_alpaca_trading_status.py) ·
[Candle fixtures](../../tests/test_candle_receipts.py)

The exchange's published reopening procedure can extend a volatility
pause until reopening. Public schedules may therefore disagree with the
actual status received by a subscriber. The warmup fixtures establish
the behavior of the replay on synthetic receipts. The archive still
lacks an observed SPY or XLF halt-to-resume pair for this check.
[NYSE reopening process](https://www.nyse.com/network/article/nyse-increases-resiliancy-during-extreme-volatility/)

### Historical coverage on the two NYSE Arca examples

The audit used the two previously matched exchange notices and requested
one raw SIP minute-bar history per symbol for the regular session. Each
request returned one page. It rounded the public scheduled trade
resumption up to the next five-minute boundary and checked the following
seven candles, clipping the count at the session close. Neither the
schedule nor the later historical bars supplies the original subscriber
receipt time. [Nasdaq field definitions](https://www.nasdaqtrader.com/Trader.aspx?id=TradeHaltCodes) ·
[Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars)

| Case | Scheduled trade resumption, Eastern | Seven-candle window, Eastern | Usable minutes before close | Complete candles from the start |
| --- | --- | --- | ---: | ---: |
| DMXU, December 2 | 10:05:03 a.m. | 10:10–10:45 a.m. | 1 of 35 | 0 |
| DGZ, December 3 | 3:32:49 p.m. | 3:35–4:10 p.m. | 2 of 25 | 0 |

Each scheduled pause contained four whole minutes. The historical SIP
response supplied no positive-volume bar in those minutes. DGZ's
session ended ten minutes before the theoretical warmup could finish.
DMXU had enough scheduled market time, but its bar history was sparse
throughout the day. These two instruments illustrate different data
constraints. The SPY/XLF warmup still needs a verified resumption.

```sh
uv run --no-sync python scripts/audit_arca_halt_warmup.py
```

The private `arca-halt-warmup-v1/coverage.json` receipt binds both RSS
sources and both complete historical responses. Its SHA-256 is
`0acb3713b1f3317d0b448bfe49e9827a871123eae01ec4dd541ccb6e36987071`.

### Trade reports in minutes without a usable bar

Two additional historical SIP requests returned all trade pages for the
same warmup windows up to the regular close. Of the 57 minutes without
a usable bar, 51 contained no trade report in the archive, five had only
odd lots, and one had six odd lots and one official-open report.

| Case | Missing usable bars | No trade reports | Odd lots only | Odd lots plus official open |
| --- | ---: | ---: | ---: | ---: |
| DMXU | 34 | 31 | 3 | 0 |
| DGZ | 23 | 20 | 2 | 1 |

Applying Alpaca's documented Tape B condition rules to each report, no
missing minute had a positive-size report eligible to update both price
and volume. Condition `I` allows volume updates only, and condition `Q`
blocks price and volume updates. The evidence is consistent with Alpaca omitting
a bar when the available reports cannot set its fields. It establishes
coverage in a later historical response. The original subscriber receipt
times remain unknown. [Alpaca aggregation rules](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated) ·
[Historical trades](https://docs.alpaca.markets/us/reference/stocktrades-1)

```sh
uv run --no-sync python scripts/audit_arca_halt_warmup.py --trade-evidence
```

The private `arca-halt-warmup-v1/trade-condition-coverage.json` receipt
binds both trade responses and the original bar archives. Its SHA-256 is
`31977e5d95f2ea36ec6953951afe0f0a7fd2017604571a40f42a9056283f15fa`.

## Shutdown and flat-account confirmation

The offline shutdown procedure commits an entry halt before it reads
account evidence. A retry of the same shutdown ID returns the original
halt timestamp. If the clock has regressed, the entry halt persists
and the shutdown observation records the clock problem. A final account
check requires a snapshot made after the stop. [Halt journal](../../src/buddycore/halt.py),
[Shutdown check](../../src/tradingbuddy/research/synthetic_shutdown.py)

In the entry-cancellation fixture, the confirmed snapshot showed
zero open orders and one share still held. The shutdown remained
unresolved. With no snapshot, the result left holdings unknown. In a
separate fixture with a recorded synthetic exit, a fresh matching
snapshot showed zero held shares and zero open orders while sale cash
remained pending. The rehearsal retained an immutable flat-account
receipt for that fixture. [Shutdown tests](../../tests/test_synthetic_order_journal.py)

## Restart with entry and exit in one journal

One offline run now follows a partially filled entry through shutdown,
cancellation and exit. After the entry halt, the cancellation released
the outstanding reservation and left one share held. A snapshot
claiming zero holdings at that point failed reconciliation. The exit
used a distinct synthetic sell instruction and required the terminal
entry receipt to be visible by its decision time. A cancellation that
occurred earlier but arrived after the exit decision was retained, and
the exit activation was rejected.

A separate Python process reopened the order and halt journals. At the
cutoff immediately before the sale fill receipt, it recovered one share
and an open exit. After that receipt arrived, a matching snapshot
confirmed zero holdings and zero open orders, with the sale proceeds
still unsettled. The process wrote an immutable confirmation tied to
the original shutdown timestamp. Broker-side shutdown remains
unverified. [Order journal](../../src/tradingbuddy/research/synthetic_order_journal.py),
[Restart evidence](../../tests/test_synthetic_order_journal.py)

## Operator status after restart

For an offline rehearsal, pass `receipt_directory` to the shutdown
check to retain one immutable record per run, shutdown ID and UTC
cutoff. Use a directory under an existing scratch or private data
directory. A retry at the same cutoff must agree with the original
record. The read-only status command reports the latest fixture cutoff.

```sh
uv run python scripts/check_synthetic_shutdown_status.py \
  --halt-journal /path/to/halt.sqlite3 \
  --order-journal /path/to/orders.sqlite3 \
  --receipt-directory /path/to/shutdown-receipts \
  --run-id synthetic-restart --shutdown-id daily
```

Exit status 3 flags missing or unverifiable evidence, an unverified
account, or unresolved exposure. Exit status 0 requires the operator
command to reproduce the flat result at the recorded cutoff. The
command also reproduces unresolved results before reporting holdings
or open-order counts. Unknown quantities appear as null.

Two companion records retain the order-journal digest and the exact
post-halt account snapshot with its snapshot-age limit. The command
checks both records and replays the order history at the recorded
cutoff to reconcile holdings, open orders and cash. For an older
receipt, rerun the reconciliation with the original snapshot, cutoff
and age limit to attach the missing evidence and preserve the original
receipt byte for byte.

In the fixture, a fresh process reproduced one held share and zero
open orders. It withheld both quantities after the unresolved
receipt was edited or its account evidence was removed. Reattaching
the original account evidence reproduced the unresolved result.
Later exit receipts preserved that historical result until a new
snapshot supported a flat account at a later cutoff.

A subsequent check filed under an older cutoff preserved the newer
result. A corrupted flat receipt, a replacement order journal with
the same run ID, and a snapshot that disagreed with the journal each
raised the flag. Restoring the original evidence cleared it. The
entry halt persisted through every check. Broker-side alerts and
shutdown remain unverified.
[Status command](../../scripts/check_synthetic_shutdown_status.py)

## Inspecting a synthetic fill timeline

The read-only command reconstructs the order and cash state from one
committed journal snapshot. It includes the opening and any scheduled
exit decision times through the requested cutoff, and the receipts that
first become visible at each checkpoint. Receipts sharing a timestamp
appear in their original journal order with one resulting state. The
report carries the same cutoff evidence hash used by shutdown verification.
[Timeline command](../../scripts/show_synthetic_order_timeline.py)

```sh
uv run --no-sync python scripts/show_synthetic_order_timeline.py \
  --order-journal /path/to/orders.sqlite3 --run-id synthetic-restart \
  --as-of 2027-02-01T14:32:03Z
```

A fresh process replayed a synthetic buy, cancellation, and sell. At the
buy's event time, its receipt was still absent and the open order held
$404 in reserve. The fill and cancellation became visible at the same
receipt time. The fill carried its synthetic quote, and the cancellation
released the remaining reserve. After the sale, the account had zero
shares, $405 in settled cash, and a pending $100 credit. The quote data
in the report comes from the saved fill receipt. The journal has no
independent quote tape for that fixture.
[Timeline and restart tests](../../tests/test_synthetic_order_journal.py)

When a separate tape is available, pass `--quote-tape` with a JSON Lines
file containing one synthetic quote `MarketObservation` per line.
The comparison matches the exact timestamp, bid, ask and both sizes.
For a matching receipt it reports the quote event and availability
times, plus the source hash carried by the observation. The stage
cutoffs are the order decision's availability, the synthetic activation
event for submission, and the fill event. The requested audit cutoff
also limits which tape receipts can appear in the report.

The second replay fixture matched the decision quote at its cutoff.
The submission quote arrived after the activation event. A quote at
the fill timestamp had different displayed size from the saved quote.
The exact match arrived after the fill receipt and became visible at
the later audit cutoff. A separate tape verifies the recorded match and
its timing. Broker quote provenance remains unverified.
[Quote matching](../../src/tradingbuddy/research/synthetic_quote_evidence.py)

The report records a separate SHA-256 and row count for the quote tape.
It includes every validated receipt available by the report cutoff,
including repeated receipts and books that did not match a fill. The
`synthetic_quote_receipts_v1` digest starts with that schema name and a
line feed, followed by sorted compact JSON records with sorted keys and
a line feed after each record. The digest uses UTF-8. In the fixture,
reversing tape order preserved the report. Changing an unmatched
receipt changed the tape hash while preserving the journal hash and
fill matches. A receipt after the cutoff did not affect the report.

Add `--format html` and redirect the output to a local file to browse
the same snapshot. Open the file in a browser and select a checkpoint
to see the orders, cash, and receipts available at that time. The quote
table labels the evidence against the report cutoff and displays the
stage time and quote receipt time separately. The quote tape hash and
row count appear below the timeline when a tape is supplied.
[HTML report template](../../scripts/synthetic_order_timeline.html)

```sh
uv run --no-sync python scripts/show_synthetic_order_timeline.py \
  --order-journal /path/to/orders.sqlite3 --run-id synthetic-restart \
  --as-of 2027-02-01T14:32:03Z --format html > timeline.html
```

## Scheduled shutdown on a shortened session

The offline session control uses the NYSE calendar. Regular sessions
keep the configured 10:00 a.m. through 3:30 p.m. Eastern entry window,
with its ending minute excluded. On an early close, it skips entries
for the entire session. The scheduled halt uses the replay's existing
seven-minute lead from the published exchange close. That lead includes
the five-minute flatten deadline and two minutes for the draft replay's
subsequent-bar execution convention.
[NYSE calendar](https://www.nyse.com/trade/hours-calendars) · [Draft replay timing](../../reports/phase-2-replay-protocol-draft.md#signals-and-exits)

For December 24, 2026, the scheduled close is 1:00 p.m. Eastern and
the halt is due at 12:53 p.m. In the fixture, a timer hit the boundary
on a regular day. A separate process started after the early close and
latched the halt at 1:01 p.m., the observed restart time. It retained
that timestamp on retry. The verifier reported the account unverified
when the order journal was unavailable, leaving holdings and open
order count unknown. A missing halt journal also blocked readiness.
[Session control](../../src/tradingbuddy/research/synthetic_session_control.py) · [Calendar and restart tests](../../tests/test_synthetic_session_control.py)

## Comparison with Alpaca's paper market calendar

The December 4 read-only capture found identical core opening and closing
times for all 20 NYSE sessions from December 4 through January 4. Both
calendars show the December 24 close at 1:00 p.m. Eastern and omit
December 25. The current clock response at 6:15 a.m. Eastern on December
4 reported premarket and named that day's 9:30 a.m. open and 4:00 p.m.
close. Its server timestamp fell between the local request and receipt.
[Alpaca calendar](https://docs.alpaca.markets/us/reference/calendar-2) · [Alpaca clock](https://docs.alpaca.markets/us/reference/clock-1) · [NYSE hours](https://www.nyse.com/trade/hours-calendars)

Three explicit clock projections returned core trading at the December 24
12:53 p.m. halt deadline, postmarket at 1:00 p.m. that day, and closed
on December 25. The projected next open was December 28 at 9:30 a.m.
Eastern in each case. These December 4 replies provide advance market
metadata for the shutdown fixture. Account shutdown remains an offline
rehearsal.
[Capture and verification command](../../scripts/check_paper_market_calendar.py) · [Receipt verification tests](../../tests/test_paper_market_calendar.py)

The private attempt `20261204T111514610171Z` retained all five HTTP
receipts. Offline verification reproduced report SHA-256
`7d3de3e5cd982eee0592e50d4e58dddb1e969bc3e247914e6785a12bdf1835e5`.
