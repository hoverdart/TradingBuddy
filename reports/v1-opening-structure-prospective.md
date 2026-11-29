# Frozen XLF model prospective observation

Registered November 28, 2026. Start on November 30, the next scheduled
exchange session, and use the first 126 exchange sessions from that date.
Freeze the fitted opening-structure model, same portfolio runner, sizing,
cap, exit, spread and costs. Initial equity is $1,000 per arm. Use the
November 27 close only as prior-session feature context. Never fit or adjust
parameters inside this window.

Compare the model with cash and always-attempt. Review numerically only
after the scheduled window ends. Require at least 20 closed model trades,
positive net, a per-closed-trade advantage over the always-attempt control,
and no terminal halt or unresolved position. A shorter or sparse window
is inconclusive unless the model fails a risk criterion. The sample
minimum is an operational evidence floor, not a significance claim.

Collect historical SIP after the session closes with a 20-minute
buffer. This is calendar-forward, frozen-rule replay. It does not
measure live decision time, quote receipt or routing. The original
holdout is outside scope. Session observations and replay artifacts remain
local under `data/v1-opening-structure-prospective/` and its quarantine
collection directory.

The current exchange calendar gives November 30, 2026 through June 1,
2027 for 126 sessions. Run the observer from the repository root after
completed sessions. It verifies its artifact bindings on each invocation,
collects missing sessions, and defers performance analysis until the
window is complete.

```sh
uv run --env-file .env python data/v1-opening-structure-prospective/observe.py
```

The pre-start invocation was verified to exit without a market-data request.

An isolated November 4 fixture used already examined SIP data and temporary
snapshot manifests. The observer reproduced the earlier model prediction,
closed one model trade, kept the cash arm flat, and reported insufficient
trades. A tampered snapshot marker failed provenance verification. The
fixture did not create a forward archive or final replay. The fixture
script is `data/v1-opening-structure-prospective/smoke.py`.

A daily macOS LaunchAgent was registered and a cold start was attempted.
macOS requested Documents-folder access for its background process
(`kTCCServiceSystemPolicyDocumentsFolder`). The job never reached the
observer's pre-start check. It was unloaded and its plist was archived
under `data/v1-opening-structure-prospective/`. The foreground command
still passes the pre-start check. No unattended schedule is active.

The fixture was extended to start with an empty archive and inject historical
API pages from the examined session. It exercised snapshot acquisition,
normalization, verification, and final replay. A second invocation reused
the snapshots and preserved the final replay byte for byte. The tampered
marker still failed verification. No live market-data call or forward
write occurred in this fixture.
