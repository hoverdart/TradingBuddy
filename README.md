# TradingBuddy

Can a fixed, low-complexity intraday strategy generate positive net expectancy out
of sample, against realistic controls, without unacceptable losses or operational
failures? This repository currently builds only the contracts and historical data
needed to investigate that question. No returns, P&L, signals, or backtests are
computed in Phases 0–1. Order submission is unavailable.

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
3. Samples full-session quotes every fifth requested exchange session, starting
   with the first, for each candidate/feed. Fetches all corporate-action types
   through retrieval day. Extended-session rows remain in storage and are counted
   separately from regular-session validation and screening.
4. Stores original HTTP response bodies, page Parquet files, calendar, manifest
   hashes, and JSON/Markdown reports under `data/quarantine/collection-<id>/`.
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

- `buddycore` contains portable contracts and a calendar-aware replay clock; it
  imports no intraday package. Other core modules are later-phase placeholders.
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
- H1 filters/exits, H2 minimum range/lookback/stop offset/horizon, early-close
  trading policy, operational risk limits, fees, latency, and control random seed
  remain unresolved. All strategy execution is blocked regardless of config.
- No files are moved into holdout and no symbol/date selections are frozen until
  the user approves the collection report. Phase 2 requires separate approval.
- After approval, `tradingbuddy.data.replay.load_replay_session` accepts only a
  checksum-verified raw-bar snapshot under `data/approved/exploration/` or
  `data/approved/validation/`. It rejects incomplete sessions and returns a
  `ReplayClock` that exposes each completed bar at its recorded `available_at`.

See [AGENTS.md](AGENTS.md), [source inventory](research/sources.md), and
[offline implementation report](reports/phase-0.md).

## Public research library

A separate [research library](research/LIBRARY.md) contains locally collected
finance course materials, government publications, historical rates, current
security directories, and a primary-source reading queue. See the
[collection report](reports/research-library.md) for exact downloaded counts,
local links, preprocessing, and sources that failed or remain link-only.
The library does not alter registered hypotheses or market-data splits.
