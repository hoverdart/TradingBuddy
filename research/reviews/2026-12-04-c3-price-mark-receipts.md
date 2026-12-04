# SPY price mark receipts for opening-to-late-day research

Gao, Han, Li and Zhou define the opening measure from the prior
session's close to 10:00 a.m. Eastern for SPY. The final half-hour
window runs from 3:30 p.m. through the market close. This audit
tracks the availability of candidate input marks for those clocks.
[Gao et al., Market intraday momentum](https://profiles.wustl.edu/en/publications/market-intraday-momentum/)

## December 4 receipt check

| Mark | Retained evidence |
| --- | --- |
| December 3 official SPY close | State Street's dated close was received at 2:26:20.433107 a.m. Eastern on December 4. |
| December 4 opening-end IEX minute bar | The SPY bar ended at 10:00 a.m. Eastern. Its receipt was 224.659 ms later. |
| December 4 opening-end IEX quote | A two-sided SPY snapshot was received at 9:59:58.433422 a.m. Eastern. |
| December 4 late-window IEX quote | Scheduled for the 3:30 p.m. Eastern cutoff. The before-cutoff audit showed it pending. |
| December 4 official SPY close | The issuer observer was scheduled for 6:25 p.m. Eastern. The before-close audit showed it pending. |

The issuer close selector uses the preceding exchange session and
only versions received by the opening checkpoint. The IEX bar
replay binds the original minute to its verified archive. The quote
snapshot preserves both the exchange event and the local HTTP
receipt. The sources retain their own labels and eligibility.
Corporate-action comparability and the eventual price-mark policy
remain open.

The 3:30 p.m. receipt collector starts at 3:29 p.m. Eastern on
December 4 and targets a request two seconds before cutoff. The
read-only audit reruns at 6:40 p.m., after the scheduled issuer
observation. [Issuer close receipts](2026-12-03-spy-issuer-availability.md) · [Opening and late-window audit](../../scripts/audit_c3_mark_receipts.py)

## Corporate-action evidence by the opening cutoff

The check looks for ex-dates and effective dates after the prior
session's close date and through the decision session. This includes
any intervening weekend or holiday. The vendor request uses 366
calendar days of processing-date history and includes incomplete
records. The replay checks the event dates in the response and
retains a separate count for undated records. A paginated snapshot
is visible only after its final page arrives. Alpaca documents that
corporate-action publication can be delayed. [Alpaca corporate-actions documentation](https://docs.alpaca.markets/us/reference/corporateactions-1)

On December 4, the State Street distribution response received at
2:29:19.576965 a.m. Eastern contained no matching December 4
record. The retained Alpaca response arrived at 12:57:30.000930
p.m. Eastern. Its four records supplied no December 4 ex-date or
effective date. The audit presents that response as later evidence.
The price-normalization policy remains open.

A December 7–11 observer is loaded to request both sources at
9:56 a.m. Eastern. A synthetic two-page response completed one
microsecond after the cutoff and stayed outside the original view.
[Receipt tests](../../tests/test_c3_mark_receipts.py)

## Trade count at the opening cutoff

The paper screened historical SPY sessions using the full-day TAQ
trade count, with a minimum of 500. The receipt audit measures the
trade counts reported in IEX's first 30 minute bars at the time
those bars became visible. The research protocol still needs a
prospective eligibility definition. [Gao et al., Market Intraday Momentum](https://www.sciencedirect.com/science/article/pii/S0304405X18301351) · [Alpaca minute-bar schema](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

| December 4 SPY opening evidence | Minutes with a reported count | Trades reported in those minutes |
| --- | ---: | ---: |
| 10:00:00 a.m. Eastern | 29 of 30 | 2,182 |
| 10:00:45 a.m. capture deadline | 30 of 30 | 2,210 |

The stream carried no SPY bar updates in this capture. A synthetic
update that reduced a minute's count changed the later revised
subtotal. The original cutoff kept its first-published count.
An invalid count in a later update flagged that minute in the later
view. [Count receipt tests](../../tests/test_c3_mark_receipts.py)
