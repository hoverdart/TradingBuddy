# Paper-order recovery drill

**Fake broker passed. SV Pi detected heartbeat loss. The supervised Alpaca partial-fill drill is pending an open session.** This exercise runs outside the installed v0 packages in a separate worktree based on phase-0 commit `c3e2b6b`.

## Evidence from November 28, 2026 (Pacific)

| Check | Observation |
| --- | --- |
| Save before sending | The executor committed its XLF two-share limit buy and client ID `tb-recovery-001` to SQLite before handing the request to the supervisor. The fake broker used a separate database to persist its order, fill, shares, cash and submission count. |
| Lose acknowledgment and kill | The supervisor withheld the acknowledgment, observed `fake-order-1` as partially filled for one share at $50, then killed the executor with SIGKILL (exit −9). |
| Recover twice | Each fresh process found the same broker order by client ID. Both reconciled one share held, one share outstanding, one open order and $950.00 cash against the original $1,000.00. The broker counted one submission in total. The open order and position kept new entries blocked. |
| Contending executor | A second process entered the normal start path while the first held the account's local executor lock. It was denied before reaching the submit boundary. This covers two executors on the same Mac using the canonical state directory. |
| Uncertain state | Tests removed the accepted order and separately changed broker cash. Each restart blocked entries, recorded the reason and issued zero additional submissions. Another test lost the response in the supervisor itself and recovered the accepted order without retrying. |
| SV Pi | The Mac heartbeat emitter was killed after four pulses. The independent monitor on `sv-pi` recorded `ALERT_MISSING_MAC_HEARTBEAT` after 5.005 seconds of silence at 04:20:19 UTC on November 29. The Mac supervisor stayed up to collect the receipt. This was a one-shot application heartbeat test. The persistent host reachability test is documented below. |
| Dedicated Alpaca paper account | The foreground attempt exited 2 with `regular session closed`. A subsequent authenticated read found zero orders, zero fills and zero positions. The local journal held one alert and zero intents. Latest XLF IEX returned HTTP 200 with Friday's quote. Recent SIP returned HTTP 403 for this subscription. |

The local receipts are in [the fake supervisor log](../data/recovery-fake-verified/supervisor.jsonl), [the Pi receipt](../data/pi-watchdog-verified.json) and [the redacted paper preflight](../data/paper-drill-preflight.json). These files stay outside Git.

## Persistent host watchdog on SV Pi

The enabled user service `tradingbuddy-host-watch.service` probes `SVs-Mac-Pro.local` from the Pi and saves reachability transitions in `~/.local/state/tradingbuddy-host-watch/events.sqlite`. The service uses the existing system ping utility and has no broker credentials. User lingering was already enabled on the Pi. Successful probes establish host reachability. Executor health requires its own application heartbeat.

During the on-device rehearsal, the Mac answered the initial probe. Binding only the watchdog's probes to loopback interrupted their path to the Mac. The Pi recorded one outage after 7.068 seconds of failed probes. A SIGKILL then terminated the watchdog during the outage. Systemd restarted it, and the durable journal retained the single outage. After restoring the normal interface, the Pi recorded one recovery. Verification found the unit enabled and running with the temporary override removed. The Mac stayed online throughout. [Pi event receipt](../data/pi-host-watch-verified.json) · [Pi service journal](../data/pi-host-watch-service.log)

To inspect the persistent service on the Pi, use `systemctl --user status tradingbuddy-host-watch.service` and `journalctl --user -u tradingbuddy-host-watch.service`. To turn it off, use `systemctl --user disable --now tradingbuddy-host-watch.service`. Off-host human notification delivery and a physical Mac power outage remain untested.

## Supervised paper run

Alpaca's clock reported the next regular open as Monday, November 30 at 6:30 a.m. Pacific. Run from a foreground terminal in this worktree during an open regular session with an operator present.

```sh
uv run --env-file ../TradingBuddy/.env python -m drills.paper_recovery paper preflight
uv run --env-file ../TradingBuddy/.env python -m drills.paper_recovery paper drill
```

The single instruction buys two XLF shares with an immediate-or-cancel limit at the observed ask rounded up to a cent. The risk checks require IEX, positive displayed depth, a quote at most 2 seconds old, midpoint spread at most 10 basis points, a broker clock response at most 5 seconds old, more than 2 minutes to session close and a limit cost within available cash and $150. These are drill settings. The broker clock check measures the age of a REST response. The explicit Mac heartbeat rehearsal and persistent Pi host probes are independent of the broker clock check. No LLM participates in either decision.

On the drill Mac the private file `~/Library/Application Support/TradingBuddy-paper-recovery/account-pin` contains the preapproved 12-character account fingerprint. A new installation requires this file before using paper mode. Keep it with the local state.

The supervisor checks the account fingerprint, account permissions, empty order and fill histories, flat positions and market conditions before submission. It withholds the submit response from the executor and polls by client ID. Passing requires an actual partial-fill observation before the kill and consistent independent reads afterward. A full fill or cancellation without that observation is inconclusive (exit 3). The drill makes no automatic second attempt. Any acquired paper shares remain visible for operator review.

Use the read-only command below after interruption. Keep the account journal at `~/Library/Application Support/TradingBuddy-paper-recovery/<account-pin>`. Restarting with a saved intent never submits it again. Missing, conflicting or unsupported broker state raises an alert on stderr, writes a durable record and keeps entries blocked. The single-intent drill ends after reconciliation.

```sh
uv run --env-file ../TradingBuddy/.env python -m drills.paper_recovery paper recover
```

An unattended executor requires separate operational evidence, including end-to-end operator notification during a host outage. Paper fills also omit queue position, market impact and latency slippage. [Alpaca order lifecycle](https://docs.alpaca.markets/us/docs/orders-at-alpaca) · [Paper trading limitations](https://docs.alpaca.markets/us/docs/paper-trading)
