"""Audit availability of prior-session VIX closes on the fixed monthly SPY grid."""

import argparse
import csv
import json
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import StringIO
from itertools import pairwise
from pathlib import Path

from audit_sector_monthly_coverage import monthly_clocks
from audit_spy_cash_rate_coverage import ALFRED, OBSERVATION_LOOKBACK, archived_response
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-vix-input-coverage-v1")
CBOE = "https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
HISTORY_START, HISTORY_END = date(2009, 1, 1), date(2018, 12, 31)
HISTORY_VINTAGE = date(2019, 1, 1)
SERIES = "VIXCLS"


def cboe_closes(body, start, end):
    reader = csv.DictReader(StringIO(body.decode("utf-8-sig")))
    if reader.fieldnames != ["DATE", "OPEN", "HIGH", "LOW", "CLOSE"]:
        raise ValueError("Unexpected Cboe VIX history schema")
    closes = {}
    for row in reader:
        day = datetime.strptime(row["DATE"], "%m/%d/%Y").date()
        if start <= day <= end:
            value = Decimal(row["CLOSE"])
            if day in closes or not value.is_finite() or value <= 0:
                raise ValueError(f"Duplicate or invalid Cboe VIX close on {day}")
            closes[day] = value
    return closes


def alfred_closes(body, *, day, start, end):
    reader = csv.reader(StringIO(body.decode("utf-8-sig")))
    if next(reader, None) != ["observation_date", f"{SERIES}_{day:%Y%m%d}"]:
        raise ValueError(f"Wrong ALFRED VIX series or vintage on {day}")
    closes, seen = {}, set()
    for date_text, close in reader:
        observed = date.fromisoformat(date_text)
        if observed in seen or not start <= observed <= end:
            raise ValueError(f"Duplicate or out-of-window ALFRED observation on {observed}")
        seen.add(observed)
        if close in ("", "."):
            continue
        value = Decimal(close)
        if observed > day or not value.is_finite() or value <= 0:
            raise ValueError(f"Invalid ALFRED VIX close on {observed}")
        closes[observed] = value
    return closes


def opening_evidence(prior_vintage, same_day_vintage, cboe, prior_session, session):
    reference = cboe.get(prior_session)
    before = prior_vintage.get(prior_session)
    later = same_day_vintage.get(prior_session)
    return {
        "prior_session_et": prior_session.isoformat(),
        "cboe_close_present": reference is not None,
        "prior_vintage_has_required_close": before is not None,
        "prior_vintage_close_matches_cboe": before == reference
        if before is not None and reference is not None
        else None,
        "decision_date_vintage_has_required_close": later is not None,
        "decision_date_vintage_includes_session_close": session in same_day_vintage,
        "required_close_changed_between_vintages": before != later
        if before is not None and later is not None
        else None,
    }


def audit(root, *, fetch=False):
    archive = checked_path(_check(root, collection=True) / ARCHIVE)
    clocks = monthly_clocks()
    sessions = tuple(date.fromisoformat(day) for day in clocks)
    calendar = schedule(HISTORY_START.isoformat(), sessions[-1].isoformat())
    days = [stamp.date() for stamp in calendar.index]
    previous_session = {latest: prior for prior, latest in pairwise(days)}
    sources = {}

    def response(name, url, params):
        body, digest = archived_response(
            checked_path(archive / f"{name}.json"), url, params, fetch=fetch, source="VIX"
        )
        sources[name] = digest
        return body

    cboe = cboe_closes(response("cboe", CBOE, {}), HISTORY_START, sessions[-1])
    expected = {day for day in days if day <= HISTORY_END}
    observed = {day for day in cboe if day <= HISTORY_END}
    history_request = {
        "id": SERIES,
        "cosd": HISTORY_START.isoformat(),
        "coed": HISTORY_END.isoformat(),
        "vintage_date": HISTORY_VINTAGE.isoformat(),
    }
    history = alfred_closes(
        response("alfred-history", ALFRED, history_request),
        day=HISTORY_VINTAGE,
        start=HISTORY_START,
        end=HISTORY_END,
    )
    paired = expected & history.keys() & observed
    grid = {}
    for session in sessions:
        before = session - timedelta(days=1)
        lower = session - OBSERVATION_LOOKBACK
        vintages = []
        for vintage in (before, session):
            params = {
                "id": SERIES,
                "cosd": lower.isoformat(),
                "coed": session.isoformat(),
                "vintage_date": vintage.isoformat(),
            }
            body = response(f"alfred-{vintage}", ALFRED, params)
            vintages.append(alfred_closes(body, day=vintage, start=lower, end=session))
        key = session.isoformat()
        grid[key] = {
            "opening_cutoff_utc": clocks[key][0].isoformat(),
            **opening_evidence(*vintages, cboe, previous_session[session], session),
        }
    return {
        "scope": "monthly_spy_vix_input_coverage_only",
        "vintage_resolution": "calendar_date_only",
        "original_vix_receipts": "unobserved",
        "cboe_history_through_2018": {
            "start_date_et": HISTORY_START.isoformat(),
            "end_date_et": HISTORY_END.isoformat(),
            "expected_exchange_sessions": len(expected),
            "matching_exchange_sessions": len(observed & expected),
            "missing_sessions_et": [day.isoformat() for day in sorted(expected - observed)],
            "non_session_rows_et": [day.isoformat() for day in sorted(observed - expected)],
        },
        "alfred_history_through_2018": {
            "vintage_date": HISTORY_VINTAGE.isoformat(),
            "matching_exchange_sessions": len(history.keys() & expected),
            "missing_sessions_et": [day.isoformat() for day in sorted(expected - history.keys())],
            "non_session_rows_et": [day.isoformat() for day in sorted(history.keys() - expected)],
            "sessions_paired_with_cboe": len(paired),
            "close_disagreement_dates_et": [
                day.isoformat() for day in sorted(paired) if history[day] != cboe[day]
            ],
        },
        "opening_checks": grid,
        "source_hashes": sources,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
        print(json.dumps(report, indent=2))
    except (InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
