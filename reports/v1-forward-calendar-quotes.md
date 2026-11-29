# Calendar-forward XLF quote archive

Register before the first completed November 30, 2026 session.
On every full session in the existing 126-session window, archive
XLF SIP quotes for 09:59–10:00 and the first five seconds after
10:02 and 15:55 ET. Use these windows on every eligible date
regardless of signals or historical outcomes. Skip shortened
sessions because the 15:55 reference is outside their trading
hours. Start collection at least 20 minutes after closing.

Preserve vendor timestamps and provenance alongside normalized
records. This is a collection-only job for later research. It does
not calculate strategy features or performance during the forward
window and does not change the registered models. Historical quote
event timestamps leave actual receipt and routing unmeasured.

## Deployment

The calendar currently contains 125 full sessions, for 375 planned
quote windows. The collection job runs daily at 2:30 p.m. Pacific
and on login as `org.tradingbuddy.forward-calendar-quotes`. Its
archive and `calendar-quotes.stdout.log` are under the private
TradingBuddy-forward deployment. On each run it verifies the
complete existing snapshots and recovers newly due or previously
incomplete quote requests.

A scratch check with November 25 historical provider data collected
and verified all three windows. The rerun reused all three without
rewriting any manifest. The scheduled job's pre-start invocation
reported zero due windows and exited 0. First forward-provider
collection remains pending. Both Ruff checks and all 88 repository
tests passed.

## Empty-response recovery

A synthetic provider returned an empty decision window on the first
due date. The collector preserved that response, acquired the entry
and exit windows, and reported the incomplete day. A retry replaced
only the missing usable decision window while preserving all earlier
manifests. The third invocation verified all three windows without
requesting new data. The fix is deployed and the pre-start job exited
cleanly again. Both Ruff checks and all 88 tests passed.

## Interrupted-page recovery

A scratch run injected a transport interruption after the first
entry-quote page using the real snapshot writer and verifier.
The decision window had already been verified, and the partial
entry request was marked incomplete. The next run fetched only
entry and exit, preserved the prior manifests byte for byte, and
verified one complete snapshot for each of the three roles.
A third run made no provider requests. This fixture used no
forward archive data.

## Read-only coverage check

From the private deployment, run
`.venv/bin/python scripts/collect_forward_quotes.py --check-only`.
It checks due windows and verifies stored snapshots, reports missing
roles, and does not initialize the provider client or create folders.
A scratch fixture returned 0/0 just before the first deadline and
failed with all three missing roles at the deadline. It verified
3/3 after fixture collection and rejected a damaged archived page.
The deployed pre-start check exited cleanly at 0/0. Both Ruff checks
and all 88 repository tests passed.

The existing 3:30 p.m. Pacific coverage job now also invokes the
read-only quote check. It reports both bar and quote totals and
returns a failure if either archive is incomplete. The combined
check named all five missing inputs at the first-session deadline in
an empty scratch archive. A pre-start launchd run reported 0/0 for
both collections and exited 0. The first real full-session check is
expected to report 2/2 bar snapshots and 3/3 quote windows.

## Post-window execution benchmark

After the final session closes plus 20 minutes, compare all full
sessions with paired quote and minute-bar endpoints. At delays of
250 ms and one second after the 10:02 and 15:55 ET marks, use the
first valid quote timestamp at or after the target and within 750 ms.
Reject ambiguous quotes. Compute midpoint change, the displayed ask
to bid result with sell fees, and results with 2 and 5 bps per side
added. Compare them with the same-time adverse minute-bar estimate
under the registered spread with 5 bps per side. Include all
eligible dates independent of signals. Report unmatched coverage and
retain input checksums. This is an execution benchmark without a
claim that fills were available.

The post-window benchmark is loaded as
`org.tradingbuddy.forward-quote-benchmark` at 3:45 p.m. Pacific
and on login. It waits for complete endpoint snapshots before
publishing `data/v1-forward-calendar-quote-benchmark/result.json`
inside the private deployment. A fixture verified the date
boundary, the exact quote selection at both delays, and
deterministic publication across 125 synthetic full sessions.
The deployed pre-window job exited cleanly in its waiting state.
Both Ruff checks and all 88 repository tests passed.

A second fixture exercised the endpoint readers and publication
end to end on November 25, using a real 390-minute XLF SIP bar
snapshot and both SIP quote windows. The displayed and stressed
numbers at both delays reconciled to the earlier independent
quote archive. Repeating the run produced a byte-identical
result. The fixture used a scratch archive and a substituted
calendar, leaving the real forward archive untouched.
