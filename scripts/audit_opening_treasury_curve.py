"""Audit prior-session 2- and 10-year Treasury par-curve date coverage for XLF."""

import argparse
import json
from bisect import bisect_left
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from itertools import pairwise
from pathlib import Path
from xml.etree import ElementTree as ET

from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import OBSERVATION_LOOKBACK, archived_response
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-treasury-curve-coverage-v1")
TREASURY = "https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml"
ATOM = "{http://www.w3.org/2005/Atom}"
DATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices}"
METADATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}"
FIELDS = {"2y": "BC_2YEAR", "10y": "BC_10YEAR"}
SIX_WEEK_INPUT_START = date(2025, 2, 18)


def month_params(month):
    return {
        "data": "daily_treasury_yield_curve",
        "field_tdr_date_value_month": month.strftime("%Y%m"),
    }


def month_starts(start, end):
    month = start.replace(day=1)
    while month <= end:
        yield month
        month = (month + timedelta(days=32)).replace(day=1)


def treasury_rows(body, month):
    feed = ET.fromstring(body)
    if feed.tag != f"{ATOM}feed" or any(
        link.get("rel") == "next" for link in feed.findall(f"{ATOM}link")
    ):
        raise ValueError("Expected one unpaginated monthly Treasury Atom feed")
    rows = {}
    for entry in feed.findall(f"{ATOM}entry"):
        properties = entry.find(f"{ATOM}content/{METADATA}properties")
        if properties is None:
            raise ValueError("Treasury curve entry lacks its properties")
        raw_date = properties.findtext(f"{DATA}NEW_DATE")
        if raw_date is None:
            raise ValueError("Treasury curve entry lacks its source date")
        session = datetime.strptime(raw_date, "%Y-%m-%dT00:00:00").date()
        if session.replace(day=1) != month or session in rows:
            raise ValueError(f"Unexpected or duplicate Treasury curve date {session}")
        maturities = {}
        for maturity, field in FIELDS.items():
            value = properties.findtext(f"{DATA}{field}")
            if value is None or value == "":
                continue
            level = Decimal(value)
            if not level.is_finite():
                raise ValueError(f"Invalid Treasury {maturity} yield on {session}")
            maturities[maturity] = level
        rows[session] = maturities
    return rows


def coverage(days, previous, rows):
    pair_dates = sorted(
        day for day, maturities in rows.items() if maturities.keys() == FIELDS.keys()
    )
    method_counts = Counter()
    exceptions = []
    openings_with_earlier_pair = 0
    for day in days:
        prior = previous[day]
        if prior >= day:
            raise ValueError("The previous equity session must precede the opening")
        index = bisect_left(pair_dates, day)
        latest = pair_dates[index - 1] if index else None
        openings_with_earlier_pair += latest is not None
        missing = sorted(FIELDS.keys() - rows.get(prior, {}).keys())
        if not missing:
            method = (
                "with_six_week_bill" if prior >= SIX_WEEK_INPUT_START else "before_six_week_bill"
            )
            method_counts[method] += 1
        if missing or prior != latest:
            exceptions.append(
                {
                    "opening_session_et": day.isoformat(),
                    "previous_equity_session_et": prior.isoformat(),
                    "previous_equity_session_maturities_missing": missing,
                    "latest_earlier_treasury_pair_date": latest.isoformat() if latest else None,
                }
            )
    return {
        "opening_sessions": len(days),
        "both_maturities_on_previous_equity_session": method_counts.total(),
        "previous_equity_session_pairs_by_curve_inputs": dict(method_counts),
        "openings_with_an_earlier_treasury_pair": openings_with_earlier_pair,
        "calendar_exceptions": exceptions,
    }


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    split_ranges = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    first, last = calendar.index[[0, -1]].date
    lead_in = first - OBSERVATION_LOOKBACK
    end = last - timedelta(days=1)
    equity_dates = schedule(lead_in.isoformat(), last.isoformat()).index.date
    previous = {day: prior for prior, day in pairwise(equity_dates)}
    rows, receipts = {}, {}
    for month in month_starts(lead_in, end):
        label = month.strftime("%Y-%m")
        path = checked_path(root / ARCHIVE / f"treasury-{label}.json")
        body, digest = archived_response(
            path,
            TREASURY,
            month_params(month),
            fetch=fetch,
            source="Treasury daily par yield curve",
        )
        dated_rows = treasury_rows(body, month)
        if not dated_rows:
            raise ValueError(f"Treasury returned no curve rows for historical month {label}")
        receipts[label] = {"receipt_sha256": digest, "monthly_source_rows": len(dated_rows)}
        rows.update(
            {day: maturities for day, maturities in dated_rows.items() if lead_in <= day <= end}
        )

    return {
        "scope": "historical_treasury_par_curve_date_coverage_only",
        "experiment_config_sha256": config_hash,
        "maturities": list(FIELDS),
        "six_week_bill_curve_input_start": SIX_WEEK_INPUT_START.isoformat(),
        "original_receipt_times": "unverified",
        "monthly_sources": receipts,
        "splits": {
            name: coverage(
                calendar.loc[split_ranges[name]["start"] : split_ranges[name]["end"]].index.date,
                previous,
                rows,
            )
            for name in SPLITS
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Collect missing Treasury XML months")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        repo = Path(__file__).resolve().parents[1]
        report = audit(root, repo, fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (InvalidOperation, KeyError, OSError, TypeError, ValueError, ET.ParseError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
