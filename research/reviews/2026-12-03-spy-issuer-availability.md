# Measuring when SPY issuer prices and distributions are visible

State Street's SPY page names NYSE Arca as the primary listing exchange. The
`Fund Market Price` section has its own date and identifies `Closing Price`
as the exchange's official close. The same section displays a bid/ask
midpoint, and the NAV appears separately. Use the dated close row for this
observation. [State Street SPY fund page](https://www.ssga.com/us/en/individual/etfs/state-street-spdr-sp-500-etf-trust-spy)

The first direct response, received at `2026-12-04T07:26:20.433107Z`,
contained the December 3 official close. That puts the price in the local
archive before the next 9:32 a.m. Eastern cutoff. The same overnight run
successfully retrieved the SPY distribution history, which contained zero
December records. State Street's U.S. calendar lists December 18 as the
regular December ex-date and December 31 as a potential excise distribution.
Both entries list January 29, 2027 as the payable date. The calendar can be
visible before either amount, and the potential entry is conditional.
[State Street U.S. distribution calendar, page 3](https://www.ssga.com/library-content/products/fund-data/etfs/us/distribution/SPDR_Dividend_Distribution_Schedule.pdf#page=3)

## Collection and cutoff checks

| Observation | Scheduled local time, Eastern | Window |
|---|---|---|
| Official close before the next open | 9:28 a.m. | Each trading session from December 4 to February 1, 39 requests scheduled |
| Official close after the current close | 6:25 p.m. | Each trading session from December 4 to January 29, 38 requests scheduled |
| December distribution history | 7:40 p.m., plus 9:28 a.m. on December 18 and 31 | December 4 through January 6, 24 requests scheduled |

Every sample retains the response body, its hash, the request time and the
actual UTC receipt time. The exchange calendar determines the Eastern session
labels. The close audit tags each observed price version with its first local
receipt. The distribution audit preserves prior snapshots and later changes,
including the disappearance of a present record. The sampling interval leaves
first publisher availability between responses unresolved. The distribution
payable date is an issuer field. A broker cash receipt would require separate
account evidence.

The cutoffs are diagnostics. The close check measures availability by
9:32 a.m. Eastern on the next trading session and again by February 1 at
9:32 a.m. Eastern for the full January window. The latter needs the
December 31 close and all nineteen January closes. A close can miss its next
open and still be visible when the monthly window closes. The two distribution
checks use 9:32 a.m. Eastern on their respective calendar dates. A missing
conditional amount records the absence of an observed publication by that
cutoff. Confirming that no excise distribution occurred requires separate
issuer evidence. The 9:32 time follows the earlier coverage grid and leaves
the strategy's execution policy unresolved.

```bash
uv run --no-sync python scripts/check_spy_issuer_availability.py
uv run --no-sync python scripts/observe_sector_closes.py audit --cohort spy
uv run --no-sync python scripts/observe_sector_distributions.py audit --cohort spy
```

Each command accepts an `--as-of` UTC cutoff. The SPY sources use separate
quarantine archives. The local LaunchAgents are
`org.tradingbuddy.spy-closes-before-open-202612`,
`org.tradingbuddy.spy-closes-after-close-202612`, and
`org.tradingbuddy.spy-distributions-202612`. Manual LaunchAgent triggers
repeated the pre-open close and distribution observations. The after-close
agent reported that its window had yet to open. January formation coverage
and historical official-close provenance remain open.
[Historical SPY SIP coverage](2026-12-03-spy-volatility-inputs.md)

## December distribution receipts at the ex-date cutoffs

For each December ex-date, the issuer audit shows the last successful
response visible at the earlier of the query time and the 9:32 a.m. Eastern
cutoff. It distinguishes a response listing the distribution, a response
with no matching entry, and an archive with no successful response yet.
The result identifies both the latest response and the receipt that first
showed the selected change. Each carries hashes for the body and its archive
receipt. An unchanged response can confirm what the endpoint listed at a
later observation time. Cash availability still depends on an observed
broker credit, and an empty endpoint response leaves the conditional
distribution unresolved.

At `2026-12-05T05:28:22.191145Z`, three successful responses were in the
archive. The latest arrived at `2026-12-05T00:40:05.762813Z` and listed
neither December date. Both cutoffs were still pending. The exact archived
response reproduced both hashes. At one microsecond before that receipt,
the audit still pointed to the `2026-12-04T07:29:19.576965Z` response.
A fixture put the regular amount at its cutoff and a withdrawal one
microsecond later. The amount stayed in the opening snapshot. A conditional
amount received one minute after its cutoff stayed outside that snapshot.
[Cutoff fixtures](../../tests/test_spy_issuer_availability.py)

## Official close and EFFR at the same cutoff

The combined check joins the issuer and EFFR archives on the same
9:32 a.m. Eastern cutoffs. Its daily view requires the previous trading
session's official close. The February 1 view requires all twenty
closes for January formation, including December 31. Both views report
the newest effective EFFR date received by the cutoff, its reported
rate and revision indicator, its age, and the number of same-day
responses. The selected EFFR version includes hashes of its response
body and archived receipt. A future cutoff stays pending. The diagnostic
records source availability. Rate freshness for an eventual rule and
the account's actual cash terms remain unresolved.
[Combined coverage check](../../scripts/check_spy_monthly_inputs.py) · [EFFR receipt audit](2026-12-03-spy-cash-rate-coverage.md#timestamped-new-york-fed-observations)

On December 4, the cutoff was `14:32:00Z`. The archive had the December 3
SPY close at `07:26:20.433107Z` and the December 3 EFFR observation at
`14:27:04.411232Z`. One microsecond before the newer EFFR receipt, the
same command showed December 2 as the newest effective date. Four
successful EFFR responses were visible at the opening cutoff. The
December 7 opening and February 1 formation checks were pending as of
the audit below. The selected EFFR version's two hashes and local
receipt time matched the original response in the deployed archive.
A fixture with a same-day revision after the opening preserved the
original opening observation and its receipt hash.

```sh
uv run --no-sync python scripts/check_spy_monthly_inputs.py \
  --as-of 2026-12-05T04:46:00Z
```

## Close versions at the daily and formation cutoffs

The daily diagnostic now records the first receipt for the session and
the latest price version eligible at its next-open cutoff. The January
formation diagnostic lists the selected version for each required
session alongside the count and missing dates. Each selected version
carries its `available_at_utc`, HTTP response body hash and archived
receipt hash. Before a cutoff, the selection uses the current evidence
clock. After the cutoff, only revisions received by the cutoff can
enter that snapshot.

The boundary fixture lets the December 31 close miss its next-open
cutoff and enter the February 1 formation window. A different close
received a revision exactly at the formation cutoff. That revision
entered the formation snapshot, and another revision one microsecond
later stayed outside it. The intervening next-open snapshot kept the
earlier version. [Cutoff fixtures](../../tests/test_spy_issuer_availability.py)

Against the deployed archive, the December 3 close entered the December 4
diagnostic at `07:26:20.433107Z`. The audit one microsecond earlier had
no selected close. At the opening cutoff and in the later audit, both
hashes still matched the original archived response. The February 1
formation cutoff remains pending. The research still needs a close
definition and calibration rules before registration.

### Successful responses that still show an earlier close

The daily audit now reports the latest successful response received
between the target session's close and the next opening cutoff. The
report records the session date shown by that response and both hashes,
even if the price and date repeat a previously archived observation.
The response status distinguishes a missing successful response from a
successful response showing another session. The selected close still
requires an exact session match and a receipt by the cutoff.

The December 4 after-close run recorded a connection error. A manual
retry at `2026-12-05T06:26:26.859947Z` received HTTP 200 from State
Street, with the December 3 close still on the page. A replay one
microsecond before the retry retained the earlier `03:59:02.058973Z`
response, which also showed December 3. At the exact retry time the
audit selected the newer receipt. The December 4 close was still
unresolved ahead of the December 7 opening at `14:32:00Z`.
[State Street SPY fund page](https://www.ssga.com/us/en/individual/etfs/state-street-spdr-sp-500-etf-trust-spy)

The December 5 response body SHA-256 is
`538f31623f49330149ca6eebc4c39c7703a6902bae57d19dcb5d15bc253c5831`.
The archived receipt SHA-256 is
`f32e70516b0e8c0a605972f898d28dd6553a428ae35f99bd8d34002559a35866`.

A second manual sample at `2026-12-05T10:45:50.919500Z` returned HTTP
200 and again showed the December 3 close. At one microsecond before
that receipt, the cutoff audit still selected the 06:26 UTC response.
At the exact receipt time it selected the new response, with the
December 4 close still unobserved and the December 7 opening cutoff
still pending. The new receipt SHA-256 is
`ed0c614b47a97015aaab0171de37022820735da4bc1f9db8194d45de8cdc438f`.
The response body SHA-256 is
`5394bdfd815e61ed14e7cc12dceab7cd0598f4df180e8eaeef82281ab65704e5`.
