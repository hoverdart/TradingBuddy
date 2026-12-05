# C22. Advance retail sales and XLY opening recovery

Does an advance estimate of positive, accelerating retail and food
services sales excluding motor vehicle and parts dealers add information
to a fixed XLY opening recovery setup? The proposed condition compares
the current monthly change with zero and with the preliminary prior-month
change printed in the same edition. Both arms would use the same release
dates, source requirement, opening setup and observation clock. One arm
would apply the sales condition. SPY would supply separate market context.
The opening rule, execution assumptions and study dates remain open.
[Candidate ledger](../claims.yaml)

The Census figures are seasonally adjusted nominal sales estimates.
They cover firms with paid employees under the post-April 2025 survey
definition. Positive growth can reflect prices as well as volumes. The
fund was chosen for its consumer discretionary mandate, which includes
retailers, automobiles and several other industries. The Census aggregate
covers a different set of firms. A comparison with market expectations
would require a timestamped forecast of the release.
[Census methodology](https://www.census.gov/retail/marts/how_surveys_are_collected.html) · [State Street XLY fund description](https://www.ssga.com/us/en/individual/etfs/state-street-consumer-discretionary-select-sector-spdr-etf-xly)

## Check the values printed in each edition

The audit uses the Census release calendar and the archived PDFs for
every data month from January through September 2026. It checks each
PDF's period and Eastern release clock and retains its report number.
Table 2 supplies the current and prior month-over-month changes. The audit checks the
year-over-year comparison columns before extracting the monthly values,
then verifies the headline monthly change against the cover. It keeps
the ex-auto row separate from the headline, the ex-gas row and the row
that excludes both vehicles and gas.
[Census calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html) · [Historical advance releases](https://www.census.gov/retail/marts/historic_releases.html)

All nine dated editions verified. October was available through the
rolling sales page and PDF. The retained copy matched the October
data period, November 17 release label and headline on the sales
page. Among the nine adjacent month pairs, four later editions printed
a different prior-month ex-auto change. For example, October's edition
put September at +1.1% after the September edition had reported +0.9%.
June's headline was +0.2%, while the ex-auto row was −0.2%.
[June edition](https://www2.census.gov/retail/releases/historical/marts/adv2606.pdf) · [September edition](https://www2.census.gov/retail/releases/historical/marts/adv2609.pdf) · [Census rolling sales page](https://www.census.gov/retail/sales.html)

An annual revision landed between the August and September data
editions. The September PDF identifies the September 28 revision and
reports changes based on the revised series. Pairing a new estimate
with a stale prior-month value would cross those vintages. The audit
keeps each edition's numbers and retains revisions as separate records.
The original delivery time for every retrospective edition remains
unknown. The local HTTP receipts were collected December 5 and do not
establish intraday availability on the original release dates.
[Annual revision notice](https://www.census.gov/retail/mrts/historic_releases.html)

The calendar lists November data for December 16 at 8:30 a.m. Eastern.
Census has inventories and sales at 10:00 a.m. that morning, and BLS
has employer compensation costs at the same 10:00 a.m. mark. A later
opening study will need to account for these overlapping release-day
events. The next edition's local receipt and the XLY market inputs
remain unverified.
[Census release calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html) · [BLS December calendar](https://www.bls.gov/schedule/2026/12_sched_list.htm)

```sh
uv run python scripts/audit_marts_vintages.py \
  --archive data/quarantine/census-marts-20261205.m0NCBy
```

The private `census-marts-20261205.m0NCBy/verified.json` report reproduced
byte for byte. A fresh capture agreed on all ten PDF body hashes. The
verified report has SHA-256
`c9701c40f3f26a0cf1523868e4a40a6e0e7fc0034f92f54dcf0ff3f6e8e591e8`.
