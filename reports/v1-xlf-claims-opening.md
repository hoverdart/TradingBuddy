# XLF opening continuation after weekly jobless claims

This Phase 2 replay tests whether XLF and SPY rising from their regular
opens by 10:00 ET predicts executable XLF continuation on weekly claims
release sessions. Use the published DOL release calendar, including shifted
release dates and excluding weeks with no archived release. Freeze the
CPI experiment's signal, one-share 10:02–10:30 entry model, original cap,
15:55 exit and costs. Match controls to aligned nonrelease sessions in the
same ISO week. This controls for week-level conditions while leaving
weekday effects unresolved. Count missed entries as zero.

Use the existing earlier, exploration, and validation windows. Require
positive matched net and a lead over controls in exploration and
validation to merit further evaluation. The earlier window is descriptive.

[DOL weekly claims archive](https://oui.doleta.gov/unemploy/claims_arch.asp)

## Results

| Window | Release sessions | Aligned | Matched | Fills | Net after costs | Matched control expected net |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Earlier | 104 | 35 | 28 | 27 | +$0.75 | −$1.92 |
| Exploration | 63 | 19 | 15 | 13 | −$2.90 | −$1.45 |
| Validation | 17 | 8 | 8 | 8 | −$0.66 | −$0.64 |

Full-session duration is required for the signal. The release-session
column counts all exchange sessions with an archived release, including
short sessions. Net and control totals cover matched opportunities only.
The rule lost money and trailed the same-week control in both required
windows. It does not advance to forward evaluation.

## Single-week sensitivity

Drop each matched ISO week in turn, including every release and its
control contribution from that week. Keep the original replay fixed.

| Window | Matched weeks | Net range after dropping one week | Lead over controls range | Omissions meeting both criteria |
| --- | ---: | ---: | ---: | ---: |
| Earlier | 28 | -0.68 to +1.53 | +1.10 to +3.60 | 27/28 |
| Exploration | 15 | -3.48 to -1.83 | -2.20 to -0.36 | 0/15 |
| Validation | 8 | -1.10 to -0.15 | -0.51 to +0.75 | 0/8 |

## Execution attribution protocol

Keep the simulator and matched sample fixed. For filled event and
control signals, decompose net into the 10:00-to-15:55 close move,
the effect of the entry cap and exit low, and spread, slippage and
fees. Assign zero to missed entries and weight controls as in the
original replay.

| Window | Group | Decision-to-exit gross | Cap and exit low | Spread, slippage, fees | Net |
| --- | --- | ---: | ---: | ---: | ---: |
| Earlier | Release | +2.9473 | −1.0722 | −1.1218 | +0.7533 |
| Earlier | Control | +0.3747 | −1.1768 | −1.1132 | −1.9153 |
| Exploration | Release | −1.4800 | −0.7648 | −0.6531 | −2.8979 |
| Exploration | Control | +0.2396 | −0.9305 | −0.7570 | −1.4478 |
| Validation | Release | +0.2551 | −0.5101 | −0.4022 | −0.6572 |
| Validation | Control | +0.1983 | −0.4332 | −0.4019 | −0.6368 |

Amounts are dollars summed across matched one-share opportunities.
Exploration lost money at the decision and exit closes. Validation had a
small gross lead over controls, which the cap and exit price adjustment
erased before spread, slippage, and fees.

## Weekday sensitivity protocol

Keep the trading rule fixed. Replace the same-week controls with aligned
nonrelease sessions of the same weekday and calendar quarter. Report
coverage and the release and control totals on the resulting matched
subset. This descriptive check can identify what remains comparable
after requiring the same weekday.

| Window | Aligned releases | Same-weekday matches | Release net | Control net |
| --- | ---: | ---: | ---: | ---: |
| Earlier | 35 | 1 | −$0.03 | −$0.17 |
| Exploration | 19 | 3 | −$1.91 | −$0.44 |
| Validation | 8 | 0 | — | — |

Weekday matching leaves three exploration opportunities and no validation
comparison. The matched exploration subset still trails controls, but
the scarcity of comparable sessions leaves the weekday explanation open.

## Noon exit protocol

Test whether continuation after the opening signal dissipates before the
afternoon. Keep the original release dates, signal, entry window, fill
model, and same-week controls. Exit at the low of the completed 12:00 ET
bar with the existing cost model. Require positive matched net and a
lead over controls in both exploration and validation to consider
prospective testing. These historical windows have already been reviewed.

| Window | Fills | Noon net | Noon control expected net | 15:55 net |
| --- | ---: | ---: | ---: | ---: |
| Earlier | 27 | −$0.75 | −$1.69 | +$0.75 |
| Exploration | 13 | −$1.58 | −$1.96 | −$2.90 |
| Validation | 8 | −$1.33 | −$1.27 | −$0.66 |

The matched event dates, control counts, and fill flags agreed with
the original replay. The noon exit improved the exploration net but
worsened validation and failed the promotion criteria.

## Claims direction protocol

Test the hypothesis that declining initial claims support continuation
after a positive opening in XLF and SPY. Keep the original execution
and same-week controls. Restrict release opportunities to reports that
explicitly state a decrease in advance seasonally adjusted initial
claims versus the prior week. Use the vintage PDF rather than revised
series values. This tests a week-over-week change. A surprise relative
to market expectations would require separate point-in-time data.
Require positive net and a lead over controls in both required windows.

| Window | Matched releases | Declining claims | Fills | Net after costs | Matched control expected net |
| --- | ---: | ---: | ---: | ---: | ---: |
| Earlier | 28 | 14 | 13 | +0.18 | -1.36 |
| Exploration | 15 | 9 | 8 | -2.88 | -1.27 |
| Validation | 8 | 4 | 4 | +0.10 | -0.72 |

## Prior published average protocol

Keep the original entries, exit, and matched controls. Restrict release
signals to initial claims strictly below the four-week average printed
in the previous archived release. Require the previous release to be
exactly seven calendar days earlier so the reference has a consistent
age. This comparison uses a previously published benchmark and does
not estimate market consensus. Use the same two-window gate.

| Window | Comparable releases | Below prior average | Fills | Net after costs | Control expected net |
| --- | ---: | ---: | ---: | ---: | ---: |
| Earlier | 27 | 15 | 14 | +$0.07 | −$1.68 |
| Exploration | 11 | 6 | 5 | −$1.21 | −$0.78 |
| Validation | 8 | 5 | 5 | −$0.78 | −$0.02 |

Five matched releases lacked an archived comparison exactly seven days
earlier. The filter failed both parts of the gate in both required
windows.

## Market-up, XLF-down reversal protocol

Test a cross-market disagreement on claims days. At 10:00 ET require
SPY above its regular open and XLF strictly below its own open. The
hypothesis is that the sector catches up to the broader market over
the rest of the session. Apply the same condition to nonrelease
controls. Keep the trading window, cap, one-share cost model, same-week
matching, and 15:55 exit fixed. Require positive net and a lead over
controls in exploration and validation. Both windows have been used
in prior research, so a pass would warrant separate forward evaluation.

| Window | Aligned release signals | Matched | Fills | Net after costs | Control expected net |
| --- | ---: | ---: | ---: | ---: | ---: |
| Earlier | 18 | 8 | 8 | −$0.49 | −$0.78 |
| Exploration | 7 | 5 | 4 | −$0.83 | −$0.52 |
| Validation | 1 | 0 | 0 | — | — |

The exploration sample lost money and trailed the matched controls.
The single validation signal lacked an eligible control. The rule
failed the promotion gate.

## Overnight gap continuation protocol

The claims release is published before the open. Test the regular
opening gap as the initial market reaction. Require XLF and SPY to
open strictly above their respective previous regular session closes.
Apply the same filter to nonrelease controls. Evaluate at 10:00 with
the existing cap, one-share entry window, 15:55 exit, costs, and
matching scheme. Retain the existing two-window promotion gate.
Use the preceding exchange session and skip comparisons where its
closing bar is unavailable. Never substitute another close.

| Window | Gap signals | Matched | Fills | Net after costs | Control expected net |
| --- | ---: | ---: | ---: | ---: | ---: |
| Earlier | 52 | 41 | 40 | −$3.45 | −$3.13 |
| Exploration | 29 | 26 | 25 | −$5.06 | −$3.27 |
| Validation | 3 | 2 | 2 | −$1.45 | −$0.16 |

The gap rule yielded more exploration fills than the original
first-half-hour rule. It lost money and trailed its controls in all
three windows.
