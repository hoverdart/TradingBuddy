# C24. Wholesale inventory revisions, sales and XLI recovery

Does an upward revision to the wholesale inventory level, together with
falling wholesale sales, help filter a fixed XLI recovery after the
full Census release? The filtered arm would omit a long entry in that
case. The comparator would use the same market setup on the same eligible
release days. The recovery rule, input cutoff, costs and study dates
remain open. SPY would provide separate market context. [Candidate ledger](../claims.yaml)

The advance report supplies the first wholesale inventory estimate. The
full Monthly Wholesale Trade report supplies the revised inventory level
and the current monthly sales estimate. The figures are seasonally
adjusted and nominal, and cover merchant wholesalers excluding
manufacturers’ sales branches and offices. A higher estimate may reflect
planned stockbuilding, prices, or stock accumulating as sales slow.
XLI includes distributors, transport and machinery firms across a broader
industrials portfolio. Its mandate gives the candidate an economic link
to wholesale activity, with exposure well beyond the survey population.
[Census wholesale methodology](https://www.census.gov/wholesale/www/how_surveys_are_collected/monthly_methodology.html) · [State Street XLI mandate](https://www.ssga.com/us/en/individual/etfs/state-street-industrial-select-sector-spdr-etf-xli)

## Compare the published editions

The audit matched seven advance and full reports for March through
September 2026. Census suspended the January and February advance
releases during its return to a normal schedule after a funding lapse.
Both full editions verified for those months, with their advance side
recorded as suspended. The audit matched each dated PDF to the Census
release calendar and used the adjusted total row in each table. It
verified the rounded dollar levels against the cover headlines. The
September full PDF was a rolling snapshot, corroborated by the dated
current Census HTML release and its PDF link.
[Census calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html) · [Advance archive and suspension notice](https://www.census.gov/econ/indicators/historical_data.html) · [Full archive](https://www.census.gov/wholesale/data/historical_releases.html)

All seven full reports changed the inventory level and six changed
the published monthly growth rate. For March the full report raised
the current inventory estimate by $75 million and raised the prior
month’s level by $142 million. The published monthly growth rate fell
from 1.4% to 1.3%. The level revision and the growth revision therefore
carry different information. Census published its annual wholesale
benchmark revision on October 26. The August pair was published before
that revision and the September pair after it. None of the verified
pairs straddles the benchmark date. Original release-day receipt times
remain unknown for the retrospective sample.
[March advance PDF](https://www.census.gov/econ/indicators/2026/advance_report2603.pdf) · [March full PDF](https://www2.census.gov/wholesale/pdf/mwts/historic/mwts_202603.pdf) · [September benchmark notice](https://www.census.gov/wholesale/pdf/mwts/currentwhl.pdf#page=1)

```sh
uv run python scripts/audit_wholesale_vintages.py \
  --archive data/quarantine/mwts-pairs-20261205.wAIAMJUg
```

The audit reproduced byte for byte with SHA-256
`52bcd26dee4d438cf11644899e013df23c1fe840aff83b0a3a2f025819df31d0`.

## Preserve the October advance baseline

Census scheduled the October full report for December 9 at 10:00 a.m.
Eastern. The November 27 advance report provides a seasonally adjusted
October inventory level of $1,023,358 million. The Mac’s private
forward archive holds the original HTTP response, archive index,
calendar and a verified baseline receipt. That receipt became available
at `2026-12-06T00:18:35.665898+00:00`, ahead of the scheduled full release.
Its SHA-256 is
`30a8e902ee7064012101d20d7af65fb55650233ff9a2428296914eb712b76ccc`.
The full report and matched XLI inputs remain pending.
[October advance PDF](https://www.census.gov/econ/indicators/2026/advance_report2610.pdf) · [Wholesale release schedule](https://www.census.gov/wholesale/release_schedule.html)

## Observe the December 9 release

The Mac's forward runtime is scheduled to request the current Census
HTML and PDF at 10:01 and 10:06 a.m. Eastern (15:01 and 15:06 UTC).
Each poll retains both raw receipts with their request and receipt
times. Verification checks the October edition, the printed release
clock, the HTML's PDF link and the adjusted sales and inventory
headlines against the PDF table. A stale edition or a late response
remains in the archive and cannot supply a revision.

The baseline is rebuilt from the checksum-bound calendar, advance
archive index and October advance PDF. The inventory revision is
visible only after the verified full report is published locally. The
readout records the dollar-level revision, the prior-month adjustment
and the change in published monthly growth separately. If both polls
verify, it shows whether they agree at each minute cutoff.

The IEX subscription starts at 10:02 a.m. Eastern, with planned XLI and
SPY coverage from 10:03 through 10:25 and 45 seconds to receive the final
bars. The existing opening stream runs through 10:00:45 and the next
scheduled IEX connection launches at 10:28. This window covers the
post-release period beginning at 10:03. A 10:27 readout reconstructs
the availability of quotes, completed bars and the verified Census pair
at each minute cutoff. [Alpaca WebSocket connection limits](https://docs.alpaca.markets/us/docs/streaming-market-data#connection)

The publisher preflight verified the September control (CB26-168) against
both Census endpoints and rebuilt the staged October advance (CB26-195).
Alpaca acknowledged quotes, bars and updated bars for both symbols.
All three scheduled jobs returned the expected outside-window status
on a rehearsal launch. December 9 receipts remain pending.

```sh
uv run python scripts/observe_wholesale_release.py status
uv run python scripts/observe_wholesale_market.py status
```

## Sample quotes around 10:00 a.m.

A separate job makes six IEX latest-quote requests for XLI and SPY in
the same batch. It launches at 9:59 a.m. Eastern and targets 9:59:50,
10:00:05, 10:00:30, 10:01:00, 10:02:00 and 10:02:50. Each request has
a five-second receipt window. These point samples supplement the
10:03 streaming coverage and cannot reconstruct the tape between
requests. They use HTTPS without opening a second streaming connection.
[Alpaca latest quotes endpoint](https://docs.alpaca.markets/us/reference/stocklatestquotes-1)

The private archive records the original body and the exchange,
request, receipt and local publication times. The coverage check treats
crossed or one-sided quotes as unusable and identifies missing, stale,
future-dated and late evidence. The existing two-second age check
measures exchange time against receipt of the HTTP response. Each
on-time decoded response lists the Census polls whose paired editions
were locally available by the time the sample was published.

The after-hours preflight returned HTTP 200 with both requested symbols.
XLI's last quote was stale and SPY's quote was unusable. The scheduled
job returned the expected outside-window status when rehearsed. The six
live receipts are still due December 9.

```sh
uv run python scripts/observe_wholesale_quote_snapshots.py status
```
