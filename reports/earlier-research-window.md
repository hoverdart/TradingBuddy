# Earlier XLF and SPY research window

The collection interval is the two-year calendar window immediately before
the existing exploration interval, from September 30, 2022 through September
29, 2024 inclusive. Requests use the first and last exchange sessions in the
interval. The period is calendar-selected independently of returns.

Collect the same raw SIP one-minute series for XLF and SPY. Verify the
archives and record regular-session coverage. This collection is designated
for research expansion and remains quarantined until a specific use is
registered. Previously reserved windows are outside the collection scope.

## Coverage

The fetch ran against historical SIP and both snapshot archives verified.
The window contains 501 sessions, September 30, 2022 through September
27, 2024. Each symbol contains 194,666 of 194,670 expected regular-session
minutes. Both report four missing minutes on June 5, 2023. The matching
date alone does not establish a cause. Any later test must apply its
declared missing-data rule without filling those gaps.

The local manifest is
`data/quarantine/earlier-research-20220930-20240929/reservation.json`.
No strategy or performance computation was run on the earlier bars.
