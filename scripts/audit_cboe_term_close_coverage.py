"""Check prior-session VIX9D and VIX close coverage without assigning receipt times."""

import argparse
import json
from decimal import InvalidOperation
from itertools import pairwise
from pathlib import Path
from zipfile import BadZipFile

from audit_cboe_vix_tick_source import (
    ARCHIVE as SAMPLE_ARCHIVE,
)
from audit_cboe_vix_tick_source import (
    END_OF_DAY,
    SAMPLE_DAY,
    SUMMARY_COLUMNS,
    TICK_COLUMNS,
    TICKS,
    positive,
    vix_rows,
)
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import OBSERVATION_LOOKBACK, archived_response
from probe_sector_quote_clock import checked_path
from vix_source import CBOE, cboe_closes

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/cboe-term-close-coverage-v1")
HISTORIES = {
    "VIX9D": "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX9D_History.csv",
    "VIX": CBOE,
}


def prior_close_coverage(decision_days, previous, histories):
    rows = []
    for day in decision_days:
        prior = previous[day]
        if prior >= day:
            raise ValueError("Required close must be from a previous exchange session")
        missing = [symbol for symbol in HISTORIES if prior not in histories[symbol]]
        rows.append((day, prior, missing))
    if not rows:
        raise ValueError("Expected an approved opening decision grid")

    return {
        "decision_sessions": len(rows),
        "required_session_bounds_et": [rows[0][1].isoformat(), rows[-1][1].isoformat()],
        "required_daily_closes_present": {
            symbol: sum(symbol not in missing for _, _, missing in rows) for symbol in HISTORIES
        },
        "decision_sessions_with_both_daily_closes": sum(not missing for _, _, missing in rows),
        "missing_prior_closes": [
            {
                "decision_session_et": day.isoformat(),
                "required_session_et": prior.isoformat(),
                "symbols": missing,
            }
            for day, prior, missing in rows
            if missing
        ],
    }


def sample_evidence(ticks, summary, histories):
    suffix = SAMPLE_DAY.strftime("%Y%m%d")
    result = {}
    for symbol, history in histories.items():
        tick_rows = vix_rows(ticks, f"main_tick_{suffix}.csv", TICK_COLUMNS, symbol=symbol)
        daily = vix_rows(summary, f"main_eod_{suffix}.csv", SUMMARY_COLUMNS, symbol=symbol)
        if len(daily) != 1 or daily[0]["date"] != SAMPLE_DAY.isoformat():
            raise ValueError(f"Expected one dated Cboe summary row for {symbol}")
        result[symbol] = {
            "summary_matches_public_history": positive(daily[0]["close"]) == history[SAMPLE_DAY],
            "sample_tick_rows": len(tick_rows),
        }
    return {"session_et": SAMPLE_DAY.isoformat(), "symbols": result}


def audit(root, repo, *, fetch=False):
    calendar, approval_hash = approved_calendar(repo)
    config = read_config(checked_path(repo / "configs/experiment_v0.yaml"))
    start, end = calendar.index[[0, -1]].date
    lead_in = start - OBSERVATION_LOOKBACK
    sessions = schedule(lead_in.isoformat(), end.isoformat()).index.date
    previous = {latest: prior for prior, latest in pairwise(sessions)}
    if SAMPLE_DAY >= start:
        raise ValueError(
            "Expected the public evidence sample to predate the approved decision grid"
        )

    archive = checked_path(root / ARCHIVE)
    hashes = {}

    def response(path, url, source, *, fetch):
        body, digest = archived_response(checked_path(path), url, {}, fetch=fetch, source=source)
        hashes[source] = digest
        return body

    first = min(SAMPLE_DAY, previous[start])
    histories = {
        symbol: cboe_closes(
            response(archive / f"{symbol}.json", url, symbol, fetch=fetch), first, end
        )
        for symbol, url in HISTORIES.items()
    }
    ticks = response(
        root / SAMPLE_ARCHIVE / "main-ticks-sample.json", TICKS, "main_ticks", fetch=fetch
    )
    summary = response(
        root / SAMPLE_ARCHIVE / "main-summary-sample.json", END_OF_DAY, "main_summary", fetch=fetch
    )
    groups = {}
    for split in SPLITS:
        bounds = config["date_splits"][split]
        decisions = calendar.loc[bounds["start"] : bounds["end"]].index.date
        groups[split] = prior_close_coverage(decisions, previous, histories)
    return {
        "scope": "cboe_prior_session_term_close_coverage_only",
        "candidate_inputs": list(HISTORIES),
        "experiment_config_sha256": approval_hash,
        "prior_close_coverage": groups,
        "public_main_channel_sample": sample_evidence(ticks, summary, histories),
        "availability_at_opening_decision": "unverified",
        "source_receipt_sha256": hashes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true", help="Collect missing public Cboe sources")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        repo = Path(__file__).resolve().parents[1]
        report = audit(root, repo, fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (BadZipFile, InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
