# TradingBuddy

Can a fixed, low-complexity intraday strategy generate positive net expectancy out
of sample, against realistic controls, without unacceptable losses or operational
failures? TradingBuddy builds toward a trading partner that can act within
defined limits and explain its decisions. The current work is offline research.
Phases 0–1 exclude performance analysis, and order submission is disabled.

Start with the [TradingBuddy study guide](learning/tradingbuddy-field-guide.md)
for a one-hour reading path, strategy verdicts and a walkthrough of the
order-recovery test. The [beginner course](learning/README.md) covers the
finance fundamentals in more depth.

## Opening-model comparison

Three fixed opening models are in this scheduled comparison. All simulate XLF
trades in independent $1,000 accounts. Historical net includes modeled
trading costs.

| Model | Why test it | Evidence so far |
|---|---|---|
| Combined opening structure | Test whether XLF and SPY opening behavior can select which XLF trades to take. | The September–November historical replay earned +$5.18 on six trades. One trade supplied almost all of that net. [Replay](reports/v1-opening-structure-later-test.md) · [Trade concentration](reports/v1-opening-structure-concentration.md) |
| SPY-only opening structure | Test whether broad-market context alone can select XLF trades. | It earned +$1.28 on four trades in a retrospective replay of the same window. [Comparison](reports/v1-spy-only-later-comparison.md) |
| Signed opening volume | Test whether direction-weighted minute volume adds information. | It improved exploration net from +$0.12 to +$4.86, shared the only validation trade, and matched all six later closed trades. Its two added winners appeared in about half of the weekly training refits. [Historical results](reports/v1-opening-signed-volume-model.md) · [Training stability](reports/v1-opening-signed-volume-training-stability.md) |

The experiments also show what to set aside. A
[quadratic model](reports/v1-opening-quadratic-model.md) found more trades
but lost money in exploration. A [noon exit](reports/v1-opening-noon-exit-model.md)
also lost money there. Pooling two training windows gave the
[signed-volume model](reports/v1-opening-signed-volume-pooled.md) zero
entries on 410 scored dates, which shows how much this recipe depends
on its training period.

The [opening-model inventory](reports/v1-opening-validation-overlap.md)
shows how much evidence the variants share. All seven positive portfolio
validation runs used the same trade. In a separate chronological
replication, the combined and signed-volume recipes both lost money
on a previously unexamined 2018–2020 window.
[Replication results](reports/v1-pre2020-opening-replication-results.md)

The sector comparisons also failed to confirm a transferable edge.
XLK finished positive in both original portfolio windows, then its
six later attempts were all blocked by the planned-loss budget.
A one-share diagnostic of those attempts lost $8.40.
[Sector results](reports/v1-sector-later-results.md) ·
[XLK diagnostic](reports/v1-xlk-blocked-signal-diagnostic.md)

Execution and feature assumptions matter even for the few positive
replays. The lower entry cap improved net in each examined window,
but the 2018–2020 losses remained. Counting a SPY distribution in
one overnight gap also flipped one signed-volume entry to a skip.
[Entry cap](reports/v1-opening-at-mark-replication.md) ·
[Distribution exposure](reports/v1-opening-distribution-exposure.md)

The forward comparison covers 126 exchange sessions from November 30,
2026 through June 1, 2027. The frozen primary gate calls for at least 20
closed trades, positive net, better net per trade than always attempt,
and no terminal halt or unresolved exit. Fewer than 20 trades leave
profitability inconclusive unless a risk criterion fails. The separate
signed-volume comparison also requires strictly greater net than the
combined model. [Primary protocol](reports/v1-opening-structure-prospective.md)
· [SPY-only protocol](reports/v1-spy-only-prospective.md)
· [Signed-volume protocol](reports/v1-opening-signed-volume-prospective.md)
· [Trade-count scenarios](reports/v1-forward-trade-count-scenarios.md)
· [Entry-cap sensitivity](reports/v1-forward-entry-cap-sensitivity.md)

