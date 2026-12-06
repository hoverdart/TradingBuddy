# C23. Revolving consumer credit and late-session XLF recovery

Does a contraction in revolving consumer credit add information to a
fixed XLF recovery setup late on G.19 release days? The filtered arm
would omit a long entry when the published annualized growth rate is
negative and below the prior-month rate shown in the same edition.
The comparator uses the same market setup and release dates. The market
cutoff, recovery rule, costs, and comparison period remain open. SPY
would provide separate market context. [Candidate ledger](../claims.yaml)

The hypothesis is that a contraction may make a late-session recovery
less durable when weaker borrowing reflects reduced demand. Household
paydowns or changes in loan supply could produce the same move with a
different implication. G.19 measures aggregate credit outstanding.
It excludes loans secured by real estate. Revolving credit includes
credit card loans and other revolving credit. XLF includes banks and
consumer finance companies alongside insurance, capital markets and
other financial services. The fund’s broader exposure limits any
inference about lender balance sheets from an aggregate G.19 figure.
[Federal Reserve methodology](https://www.federalreserve.gov/releases/g19/about.htm) · [State Street XLF mandate](https://www.ssga.com/us/en/intermediary/etfs/state-street-financial-select-sector-spdr-etf-xlf)

## Verify the first-published editions

All 11 dated G.19 editions released from January through November 2026
matched their monthly Federal Reserve calendars and dated PDFs. These
editions cover November 2025 through September 2026. The audit keeps the
seasonally adjusted, annualized revolving-credit growth and flow rows
separate. It compares the preliminary current month with the revised
prior month in the same release. The PDF’s printed Eastern release
clock, date, named period, and values corroborate the HTML. The
retrospective HTTP receipt times document when the archive was fetched.
The original release-day receipt times remain unknown.
[Federal Reserve release calendar](https://www.federalreserve.gov/data/releaseschedule.htm) · [G.19 release index](https://www.federalreserve.gov/releases/g19/default.htm)

The March HTML grouped January under 2025 and referenced a missing year
header. The April table displayed January under 2026, but its linked
header pointed to 2025. The PDFs place January under 2026 and supply
matching growth and flow values. The audit retains each HTML discrepancy.
[March HTML](https://www.federalreserve.gov/releases/g19/20260306/) · [March PDF](https://www.federalreserve.gov/releases/g19/20260306/g19.pdf) · [April HTML](https://www.federalreserve.gov/releases/g19/20260407/) · [April PDF](https://www.federalreserve.gov/releases/g19/20260407/g19.pdf)

The next edition changed six of the ten comparable published growth
rates and nine of the ten published dollar flows. January’s preliminary
annualized revolving growth was 4.3%, revised to 2.3% in the next
edition. Source revisions make the edition captured at the time material
to any future comparison. The flows are published at an annual rate
and exclude breaks due to methodology and data-source changes.
[January data edition](https://www.federalreserve.gov/releases/g19/20260306/) · [February data edition](https://www.federalreserve.gov/releases/g19/20260407/) · [G.19 footnotes](https://www.federalreserve.gov/releases/g19/20261106/#fn2a)

```sh
uv run python scripts/audit_g19_vintages.py \
  --archive data/quarantine/g19-vintages-20261205.Ga0vR8Jv
```

The report reproduced byte for byte. Its SHA-256 is
`b63dcd731f112dd4e0dee26507f8ca3f302aa231dd47430d2be0552a4317fbf7`.

## Capture the October report on December 7

The Fed lists Monday, December 7 at 3:00 p.m. Eastern (20:00 UTC).
The Mac is scheduled to request the dated HTML and PDF at 3:01 and
3:06 p.m. Eastern. Each attempt retains both responses, their local
arrival times and hashes, and any transport failure. A verified report
requires the October reference month, December 7 release date and
printed clock, and agreement across the two sources. Its separate
publication timestamp controls when the verified fields appear in
replay. [December Federal Reserve calendar](https://www.federalreserve.gov/newsevents/2026-december.htm)

The deployed preflight fetched the dated September edition from both
public endpoints and verified it. The observation became available at
`2026-12-05T23:58:54.910068+00:00` with SHA-256
`f8905da0af4344d239b92de0f04ba4ec2590d8635708173b4414231dbf04784f`.
Launchd showed both scheduled triggers and the worker exited cleanly
outside the capture window. Both October observations remain pending.
The strategy cutoff remains open.

```sh
uv run python scripts/observe_g19_release.py status
```

## Capture XLF and SPY through the regular close

The Mac will start one IEX connection on December 7 at 2:54 p.m.
Eastern. It will retain XLF and SPY quotes, original minute bars and
bar revisions from 2:55 p.m. through the 4:00 p.m. regular close.
The five minutes before the scheduled Fed release provide pre-release
coverage. The 45-second receipt allowance preserves late updates for
minutes that already ended. This is an IEX data-quality pilot, with
the eventual decision cutoff and closing execution assumptions still
open. [Fed release calendar](https://www.federalreserve.gov/data/releaseschedule.htm) · [NYSE trading hours](https://www.nyse.com/trade/hours-calendars) · [Alpaca IEX data and bar revisions](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

At 4:04 p.m. Eastern, a separate read-only job will check the saved
Fed and IEX evidence and retain a timestamped report. At each of the
65 minute closes it will list the verified G.19 receipts available by
that time, any disagreement between available copies, and quote and
completed-bar coverage. A simulated closing bar received one
microsecond after 4:00 appeared in the final capture and was absent
from the 4:00 reconstruction. A quote timestamped exactly at the
close stayed outside the final completed minute.

The deployed preflight received both XLF and SPY acknowledgements for
quotes, bars and bar revisions. The saved report became available at
`2026-12-06T00:04:45.695777+00:00` with SHA-256
`49a3aa6631ec43117446c5281395c1d5468e2714f1555672d8db013842d28f82`.
Launchd showed the capture and readout triggers, and both workers exited
cleanly when started outside their windows. The scheduled market tape
and readout remain pending.

```sh
uv run python scripts/observe_g19_market.py status
```
