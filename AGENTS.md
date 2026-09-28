# TradingBuddy non-negotiable rules

- `live_enabled: false`. No code path submits orders in v0. Do not implement `execution/paper.py` beyond a stub that raises.
- Never compute or report returns, P&L, backtest results, signal hit rates, or indicator performance on any data during Phases 0–1.
- Never read `data/holdout/` from exploration or validation code. Only coverage, missing-minute, and spread statistics may touch the holdout.
- Never choose symbols, dates, or thresholds by looking at performance.
- Never interpolate missing bars or mix data feeds in one series.
- Never commit credentials, `.env`, or anything under `data/`.
- `src/buddycore/` must not import from `src/tradingbuddy/`.
- Use UTC internally and keep the America/New_York session date separately. Nothing is visible to a decision before its `available_at`.

## Workflow

Work on `phase-0`; run `uv run ruff check .`, `uv run ruff format --check .`, and
`uv run pytest` before every commit. Do not push or open a PR unless requested.
Read the implementation plans before extending scope. Unknown configuration values
must remain unresolved; no strategy execution is enabled in Phases 0–1.
