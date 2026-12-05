"""Check the prior-session VIX close across the existing 2019 SPY calendar."""

import argparse
import json
from datetime import date, timedelta
from decimal import InvalidOperation
from itertools import batched, pairwise
from pathlib import Path

from audit_spy_vix_inputs import (
    ALFRED,
    CBOE,
    OBSERVATION_LOOKBACK,
    SERIES,
    alfred_closes,
    alfred_vintage_closes,
    archived_response,
    cboe_closes,
    opening_evidence,
)
from audit_spy_vix_inputs import ARCHIVE as MONTHLY_ARCHIVE
from audit_spy_vix_inputs import audit as monthly_audit
from audit_spy_volatility_inputs import LAST_EXECUTION_MONTH, START
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-daily-vix-coverage-v1")
DAY = timedelta(days=1)
BATCH_SIZE = 12


def vintage_request(vintages, start, end):
    return {
        "id": ",".join([SERIES] * len(vintages)),
        "cosd": ",".join([start.isoformat()] * len(vintages)),
        "coed": ",".join([end.isoformat()] * len(vintages)),
        "vintage_date": ",".join(day.isoformat() for day in vintages),
    }


def audit(root, *, fetch=False):
    root = _check(root, collection=True)
    monthly = monthly_audit(root)
    calendar = schedule(START, LAST_EXECUTION_MONTH)
    sessions = dict(
        (stamp.date(), opened.to_pydatetime() + timedelta(minutes=2))
        for stamp, opened in calendar.open.items()
    )
    first = date.fromisoformat(min(monthly["opening_checks"]))
    preceding = {day: previous for previous, day in pairwise(sessions) if day >= first}
    if len(preceding) != sum(day >= first for day in sessions):
        raise ValueError("The calendar omits a required prior exchange session")
    vintage_dates = sorted({vintage for day in preceding for vintage in (day - DAY, day)})
    hashes = {}

    def response(directory, name, url, params, *, fetch=False):
        path = checked_path(root / directory / f"{name}.json")
        body, hashes[str(path.relative_to(root))] = archived_response(
            path, url, params, fetch=fetch, source="VIX"
        )
        return body

    cboe = cboe_closes(
        response(MONTHLY_ARCHIVE, "cboe", CBOE, {}), min(preceding.values()), max(preceding)
    )
    versions = {}
    for chunk in batched(vintage_dates, BATCH_SIZE):
        start, end = chunk[0] - OBSERVATION_LOOKBACK, chunk[-1]
        name = f"alfred-{chunk[0]}-to-{chunk[-1]}"
        body = response(ARCHIVE, name, ALFRED, vintage_request(chunk, start, end), fetch=fetch)
        versions.update(alfred_vintage_closes(body, chunk, start=start, end=end))

    daily = {
        day.isoformat(): {
            "opening_cutoff_utc": sessions[day].isoformat(),
            "prior_calendar_vintage": (day - DAY).isoformat(),
            **opening_evidence(versions[day - DAY], versions[day], cboe, previous, day),
        }
        for day, previous in preceding.items()
    }
    if any(
        {key: daily[day][key] for key in expected} != expected
        for day, expected in monthly["opening_checks"].items()
    ):
        raise ValueError("Daily VIX batches disagree with the separately archived monthly requests")
    for key in monthly["opening_checks"]:
        day = date.fromisoformat(key)
        lower = day - OBSERVATION_LOOKBACK
        for vintage in (day - DAY, day):
            path = checked_path(root / MONTHLY_ARCHIVE / f"alfred-{vintage}.json")
            body, digest = archived_response(
                path,
                ALFRED,
                vintage_request((vintage,), lower, day),
                fetch=False,
                source="VIX",
            )
            if digest != monthly["source_hashes"][f"alfred-{vintage}"]:
                raise ValueError(f"Archived monthly VIX receipt changed for vintage {vintage}")
            solo = alfred_closes(body, day=vintage, start=lower, end=day)
            batched_rows = {
                observed: close
                for observed, close in versions[vintage].items()
                if lower <= observed <= day
            }
            if solo != batched_rows:
                raise ValueError(f"Daily and monthly VIX values disagree for vintage {vintage}")
    return {
        "scope": "daily_spy_vix_input_coverage_only",
        "vintage_resolution": monthly["vintage_resolution"],
        "original_vix_receipts": monthly["original_vix_receipts"],
        "daily_opening_checks": daily,
        "monthly_single_vintages_reconciled": sorted(monthly["opening_checks"]),
        "monthly_source_hashes": monthly["source_hashes"],
        "source_hashes": hashes,
    }


def confirm_gaps(root, daily, *, fetch=False):
    """Check the batch's missing prior-day values against single-vintage receipts."""
    days = {
        date.fromisoformat(day): date.fromisoformat(row["prior_session_et"])
        for day, row in daily["daily_opening_checks"].items()
        if not row["prior_vintage_has_required_close"]
    }
    source_hashes = {}
    results = {}
    if days:
        path = checked_path(root / MONTHLY_ARCHIVE / "cboe.json")
        body, digest = archived_response(path, CBOE, {}, fetch=False, source="VIX")
        if digest != daily["monthly_source_hashes"]["cboe"]:
            raise ValueError("The Cboe comparison receipt changed after the daily audit")
        cboe = cboe_closes(body, min(days.values()), max(days))
        for day, prior_session in days.items():
            lower = day - OBSERVATION_LOOKBACK
            closes = {}
            for vintage in (day - DAY, day):
                name = f"gap-window-{day}-asof-{vintage}.json"
                path = checked_path(root / ARCHIVE / name)
                body, source_hashes[name] = archived_response(
                    path,
                    ALFRED,
                    vintage_request((vintage,), lower, day),
                    fetch=fetch,
                    source="VIX",
                )
                closes[vintage] = alfred_closes(body, day=vintage, start=lower, end=day)
            check = opening_evidence(closes[day - DAY], closes[day], cboe, prior_session, day)
            if any(
                daily["daily_opening_checks"][day.isoformat()][key] != value
                for key, value in check.items()
            ):
                raise ValueError(f"Single-vintage VIX gap check disagrees with the batch for {day}")
            results[day.isoformat()] = {
                **check,
                "decision_date_close_matches_cboe": (
                    closes[day][prior_session] == cboe[prior_session]
                    if prior_session in closes[day] and prior_session in cboe
                    else None
                ),
            }
    return {
        "scope": "daily_spy_vix_missing_prior_vintages",
        "vintage_resolution": daily["vintage_resolution"],
        "openings": results,
        "source_hashes": source_hashes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--confirm-gaps", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
        if args.confirm_gaps:
            report = confirm_gaps(root, report, fetch=args.fetch)
            publish(checked_path(root / ARCHIVE / "gap-confirmation.json"), report)
        print(json.dumps(report, indent=2))
    except (InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
