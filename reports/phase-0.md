# Phase 0 / Phase 1 collection tooling: offline stop report

Date: September 28, 2026. Branch: `phase-0`. This is implementation and synthetic-test
evidence, not a historical-data, strategy, or performance result.

## Built

- Root safety rules, pinned Python dependencies and lockfile, ignored credentials
  and datasets, and the existing-root `buddycore` / `tradingbuddy` layout.
- Replay-only experiment, risk, and frozen instrument-screen configurations.
  H1/H2 are declarations only; unresolved parameters and symbol/date placeholders
  remain. Claims notebook has its schema and zero entries.
- All eight shared Pydantic event contracts, timestamp validation, serialization,
  and an exchange-calendar-aware, interval-configurable visibility clock.
- Disabled paper stub and later-phase module placeholders. No accounting,
  simulator, indicators, strategies, backtests, or order submission.
- Environment-only credential handling; explicit entitlement probe; bounded
  retry/pagination; separate feed/adjustment snapshots; original response bodies;
  normalized Parquet; per-fetch manifests and integrity verification.
- Calendar snapshots, deterministic quote-day sampling, corporate-action capture,
  regular-session quality reports, split/adjustment checks, coverage-only split
  proposals, and a predeclared screen with JSON and Markdown reports.
- Holdout and quarantine loader guards, including parent scans and symlink
  targets. Separate narrow holdout aggregate functions expose coverage and spread
  statistics only. No holdout relocation or selection-freezing code is run.

## Verification

Verified locally on Python **3.12.13**:

| Check | Result |
|---|---|
| `uv sync --locked` | Passed |
| `uv pip check` | Passed; installed dependency compatibility confirmed |
| `uv run ruff check .` | Passed |
| `uv run ruff format --check .` | Passed |
| `uv run pytest` | **59 passed, 0 failed, 0 skipped** |
| `uv build` | Source distribution and wheel built successfully |
| Wheel inventory | Both `buddycore` and `tradingbuddy` present |
| Synthetic replay script | 2 of 4 bars visible after two minutes |
| Full collection command without credentials | Expected exit code 2; no data request |
| Ignore rules | `.venv`, `.env`, entitlement reports, and holdout data ignored |

Tests cover holidays, early closes, DST, future and delayed visibility, contract
round trips, isolated shared-core imports, holdout access routes, missing keys,
SIP refusal versus authentication/server errors, rate limiting, repeated page
tokens, exact raw bytes, immutable refetches, tampering/unregistered pages, gaps,
ordering, invalid OHLC/quotes, splits including future effective dates, feed
separation, screen thresholds and ties, unknown evidence, and provisional splits.
End-to-end tests exercise synthetic SIP and IEX-only collections. Real HTTP
requests are forbidden within pytest.

No package compatibility, runtime, or broker integration claim is made for other
Python versions or a live Alpaca account.

## Actual dataset status

Both `ALPACA_API_KEY` and `ALPACA_SECRET_KEY` are absent. Collection stops before
any authenticated network request. No actual dataset was collected.

| Symbol | Research-feed coverage | IEX coverage | Quality | Screen criteria |
|---|---|---|---|---|
| SMH | Not evaluated | Not evaluated | Not evaluated | Not evaluated |
| SOXX | Not evaluated | Not evaluated | Not evaluated | Not evaluated |
| XLK | Not evaluated | Not evaluated | Not evaluated | Not evaluated |
| XLF | Not evaluated | Not evaluated | Not evaluated | Not evaluated |
| XLE | Not evaluated | Not evaluated | Not evaluated | Not evaluated |
| XLV | Not evaluated | Not evaluated | Not evaluated | Not evaluated |
| SPY | Not evaluated | Not evaluated | Not evaluated | Context only |

Entitlements: **not evaluated**. Historical quality summary: **not evaluated**.
Screen table values and tie-break outcome: **not evaluated**. Proposed symbol:
**none**. Exploration/validation/holdout ranges: **not evaluated**. Synthetic test
values do not substitute for any of these results.

## Explicit implementation choices and deviations

1. Read-only HTTP captures original response bytes instead of serializing SDK
   models. The installed SDK and transport versions are recorded. SDK
   corporate-action models omit some currently documented action types; the raw
   transport and JSON-preserving normalization avoid silently dropping them.
2. In addition to raw and fully adjusted bars, collect split-only adjusted bars
   to isolate split checks from cash distributions. No feed mixing occurs.
3. Entitlement evidence is stored per immutable collection at
   `data/quarantine/collection-<id>/ENTITLEMENTS.md`, rather than overwriting a
   shared `data/ENTITLEMENTS.md`. All data-directory files remain uncommitted.
4. Historical `available_at` is explicitly a bar-end assumption; original receipt
   latency cannot be recovered from historical bars. Historical quote availability
   remains unknown and quotes are excluded from replay input.
5. Original and normalized extended-hours records are retained, counted, and
   excluded from regular-session screening. Nothing is interpolated or removed
   from raw response bodies.
6. Fixed engineering tolerances for adjustment checks are 0.1% relative, with
   1e-8 absolute for price factors and one share absolute for volume. These are
   data-reconciliation tolerances, not tuned strategy thresholds.
7. Provisional split allocation is 4:1:1 by common observed research sessions,
   including context. Reports identify the dates and common-session counts; gaps
   remain visible in the full-requested-period coverage report.
8. Scope follows the approved collection-only plan: §8's VWAP/risk/proposal demo
   and later accounting/simulation tasks are not implemented. The replay demo
   reports visibility counts only.

Suggested future plan clarifications: specify original HTTP-body preservation
rather than SDK-model serialization, permit split-only reconciliation snapshots,
and define availability as an explicit historical assumption pending measured
latency. The source implementation plans were not edited.

## Needed and open decisions

To continue data collection, set paper credentials in the environment (never in a
commit or chat), with `ALPACA_PAPER=true`, then use the commands in README. Actual
feed and quote entitlements, long-history API behavior, and vendor data quality
must still be measured.

Listing continuity and pending structural changes need genuinely reviewed,
dated issuer/exchange evidence for every candidate. The documented evidence input
supports this; no passing listing status has been invented.

Before any strategy phase, resolve H1 volume/market filters and exits, H2 range
percentile/lookback/stop offset/horizon, early-close policy, operational risk
limits, liquidation policy, latency, fees/infrastructure cost, and random-control
seed. H2 starting thresholds remain unfrozen. No decisions are needed to keep the
current scaffold safely disabled.

After real collection, review and approve the proposed symbol and date splits
before updating the experiment config or relocating holdout files. Phase 2 has
not started. No push or PR is authorized or performed.
