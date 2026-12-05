# Which trades enter the opening VWAP?

The December 1–3, 2026 pilot covers the first two regular-session
minutes of SPY and XLF, the three completed sessions in the forward
decision window at the time of collection. Both funds list on NYSE Arca,
which schedules its core open at 9:30 a.m. Eastern. The audit compares
historical Alpaca SIP trades, raw minute bars and auction records.
[SPY listing](https://www.ssga.com/us/en/intermediary/etfs/state-street-spdr-sp-500-etf-trust-spy),
[XLF listing](https://www.ssga.com/us/en/intermediary/etfs/state-street-financial-select-sector-spdr-etf-xlf),
[NYSE Arca schedule](https://www.nyse.com/trade/trading-information)

Alpaca applies the strictest applicable condition on each trade. For
example, an odd lot can count toward volume and trade count while its
price stays outside the VWAP calculation. The official-open message `Q`
updates neither volume nor VWAP. An eligible opening trade `O` can
update both. The reconstruction follows the documented minute rules for
Tape B. [Alpaca bar aggregation](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

## Findings

- The archive contains 36,946 trade reports. All 12 minutes reproduced
  the reported volume, trade count and VWAP to six decimal places.
  Each minute's VWAP denominator was smaller than its reported volume.
- The Arca opening-trade and official-open records matched across the
  trades and auctions endpoints in all six symbol-sessions. The first
  minute's bar-open price equaled the Arca opening-trade price in one
  of the six. The Arca opening trade accounted for 12.5% to 39.2% of
  the volume eligible for the first-minute VWAP.
- Weighting the two published minute VWAPs by reported bar volume gave
  a different value from weighting all eligible trades directly in each
  of the six symbol-sessions. The largest absolute difference was 0.685
  cents per share. This compares two calculations over identical time
  windows. It establishes the price-definition difference in this sample.

## Candidate for a later test

The notebook's VWAP-recovery candidate can compare an auction-inclusive
eligible-trade VWAP with the same reference excluding the confirmed
primary opening-auction print. For each version, a candidate would
require an earlier completed minute closing below its reference and a
later completed minute closing at or above its reference. Each comparison
would use a reference constructed from earlier available observations.
The pair would use the same decision clock, entry and exit rules, and
execution assumptions. The wick rule can be compared separately once
both VWAP definitions are registered. The horizon, number of attempts,
and order rules remain open. [Candidate C1](../working-notebook.md#6-ideas-that-could-challenge-h1-and-h2-later)

Historical message timestamps establish how the records were assigned
to minutes in this audit. Original receipt times and correction history
at a decision cutoff still need prospective evidence. The registered
wick rule uses a completed-bar typical-price proxy, which has its own
definition. [V0 VWAP calculation](../../src/tradingbuddy/features.py)

### Synthetic recovery and wick comparison

The rehearsal compares two consecutive completed bars. Each
eligible-trade VWAP is frozen at the start of the corresponding
bar, using only earlier trade events available by that cutoff.
The close has a separate receipt cutoff. An auction receipt that
arrives after the first reference freezes leaves the pair unavailable.

In the synthetic example, closes of 101 and 103 crossed the
auction-inclusive reference of 102. The auction-exclusive reference
was 104, so the second close stayed below it. In the five-minute
fixtures, changing the later bar's low changed whether its wick met
H2's geometry while both recovery results stayed the same. The
geometry uses the three existing H2 wick and close-location checks.
Full H2 admission also requires its warmup, range, and VWAP conditions.

A prior trade correction received exactly at the second reference
cutoff changed only the second reference. Moving that receipt one
nanosecond later preserved the original sample. A completed close
received after its own cutoff left the paired comparison unavailable.
The eventual observation schedule, holding horizon, and exits remain
open for registration.
[C1 rehearsal](../../src/tradingbuddy/research/vwap_recovery.py) · [Synthetic cutoff tests](../../tests/test_vwap_recovery.py)

### Frozen and updated references on the same closes

The frozen version keeps the VWAP available at the first bar's
start for both closes. The updated version uses the VWAP available
at each bar's own start. Both require the first close to be strictly
below its reference and the second close to reach its reference.
The comparison runs only when both closes and both versions of
each auction definition are available at their respective cutoffs.

| Synthetic closes | Frozen VWAP with / without auction | Updated second VWAP with / without auction | Crossing in both auction definitions |
| --- | ---: | ---: | --- |
| 101 to 100 | 102 / 104 | 99.60 / 99.50 | Updated only |
| 101 to 104 | 102 / 104 | 105.20 / 106.50 | Frozen only |

The first row crosses because the updated references fall below the
second close. In the second row, the price reaches both frozen
references while the updated references rise above it. One- and
five-minute fixtures reproduced both cases. A cancellation visible
at the second reference cutoff removed the only eligible trade
outside the auction in another fixture. That left the full
comparison unavailable even though the frozen references existed.
The prospective protocol still needs to define which crossing it
means to test. [Matched VWAP checks](../../tests/test_vwap_recovery.py)

## Reproduction

Three read-only Alpaca historical endpoints supplied nine snapshots and
twelve response pages. The private archive under
`data/quarantine/opening-vwap-definition-v1/` keeps request parameters,
UTC retrieval times, raw bytes, page hashes and continuation tokens.
The checksummed audit links the nine source snapshots and publishes the
arithmetic findings. [Historical trades](https://docs.alpaca.markets/us/reference/stocktrades-1),
[Historical bars](https://docs.alpaca.markets/us/reference/stockbars-1),
[Historical auctions](https://docs.alpaca.markets/us/reference/stockauctions-1)

```sh
uv run --no-sync python scripts/audit_opening_vwap_definition.py
```

`definition.json` SHA-256 is
`bb0d9ce7fb7a2df505423c9e505f04eeb984e10b3d6ccebb815f2a207a488636`.

## Which version was visible at the cutoff?

The trade-window rehearsal retains the original trade timestamp, the
provider's revision timestamp and the local availability time. A
correction changes the original minute after its receipt. A cancellation
removes the matching active trade after its own receipt. Exact duplicate
messages leave the trade state unchanged. A visible revision with
unknown original terms or a conflicting identifier fails the check.
The projector handles a single feed, symbol and New York trading date.
[Trade-window projector](../../src/tradingbuddy/research/alpaca_trade_window.py)

Synthetic receipts tested the boundaries one nanosecond before and
exactly at availability. The same two-minute window had a VWAP of $101
before the correction, $100 once the correction arrived, and $98 after
the cancellation. Replaying the earlier cutoff with the complete
receipt list reproduced the original state. A late original print also
entered its historical minute only at receipt. The historical VWAP
audit reproduced the same checksummed receipt using the shared Tape B
condition rules. [Trade-window tests](../../tests/test_alpaca_trade_window.py)

### CTA same-day correction and cancellation files

The public CTS directory publishes `CXE` files for same-day
corrections, cancellations and errors. It lists end-of-day summaries
and prior-day messages in separate files. The CXE audit checks the
session banner, message types and trailer count. It retains the HTTP
receipt and verifies the exact body SHA-256 before exposing any rows.
[CTA file inventory](https://ftp.nyse.com/cts_summary_files/)
· [CTS output specification](https://www.ctaplan.com/publicdocs/ctaplan/CTS_Pillar_Output_Specification.pdf)

The December 3 file contained 839 cancellations and 17 corrections.
Three SPY cancellations and one XLF cancellation came from FINRA and
carried sale condition `I`. The CTA file reports the cancelling
participant and the adjusted reference number. Its reported message
times describe the revisions. For replay evidence, the file first
became available at the complete local HTTP receipt on December 5 at
`02:37:24.442516 UTC`. The tape identifiers and clocks need an
independent match to an original stream before they can establish a
revision in that stream.

The December 4 CXE file returned HTTP 404 at `02:37:23.858386 UTC`,
`02:41:11.282846 UTC` and `02:41:53.046339 UTC` on December 5. The
first successful receipt completed at `02:49:20.865749 UTC`. The file
contained 872 cancellations and seven corrections. FINRA reported
five SPY cancellations, one SPY correction and one XLF cancellation.
The earliest reported revision for either ETF was the SPY cancellation
at 1:14:59 p.m. Eastern. The file supplies revision report times.
Connecting a later revision to its original opening trade still
requires the earlier trade's native identity.

The trade projector now exposes the local availability time on every
visible original and corrected version alongside the original event
time and the vendor version time. The synthetic test confirms that
the corrected print first becomes visible at the correction's own
receipt and retains the original event time.
[Trade-window clock tests](../../tests/test_alpaca_trade_window.py)

```sh
uv run --no-sync python scripts/audit_cta_trade_revisions.py \
  --session 2026-12-03 --retain
```

The December 3 audit has SHA-256
`504de3e142a4f110c47bffa95053e7e8ae26d37f14574d669f32570920daa729`.
The December 4 audit has SHA-256
`3915bc3d82497582f3d62651112bed1dcac2852089a3293eb4262821641a6988`.

### Native CTS cancellation with its earlier trade

Two public September 21 Databento CTS samples cover the first ten
minutes after the regular open. All 3,649,050 blocks passed the wire
checksum. Checking sequence on each multicast IP and port found zero
breaks in the observed 24 destinations in file A and 12 in file B.
The captures supplied four prior-day cancellation messages in A and
two in B. Only A supplied a same-day cancellation in the window.
[Databento SIP capture description](https://databento.com/blog/cta-utp-sip-pcaps)
· [CTS output specification, sections 3.5 and 6.7](https://www.ctaplan.com/publicdocs/ctaplan/CTS_Pillar_Output_Specification.pdf)

The native VST cancellation referenced the matching original trade
on the same multicast destination. The sale conditions, price and
size matched byte for byte. The original trade and cancellation
carried the same participant trade timestamp of `13:34:39.748000 UTC`.
The cancellation's second participant timestamp was
`13:35:57.758941434 UTC`. The vendor received the cancellation about
78 seconds after receiving the original. The two messages would
therefore be visible at different cutoffs even with the same trade
timestamp.

The September 21 CXE file corroborated the VST cancellation by its
participant, facility, conditions and millisecond revision time. The
output sequence, participant reference and adjusted reference differ
between the two archive products. The native references bind the
original trade to its cancellation within the packet sequence. Local
Alpaca revision delivery for this example remains unverified.

```sh
uv run --no-sync python scripts/audit_cta_native_trade_revisions.py --retain
```

The combined audit has SHA-256
`fdb778f42a1ba4f00100131175981b7557a55939bd62b3d6cc1b1a399a612b5f`.

### Prospective delayed-SIP revision observation after the close

The December 3 and 4 CXE files both contained SPY and XLF
cancellations reported just after 4:15 p.m. Eastern. The December 4
file also listed a SPY correction after 4:05 p.m. The follow-up fixes
the event window at 4:04–4:18 p.m. Eastern for SPY and XLF on four
regular sessions, December 7–10. The delayed-SIP connection starts
at 4:18 p.m. and covers receipts from 4:19 p.m. through the 4:33 p.m.
cutoff, with a 45-second grace period. The CTA CXE file for each
session provides a separate retrospective comparison.
[Alpaca delayed SIP and revision channels](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#trade-corrections)

The audit retains correction and cancellation messages by their
receipt clocks even when their provider time refers to an earlier
interval. It checks each revision against any original trade already
seen on the same connection, including the identifier and the
reported original terms. When the original trade lies outside the
capture, the revision receipt can still be verified and its original
stays unresolved. Channel acknowledgements and actual revision
delivery are recorded separately.

The deployed Alpaca preflight received a trade acknowledgement for
SPY and XLF at `02:54:54.065433 UTC` on December 5. The acknowledgement
omitted both revision channel fields. Its retained SHA-256 is
`4be8951ead25cdab69e7b9694ff2e0d41532ba01151bd6e6a5ab214f5ab2e3c2`.
The deployed CTA command also reproduced the December 4 archive audit.

Two local LaunchAgents are loaded for December 7–10. The delayed-SIP
probe starts at 4:18 p.m. Eastern and the CTA CXE collector checks
at 10:50 p.m. Eastern. Both jobs exited 0 when tested outside their
scheduled dates. The first market capture and retrospective comparison
remain pending.

The retrospective report counts CTA transmission-time rows in
`[4:04, 4:18)` and actual delayed-SIP receipts in `[4:19, 4:33]`,
Eastern. It lists each source separately by symbol and revision type,
including counts of ordinary trade messages received through the cutoff.
It compares each verified stream attempt independently. A CTA row shows
that the tape reported a revision in the window. Linking it to an
Alpaca message requires separate identity evidence.

On December 3 the CTA window contained two SPY cancellations and one
XLF cancellation. On December 4 it also contained one SPY correction.
Both sources are required for each dated comparison. No delayed-SIP
capture was available for either of those December 3–4 windows.

The loaded 10:50 p.m. job now runs the comparison after retrieving the
CTA file. The deployed audit reproduced the December 4 CTA counts and
reported the December 7 receipts as pending. The job's off-date guard
exited 0. The first scheduled comparison still awaits its sources.

```sh
uv run --no-sync python scripts/audit_delayed_sip_revision_coverage.py \
  --session 2026-12-07 --retain
```

### Trade subscription receipts

At 08:39 UTC on December 4, Alpaca's `v2/test` endpoint acknowledged
the `FAKEPACA` trade subscription and delivered one Tape A test trade.
The same credentials subscribed to SPY trades on `v2/delayed_sip`.
Neither acknowledgement reported subscribed correction or cancellation
channels. Sending these channels explicitly to each endpoint returned
400. Alpaca documents automatic subscription to both revision channels
when subscribing to trades, and lists delayed SIP as a 15-minute feed.
The observations establish delayed trade-subscription access and leave
revision delivery, coverage, and real-time SIP receipt timing unverified.
[Alpaca stock stream](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data),
[Alpaca WebSocket controls](https://docs.alpaca.markets/us/docs/streaming-market-data)

### One-session delayed capture

The deployed preflight subscribed to both SPY and XLF on the delayed
endpoint. A separate LaunchAgent is loaded for December 4 at 6:44 a.m.
Pacific, one minute before the expected delayed opening. It captures the
9:30 and 9:31 a.m. Eastern trade minutes through 9:47:45 a.m. Eastern and
uses the original local receipt time for each frame. The capture counts
trades by the 9:47 a.m. delayed cutoff and through the grace period. It
also records the actual trade, correction and cancellation messages
delivered during the connection. Alpaca describes this endpoint as 15
minutes delayed. [Alpaca feeds](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

The delayed connection overlaps today's separate full-opening IEX
probe. A bounded preflight at 14:11 UTC confirmed both subscriptions
under the deployed credentials. The IEX connection acknowledged bars,
updated bars and trading statuses. The delayed SIP connection
acknowledged both trade symbols. Both connections returned WebSocket
pongs while open together at 14:11:07.640 UTC. The preflight ended
before the scheduled runs. Its local receipt SHA-256 is
`60e20386a92b6ad61e67fa0cb98eb91f650390bc7e551cdcc709fe61e8cc1eef`.
[Alpaca connection limits](https://docs.alpaca.markets/us/docs/streaming-market-data)

The collector writes original frames and an independently checked
receipt to `data/quarantine/alpaca-delayed-sip-opening-trades/` in the
private deployment. Verification checks the archive hash, subscription
time and frame chronology. A capture that starts after the delayed
open, ends early, disconnects, or lacks opening trades for a symbol
has an explicit failure status. A verified capture establishes what this
connection received during the sampled window. At preflight the scheduled
job had zero runs. [Collector and archive verifier](../../scripts/probe_delayed_sip_trades.py)

### Comparison with the later historical response

A follow-up LaunchAgent loaded for December 4 at 6:55 a.m. Pacific. It
requires a verified delayed capture, then retrieves every historical SIP
trade page for the same two symbols and two exchange minutes. Each page
must have a recorded retrieval time after the capture deadline. The
comparison verifies and hashes the stream and REST archives separately.
The receipt includes both the 9:47 a.m. Eastern delayed cutoff and the
9:47:45 a.m. Eastern capture deadline. [Historical trades API](https://docs.alpaca.markets/us/reference/stocktrades-1),
[Comparison verifier](../../scripts/compare_delayed_sip_trades.py)

Within each symbol and checkpoint, the verifier joins on exchange and
trade ID. It counts exact matches, IDs seen on only one side, and
differences in timestamp, price, size or conditions for shared IDs. A
revision with unmatched original terms leaves that checkpoint unresolved.
The historical snapshot serves as a comparison source with its own
retrieval clock. The verifier keeps subsequent historical records out
of the earlier receipt-time view.

The deployed REST preflight fetched both pages of the December 3
window. All 7,935 SPY and 4,528 XLF records matched the previously
archived history by identity, timestamp, price, size and conditions.
A separate synthetic comparison showed that a correction after the
delayed cutoff can reconcile to history at the capture deadline while
the earlier view retains the original ID. At preflight, the December 4
comparison job had zero runs. [Comparison test](../../tests/test_delayed_sip_trade_comparison.py)

## Paired references with a confirmed auction

The paired calculation uses the auction receipt and the trade receipts
visible at the cutoff. It matches the Arca `O` trade by venue, original
event timestamp, price and shares. If the provider replaces the trade
ID, the calculation follows it back to the original ID. It recognizes
the auction once one trade identity matches, even if multiple versions
share the same terms. A `Q` price record supplies no trade volume. A
missing or ambiguous auction match leaves the auction-excluded reference
unresolved. [Historical auctions](https://docs.alpaca.markets/us/reference/stockauctions-1),
[Reference calculation](../../src/tradingbuddy/research/opening_vwap_references.py)

In the synthetic correction, the observed auction receipt matched the
original $100 print, and the corrected $98 version remained the same
trade for exclusion. The inclusive and exclusive references were $100
and $102. After the corrected print was cancelled, both references were
$102. A session with only the auction in eligible volume left the
exclusive VWAP undefined. [Paired-reference tests](../../tests/test_opening_vwap_references.py)

The six archived SPY and XLF symbol-sessions also produced both
references once their separate historical trade and auction receipts
were available. Excluding the confirmed auction increased the calculated
two-minute VWAP by 0.551 to 15.448 cents per share in this sample. This
is the arithmetic difference between references using the same archived
window. The historical archives still leave live auction-confirmation
timing unresolved. Reproduce from the retained raw archives with
`uv run --no-sync python scripts/audit_opening_auction_references.py`.
The `auction-references.json` SHA-256 is
`59a777ed953ebda4d328facd0168f1e28b25adb441767c4af0e4aca319a0695b`.

## Independent auction receipt timing

The December 4 observer requests the same first regular-session minute
of SIP auction records for SPY and XLF at three fixed times. Its cutoff
is the last time by which the complete response can provide evidence
for that observation. It records any HTTP refusal and preserves original
response bodies and local receipt times. The test uses market data
only. [Alpaca historical auctions](https://docs.alpaca.markets/us/reference/stockauctions-1),
[Receipt observer](../../scripts/observe_opening_auction_receipt.py)

| Request starts Eastern | Receipt cutoff Eastern | Question |
| --- | --- | --- |
| 9:31:40 a.m. | 9:32:00 a.m. | Can the auction be confirmed by the candidate's opening cutoff? |
| 9:46:05 a.m. | 9:46:50 a.m. | What arrives once the entire requested minute is over 15 minutes old? |
| 9:47:10 a.m. | 9:47:45 a.m. | What arrives during the delayed trade capture's grace period? |

The deployed request found one Arca `O` trade for each symbol in
the December 3 first-minute records. The verifier tests also showed
that a refused or late final page leaves the observation unavailable
at its cutoff. A separate LaunchAgent is loaded for December 4 at
6:31, 6:46 and 6:47 a.m. Pacific. It had run zero times at inspection.
Verification of the raw receipts is available with
`uv run --no-sync python scripts/observe_opening_auction_receipt.py --verify PATH`.
[Receipt verification tests](../../tests/test_opening_auction_receipt.py)

The December 4 request began at 14:31:40.102921 UTC and received
HTTP 403 at 14:31:40.382515 UTC. The 9:32 Eastern cutoff therefore
had no verified auction confirmation for either symbol from this
endpoint. The archived response SHA-256 is
`705d79d92c4c70d982e385eca822e5b6001ca285eb3ed63b34e3aa8d32b48fc9`.

The auction timeline uses the independent polls at their declared
checkpoints. It compares the auction's venue, original event timestamp,
price and shares with the original trade identity visible in the
delayed stream at 9:47 and 9:47:45 Eastern. The two source clocks and feed
identifiers are recorded separately. A later eligible correction can
change the printed terms while keeping the original identity. A
response arriving after its checkpoint leaves that checkpoint
unresolved. [Timeline verifier](../../scripts/audit_opening_auction_timeline.py)

The installed archive-only audit is scheduled at 9:50 a.m. Eastern.
A private reconstruction of the 9:32 cutoff confirmed the refused
auction request and left the two delayed checkpoints pending. Its
report SHA-256 is
`9c5082a970a49d8a472b027a819e30e01b2a612c27c606861de33766f6e27bb6`.

```sh
uv run --no-sync python scripts/audit_opening_auction_timeline.py \
  --session 2026-12-04 --retain
```

### December 4 delayed observations

The delayed SIP stream subscribed at 14:44:06.846284 UTC and finished
at 14:47:45.081782 UTC with a verified capture. It received 10,286 SPY
trades and 2,210 XLF trades in the two exchange minutes by the delayed
cutoff. One more SPY trade from the window arrived during the grace
period. The raw capture contained no correction or cancellation messages.
Its frame SHA-256 is
`f60a6f30f65dbeb7df87a261c3e6822117733a56956f35c15f94eec33f9024d9`.

The two delayed auction polls returned HTTP 200 at 14:46:06.534079
and 14:47:10.400126 UTC. Each contained one Arca opening print per
symbol. The identity replay matched both prints at both delayed
checkpoints. The independent auction confirmations arrived after
the first stream receipt of each matching print.

| ETF | Auction event UTC | Matching delayed trade received UTC |
| --- | --- | --- |
| SPY | 14:30:00.457414162 | 14:45:00.503649 |
| XLF | 14:30:00.012797534 | 14:45:00.118258 |

| Retained artifact | SHA-256 |
| --- | --- |
| Delayed stream manifest | `812fd959e40de9fd0e898cc971ff35f049eb97d70230eeae5ec698d27c78aaf6` |
| Auction poll after first minute delay | `fa2c8ce3fd7912c366634328033a7bd0da61412254399b86164a924858362775` |
| Auction poll after delayed cutoff | `50a743dfd1683e046e89bf68e606039360d6d9ed40622bf21759e49dfbcf3443` |

The scheduled 9:50 audit reproduced the refused early request and
the two matches at each delayed checkpoint. The checkout replay
matched the retained audit with SHA-256
`7783f76e331751274a72e37e8f4c938f8620deca720b3e5946c010a200a60d1d`.

The scheduled historical comparison received both SIP pages at
14:55:07.714650 and 14:55:08.462819 UTC. At the delayed cutoff, all
10,286 SPY and 2,210 XLF stream records matched history exactly. One
historical SPY trade was still absent from the stream view. Its exchange
timestamp was 14:31:59.986301388 UTC and its local receipt was
14:47:00.027641 UTC. By the capture deadline, all 10,287 SPY and 2,210
XLF records matched the two historical pages, with zero unmatched IDs
or shared IDs with changed terms. The checkout reproduced the
scheduled comparison from the retained bytes. [Comparison verifier](../../scripts/compare_delayed_sip_trades.py)

| Retained artifact | SHA-256 |
| --- | --- |
| Historical SIP receipt archive | `299fd90a756a1d0b9fb763392f4f87524ba9ab65457ce3037ca39b596ad2eb4a` |
| Historical comparison | `50536e3de7f6199ece5b72e88e7a78fe69fe05f20d5d5701a896a81cf2d83863` |

## Synthetic VWAP-recovery comparison

This rehearsal fixes both opening references over the first two
regular minutes. It compares them against the same two later,
consecutive completed minute closes. The opening references must be
visible by the first comparison minute's close, and both bar receipts
must be visible by the comparison cutoff. The crossing condition is a
first close strictly below the reference followed by a close at or above
it. [Comparison code](../../src/tradingbuddy/research/opening_reference_recovery.py)

| Synthetic closes | $100 auction-inclusive reference | $102 auction-excluded reference |
| --- | --- | --- |
| $99 then $100 | Crossed | Stayed below |
| $100 then $102 | Started at the reference | Crossed |

A confirmation arriving one microsecond after the reference freeze
left both arms unresolved. A late second-minute receipt left the
original comparison unavailable and admitted the bar at its receipt
time. Missing and zero-volume minutes also left the pair unavailable.
The rehearsal exercises the definition and clock with synthetic
observations. The eventual horizon, order rules and eligible session
sample still need a registered protocol. [Rehearsal tests](../../tests/test_opening_reference_recovery.py)

## Receipt coverage at two five-minute reference boundaries

The December 4 two-minute capture and auction timeline reproduced
from their original archives. They reach the 9:32 a.m. Eastern
event boundary on the delayed clock. The longer observer records
the same trade channel through the first ten regular minutes.
[Trade receipt observer](../../scripts/probe_delayed_sip_trades.py) · [Auction identity audit](../../scripts/audit_opening_auction_timeline.py)

| Exchange reference cutoff | Delayed receipt cutoff |
| --- | --- |
| 9:35 a.m. Eastern | 9:50 a.m. Eastern |
| 9:40 a.m. Eastern | 9:55 a.m. Eastern |

The observer counts trade messages from before each exchange
boundary that reached the collector by its delayed cutoff. It
reports minutes with no observed trade and compares the primary
auction identity against a separately received SIP auction
response. A synthetic XLF trade received one microsecond after the
9:50 cutoff left its minute absent in that view and appeared in
the 9:55 view. The separate two-minute archive stayed outside this
check.

The local jobs are loaded for December 7–10. The delayed trade
stream starts at 9:44 a.m. Eastern, the auction poll targets
9:46:05 a.m., and the archive audit runs at 10:05 a.m. A December 4
preflight acknowledged both trade symbols. It supplied no
correction or cancellation channel acknowledgement. Those messages
will be retained if delivered. The four sessions are pending.
This study measures receipt coverage on the delayed clock.
Real-time SIP receipt coverage remains open.
[Alpaca stock stream feed definition](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

### Completed closes on the delayed clock

The first ten trade minutes supply the two VWAP reference windows.
The second candidate close is at 9:45 a.m. Eastern, five minutes
after the trade-only capture's last exchange boundary. A separate
December 11 comparison will collect trades and initial minute bars
on one delayed SIP connection through 10:00:45 a.m. Eastern.

| Candidate candle, Eastern | Reference receipt cutoff | Nominal close receipt cutoff |
| --- | --- | --- |
| 9:35–9:40 a.m. | 9:50 a.m. | 9:55 a.m. |
| 9:40–9:45 a.m. | 9:55 a.m. | 10:00 a.m. |

The archive records whether every constituent minute had one usable
bar by the nominal close cutoff. It also records the first receipt
time by which all five minutes had appeared. In the synthetic replay,
both SPY candles lacked their last bar at cutoff and completed one
microsecond later. A repeated XLF bar left that candle unresolved at
cutoff. This audit measures input coverage. The eventual close
decision cutoff remains open.

In a December 4 regular-session preflight, the service acknowledged
both symbols on the trades and bars channels. One XLF bar arrived
11.829 ms after nominal delayed completion. The corresponding SPY
bar arrived 21.686 ms after. A separate connection check acknowledged
the IEX and delayed SIP subscriptions concurrently. The December 11
opening run is pending. [December 11 schedule](../../reports/v1-forward-observer-operations.md#december-11-delayed-vwap-close-receipts) · [Alpaca stream documentation](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

#### Rehearsing the reference and close cutoffs together

The delayed rehearsal keeps the 9:35 and 9:40 market boundaries
separate from the 9:50 and 9:55 reference receipt cutoffs. A trade
with a 9:35 event time and a receipt at 9:50 enters the second
reference only. An older trade received one nanosecond after 9:50
also enters the second reference only. A trade received after
9:55 stays outside both, even when it is visible by the final
close cutoff.

An independent SIP auction receipt confirms the identity of an
opening print already present in the delayed trade window. The
VWAP prices and weights come from the delayed stream. A receipt
that arrives after the first reference cutoff leaves that pair
unavailable. A synthetic five-minute close arriving one microsecond
after 10:00 likewise leaves the comparison unavailable at 10:00.
Replaying it at the actual receipt time admits the close and
retains the original references. The future collection measures
these inputs independently. [Delayed clock rehearsal](../../tests/test_vwap_recovery.py)

#### Building the completed candle from its minute receipts

The candle replay uses all five minutes from one instrument, feed
and session. Its open and close come from the first and last minutes.
The high and low are the extremes across the five minutes, and
volume is their sum. The aggregated candle retains its exchange
interval and becomes available at the last component receipt.
Missing, duplicate and zero-volume minutes leave the result
unavailable. A synthetic middle minute received one microsecond
after cutoff blocked the entire candle until its own receipt.
[Candle receipt tests](../../tests/test_candle_receipts.py)

A synthetic 15-minute capture with 300,000 trade messages and 30
minute bars verified and replayed in 2.864 seconds on the local
collection Mac. This timed the verifier and replay on a 42.16 MB
journal.

In the December 4 regular-session preflight, the 12:15–12:20
p.m. Eastern candle lacked its final minute at the nominal 12:35
receipt cutoff for both symbols. The delayed SIP replay completed
SPY 18.767 ms later and XLF 21.299 ms later. Replaying the saved
journal reproduced the same availability times and component
digests. The 10:07 a.m. December 11 replay is loaded and pending.
[December 11 replay schedule](../../reports/v1-forward-observer-operations.md#december-11-delayed-vwap-close-receipts)

#### Same-feed historical minute comparison

A later raw SIP historical request returned bars for the same
five minutes for both ETFs in the December 4 preflight. The open, high, low,
close, volume, trade count and VWAP matched each original
delayed SIP frame, 70 field comparisons in total. All ten
frames arrived after their own nominal delayed minute cutoff,
from 17.380 to 27.605 ms late. The last SPY and XLF frame times
were the five-minute candle availability times reported above.
[Alpaca delayed SIP stream](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data) · [Historical bars](https://docs.alpaca.markets/us/reference/stockbars) · [Same-feed audit](../../scripts/audit_delayed_sip_bar_versions.py)

The historical page arrived at 20:17:40.589656 UTC. Its values
agree with the captured first-published bars. The earlier
frame receipts establish when those bars became observable.
The minute audit retains duplicate, missing, and changed values
as separate outcomes. The preflight covered the initial bars
channel. An intermediate updated-bar record remains unobserved.

The private forward archive retains `historical-sip-bars.json`
and `sip-bar-comparison.json` alongside the original frames under
`data/quarantine/alpaca-delayed-sip-five-minute-preflight/20261204T172749609631Z/`.
The comparison SHA-256 is
`eeb55edf8c512e82402307931cb472b6dfdbf0b08502338c7c56b5b9ac58758f`.

The December 11 comparison is scheduled for 10:09 a.m. Eastern
after the delayed tape and candle replay. It covers the two
five-minute windows and is pending.