Start with [observer operations](reports/v1-forward-observer-operations.md)
to check collection progress on the research Mac. Small positive trading
net can be outweighed by data costs at this account size. The
[operating-cost sensitivity](reports/v1-opening-structure-operating-cost.md)
shows the break-even allocations for the combined model.

## Local setup and verification

Python 3.12+ and uv are required. The lockfile pins transitive dependencies; the
local verified interpreter is Python 3.12.13. Both `buddycore` and `tradingbuddy`
are included in the built distribution.

```sh
uv sync --locked
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run python scripts/replay.py
```

The replay script reports visibility counts on four synthetic bars only. Tests
forbid real HTTP requests and inject synthetic data or mocked transports.

Run `uv run python scripts/review_config.py` to list unresolved configuration
fields without reading datasets or credentials. The [Phase 1 handoff](reports/phase-1-next-steps.md)
records the data preparation and subsequent approval for frozen XLF replay on
exploration and validation.

## Forward collection health

```sh
uv run --no-sync python scripts/check_forward_health.py
```

Run from the checkout after the 3:30 p.m. Pacific coverage job to verify all due
XLF and SPY minute bars, the scheduled XLF quote windows, the optional
active-interval quote archive, and four macOS LaunchAgents. Use
`--root PATH --archive-only` to check a copy of the archive independently of the
scheduler. The registered window ends June 1, 2027.
[Observer runbook](reports/v1-forward-observer-operations.md#coverage-during-the-window)

## Historical collection

Provide paper credentials as environment variables named `ALPACA_API_KEY` and
`ALPACA_SECRET_KEY`, with `ALPACA_PAPER=true`. Do not paste secrets into commands
that enter shell history. `.env.example` lists the names; the collector does not
automatically load `.env`. It never imports or calls a trading client.

```sh
# Small latest-completed-session sample for SMH and SPY:
uv run --env-file .env python scripts/fetch_sample.py
# Full predeclared candidate/context collection:
uv run --env-file .env python scripts/fetch_sample.py --full
# Resume an interrupted full run using its existing quarantine directory:
uv run --env-file .env python scripts/fetch_sample.py --full --resume data/quarantine/collection-<id>
```

Keep `.env` local and ignored. `uv --env-file` loads its values for the command;
the collector itself still reads only environment variables. The sample confirms
the connection and historical feed response, but does not establish full-history,
quote, or corporate-action access. Review the full collection's report, all
unknown criteria, and the proposed dates before approving a symbol or split.
None of these commands freezes the experiment or moves data into holdout.
Resume preserves the original calendar window and reuses only completed snapshots
whose exact request, role, and checksums pass verification. An unfinished snapshot
stays in quarantine and is fetched again under a new snapshot ID. Failed attempts
get separate reports; the final `collection_report.json` is written only after
the collection and screening finish.

Missing keys yield exit code 2 before network access or dataset creation. API or
schema failures stop collection; stored partial snapshots remain marked incomplete.
A new invocation creates new immutable snapshots rather than overwriting or
silently resuming an old dataset.

The full command:

1. Probes historical SIP access; only an explicit entitlement refusal enables IEX
   fallback. Empty responses, generic forbidden errors, authentication failures,
   and retry exhaustion do not establish entitlement.
2. Fetches roughly 24 months through the last completed XNYS session for the six
   candidates and SPY. Uses raw, fully adjusted, and split-only bars per feed.
   Research IEX and comparison IEX share the same fetches when SIP is unavailable.
3. Fetches corporate actions through retrieval day, then samples full-session
   quotes every fifth requested exchange session, starting with the first, for
   each candidate/feed. Extended-session rows remain in storage and are counted
   separately from regular-session validation and screening.
4. Stores original HTTP response bodies, page Parquet files, calendar, manifest
   hashes, and JSON/Markdown reports under `data/quarantine/collection-<id>/`.
   New quote snapshots store the original response bytes in gzip files. The
   manifest identifies the archived file, and older JSON quote snapshots remain
   readable. Split reconciliation uses the retrieval date of split-adjusted bars.
5. Checks data quality, proposes 4:1:1 chronological splits from common research
   coverage, and applies the screen to provisional exploration data only.

`data/` is entirely ignored, including entitlement reports. Each collection has
its own `ENTITLEMENTS.md` so entitlement evidence is not overwritten. Corporate
and quote access failures remain explicit limitations; feeds are never blended.

The screen uses raw prices, valid sampled quote spreads relative to midpoint in
10:00–15:30 Eastern (exclusive end), full requested-period minute coverage, and
median daily raw close × volume during provisional exploration. Spread is
quote-weighted, not time-weighted. Exact ties use configured candidate order.
No passing result is confirmed while another candidate has unknown criteria.

Listing continuity and absence of pending structural changes cannot be proved
by bars or an empty corporate-action response. Provide verified, dated evidence
with `--listing-evidence PATH` after opening the relevant sources. The YAML maps
each symbol to these fields (no example is a factual assertion):

```yaml
SYMBOL:
  source_url: https://issuer.example/verified-page
  checked_at: YYYY-MM-DD
  continuous_listing_from: YYYY-MM-DD
  continuous_listing_through: YYYY-MM-DD
  continuous_listing: true
  no_pending_structural_changes: true
```

Evidence must cover the requested interval and be checked on collection day;
otherwise the criterion is unknown. Do not invent evidence to complete the table.

## Boundaries and assumptions

- `buddycore` contains portable contracts, a calendar-aware replay clock,
  offline risk checks, cash accounting, and execution simulation. It imports
  no intraday package.
- Historical bars become replay-visible no earlier than their close. Historical
  receipt latency is unknown, explicitly labelled, and distinct from retrieval
  time. Historical quotes have unknown availability and are not replay inputs.
- Research/validation loaders reject holdout and unapproved quarantine paths,
  including symlinks and directory scans. Collection quality/screen loaders may
  inspect quarantine but reject holdout. Only narrow aggregate coverage and spread
  functions in `holdout_stats.py` can read holdout files. These are application
  guards, not an operating-system sandbox against arbitrary Python code.
- Missing minutes are reported, never fabricated. Quality reports distinguish
  structural validity from complete, nonzero-volume decision data. Quality
  failures cannot approve a candidate.
- Full adjustment checks compare OHLC adjustment factors; split-only bars isolate
  split ratios from dividends. Rounding tolerances are fixed at 0.1% for factors
  and 0.1% relative plus one share absolute tolerance for volumes. Corporate-action completeness remains an
  external evidence requirement. These checks do not calculate returns.
- The [frozen offline protocol](reports/phase-2-replay-protocol-draft.md#approval-and-verification)
  defines the XLF hypotheses, exits, costs, controls, and risk rules. Its
  [approval](configs/replay_approval_v1.yaml) binds the configurations and XLF
  manifests for exploration and validation. Live and paper submission are disabled.
- `tradingbuddy.data.approved_replay.load_replay_session` accepts only a
  checksum-verified raw-bar snapshot under `data/approved/exploration/` or
  `data/approved/validation/`. It rejects incomplete sessions and returns a
  `ReplayClock` that exposes each completed bar at its recorded `available_at`.
  It checks the historical clock fields and the resolved manifest path before
  passing any observations to the clock.

See [AGENTS.md](AGENTS.md), [source inventory](research/sources.md), and
[offline implementation report](reports/phase-0.md).

## Public research library

A separate [research library](research/LIBRARY.md) contains locally collected
finance course materials, government publications, historical rates, current
security directories, and a primary-source reading queue. See the
[collection report](reports/research-library.md) for exact downloaded counts,
local links, preprocessing, and sources that failed or remain link-only.
The library does not alter registered hypotheses or market-data splits.

The [working research notebook](research/working-notebook.md) explains H1/H2 in
plain English, summarizes an initial educational reading batch, and includes
space for your notes and a separate queue of future ideas. Source coverage and
review limitations are recorded alongside it.
