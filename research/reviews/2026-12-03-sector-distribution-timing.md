# When sector distribution amounts become observable

The 2018 data pilot reconciled 32 distributions across three ex-date
clusters. The June 15 cluster has ten funds. September 21 and December 21
each have eleven. The issuer's current history supplies exact dates and
amounts. The vendor's processing dates identify a separate event from
dissemination. [2018 issuer reconciliation](2026-12-03-sector-data-pilot.md#observations)

The Select Sector SPDR Trust's September 2018 annual report documents
financial-period distributions. It aggregates them and rounds its
per-share financial highlights, so it does not supply individual exact
amounts and their original dissemination times. NYSE Group's historical
distribution product covers NYSE Arca and distinguishes declaration date,
announcement date, and ex-date. Its published delivery schedules and
historical file metadata would allow an assessor to use a documented
release as an availability bound for the matching record. The public
NYSE file samples reviewed cover later dates. Databento documents
corporate-action history starting in May 2018 with versions ordered by
the timestamp when the record changed. That timestamp describes the
Databento record and would need comparison with the original
announcement. The 32 original release times remain unverified.
[Trust annual report](https://www.sec.gov/Archives/edgar/data/1064641/000119312518342039/d623019dncsr.htm) · [NYSE product](https://beta.nyse.com/data-products/catalog/corporate-actions-for-nyse-group-listings) · [NYSE specification](https://beta.nyse.com/publicdocs/nyse/data/NYSE_CorporateActions_Client_Specification.v3.2a.pdf) · [NYSE samples](https://ftp.nyse.com/Corporate%20Actions%20Data%20Samples/CORPORATE%20ACTIONS%20OF%20NYSE%20GROUP%20LISTINGS/) · [Databento versions](https://databento.com/docs/datasets/corporate-actions) · [Databento record timestamp](https://databento.com/docs/schemas/corporate-actions)

## December observation

The State Street schedule published before this audit lists the eleven
pilot funds in the December 21, 2026 ex-date and December 23 payable-date
group. The same schedule shows a potential December 31 distribution. These
scheduled dates give us a chance to observe when exact amounts and
payable dates actually appear in the issuer's history.
[State Street distribution schedule, page 3](https://www.ssga.com/library-content/products/fund-data/etfs/us/distribution/SPDR_Dividend_Distribution_Schedule.pdf#page=3)

Collect one read-only issuer response per fund per exchange day from
December 4 through January 6 Eastern, with a baseline at the beginning of
that interval. Bind each response to its request and UTC receipt time.
The audit includes December ex-dates. Treat first observation as evidence
of visibility by that receipt time. A prior complete response gives the
previous observed state of the same interface. Keep changes and absences
without interpreting an absence as a cancellation. Exclude failed
responses from version selection. Use an explicit `as_of` timestamp to
avoid applying information collected after a past decision. This
observation stays separate from the registered market evaluations.

The baseline returned HTTP 200 for all eleven funds on December 3 at
10:20 p.m. Pacific, corresponding to December 4 Eastern. Each returned a
populated history with zero December ex-date records. The private
deployment independently reconstructed all eleven responses and loaded
22 exchange-day captures at 4:40 p.m. Pacific. The first scheduled
capture is pending. This baseline establishes what the issuer endpoint
returned at that time.

```sh
uv run --no-sync python scripts/observe_sector_distributions.py audit
uv run --no-sync python scripts/observe_sector_distributions.py audit --as-of 2026-12-04T06:21:00Z
uv run pytest tests/test_sector_distribution_observations.py tests/test_sector_data_pilot.py
```

The tests exercise revisions, temporarily unavailable responses, amounts
that disappear, checksum failures and time cutoffs. The full source
responses and their checksums remain in the private deployment.
