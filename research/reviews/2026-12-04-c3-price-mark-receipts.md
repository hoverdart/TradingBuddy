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
