"""Join archived XLF candidate input-date coverage on the approved opening calendar."""

import argparse
import json
from datetime import time, timedelta
from decimal import InvalidOperation
from hashlib import sha256
from itertools import pairwise
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile
from zoneinfo import ZoneInfo

import audit_cboe_term_close_coverage as cboe
import audit_opening_funding_basis as funding
import audit_opening_treasury_curve as treasury
import audit_opening_treasury_vintages as vintages
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import OBSERVATION_LOOKBACK
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-candidate-calendar-v1")
EASTERN = ZoneInfo("America/New_York")


def verified_source(root, repo, module):
    path = checked_path(root / module.ARCHIVE / "coverage.json")
    raw = path.read_bytes()
    saved = json.loads(raw)
    if saved != module.audit(root, repo):
        raise ValueError(
            f"Archived {module.ARCHIVE.name} report disagrees with its source receipts"
        )
    return saved, sha256(raw).hexdigest()


def index_rows(rows, day_field, expected):
    indexed = {row[day_field]: row for row in rows}
    if len(indexed) != len(rows) or not indexed.keys() <= expected:
        raise ValueError(f"Unexpected or duplicate opening dates in {day_field} evidence")
    return indexed


def join_sessions(calendar, previous, term, rates, curve, vintage):
    expected = set(calendar.index.strftime("%Y-%m-%d"))
    term_missing = index_rows(term["missing_prior_closes"], "decision_session_et", expected)
    funding_missing = index_rows(
        rates["missing_previous_equity_session_rates"], "opening_date_et", expected
    )
    funding_exceptions = index_rows(
        rates["effective_date_calendar_exceptions"], "opening_date_et", expected
    )
    historical_vintages = vintage["opening_checks"]
    if historical_vintages.keys() != expected:
        raise ValueError("ALFRED history does not cover the same opening grid")
    rows = {}
    for session in calendar.itertuples():
        day = session.Index.date()
        key, prior = day.isoformat(), previous[day].isoformat()
        vintage_row = historical_vintages[key]
        if vintage_row["prior_equity_session_et"] != prior:
            raise ValueError(f"ALFRED prior equity session disagrees on {key}")
        for evidence, field in (
            (term_missing, "required_session_et"),
            (funding_missing, "previous_equity_session_et"),
            (funding_exceptions, "previous_equity_session_et"),
        ):
            if key in evidence and evidence[key][field] != prior:
                raise ValueError(f"Source prior equity session disagrees on {key}")
        effective = (
            funding_exceptions[key]["latest_historical_effective_dates"]
            if key in funding_exceptions
            else dict.fromkeys(funding.SOURCES, prior)
        )
        if set(effective) != funding.SOURCES.keys() or any(
            value is not None and not value < key for value in effective.values()
        ):
            raise ValueError(f"Invalid funding effective dates on {key}")
        term_present = key not in term_missing
        curve_present = set(vintage_row["treasury_maturities_present"]) == treasury.FIELDS.keys()
        funding_same_date = effective["SOFR"] is not None and effective["SOFR"] == effective["EFFR"]
        funding_prior = key not in funding_missing
        rows[key] = {
            "prior_equity_session_et": prior,
            "opening_cutoff_utc": (session.open + timedelta(minutes=30)).isoformat(),
            "regular_session": session.close.tz_convert(EASTERN).time() == time(16),
            "cboe_prior_pair_present": term_present,
            "treasury_prior_pair_present": curve_present,
            "funding_prior_pair_present": funding_prior,
            "funding_latest_effective_dates": effective,
            "funding_latest_dates_match": funding_same_date,
            "alfred_prior_calendar_vintage_pair_present": vintage_row["prior_vintage_pair_present"],
            "all_candidate_input_dates_present": term_present
            and curve_present
            and funding_same_date,
            "all_inputs_for_exact_prior_equity_date": term_present
            and curve_present
            and funding_prior,
        }
    checks = (
        ("cboe_prior_pair_present", term["decision_sessions_with_both_daily_closes"]),
        ("treasury_prior_pair_present", curve["both_maturities_on_previous_equity_session"]),
        ("funding_prior_pair_present", rates["both_rates_present_for_previous_equity_session"]),
        ("funding_latest_dates_match", rates["latest_historical_dates_match"]),
        (
            "alfred_prior_calendar_vintage_pair_present",
            vintage["required_pairs_in_prior_calendar_vintage"],
        ),
    )
    for field, count in checks:
        if sum(row[field] for row in rows.values()) != count:
            raise ValueError(f"Joint calendar disagrees with the source count for {field}")
    return rows


def summarize(rows):
    regular = {day: row for day, row in rows.items() if row["regular_session"]}
    return {
        "opening_sessions": len(rows),
        "early_close_sessions": sorted(rows.keys() - regular.keys()),
        "regular_sessions": len(regular),
        "all_candidate_input_dates_present": sum(
            row["all_candidate_input_dates_present"] for row in rows.values()
        ),
        "regular_sessions_all_candidate_input_dates_present": sum(
            row["all_candidate_input_dates_present"] for row in regular.values()
        ),
        "all_inputs_for_exact_prior_equity_date": sum(
            row["all_inputs_for_exact_prior_equity_date"] for row in rows.values()
        ),
        "regular_sessions_all_inputs_for_exact_prior_equity_date": sum(
            row["all_inputs_for_exact_prior_equity_date"] for row in regular.values()
        ),
        "regular_joint_calendar_with_alfred_prior_date_evidence": [
            day
            for day, row in regular.items()
            if row["all_candidate_input_dates_present"]
            and row["alfred_prior_calendar_vintage_pair_present"]
        ],
        "funding_latest_date_is_different_on_common_regular_calendar": [
            day
            for day, row in regular.items()
            if row["all_candidate_input_dates_present"]
            and row["funding_latest_effective_dates"]["SOFR"] != row["prior_equity_session_et"]
        ],
        "dates_where_funding_rule_changes_common_coverage": [
            day
            for day, row in rows.items()
            if row["all_candidate_input_dates_present"]
            != row["all_inputs_for_exact_prior_equity_date"]
        ],
    }


def audit(root, cboe_root, repo):
    calendar, config_hash = approved_calendar(repo)
    config = read_config(checked_path(repo / "configs/experiment_v0.yaml"))
    if config["early_close_policy"] != "skip" or config["entry_window"].split("-")[0] != "10:00":
        raise ValueError("Expected the approved 10:00 Eastern opener and early-close policy")
    first, last = calendar.index[[0, -1]].date
    equity_days = schedule((first - OBSERVATION_LOOKBACK).isoformat(), last.isoformat()).index.date
    previous = {day: prior for prior, day in pairwise(equity_days)}
    sources = {
        "cboe": (cboe_root, cboe),
        "funding": (root, funding),
        "treasury": (root, treasury),
        "alfred": (root, vintages),
    }
    reports, fingerprints = {}, {}
    for name, (source_root, module) in sources.items():
        reports[name], fingerprints[name] = verified_source(source_root, repo, module)
        if reports[name]["experiment_config_sha256"] != config_hash:
            raise ValueError(f"The {name} report is bound to a different calendar")
    splits = {}
    for name in SPLITS:
        bounds = config["date_splits"][name]
        rows = join_sessions(
            calendar.loc[bounds["start"] : bounds["end"]],
            previous,
            reports["cboe"]["prior_close_coverage"][name],
            reports["funding"]["splits"][name],
            reports["treasury"]["splits"][name],
            reports["alfred"]["splits"][name],
        )
        splits[name] = {"summary": summarize(rows), "openings": rows}
    return {
        "scope": "historical_xlf_candidate_input_date_coverage_only",
        "experiment_config_sha256": config_hash,
        "source_coverage_reports_sha256": fingerprints,
        "shared_historical_availability_by_cutoff": "unverified",
        "splits": splits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--cboe-root", type=Path, help="Historical Cboe archive root (defaults to the checkout)"
    )
    args = parser.parse_args()
    try:
        repo = Path(__file__).resolve().parents[1]
        root = _check(args.root, collection=True)
        cboe_root = _check(args.cboe_root or repo, collection=True)
        report = audit(root, cboe_root, repo)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (
        BadZipFile,
        InvalidOperation,
        KeyError,
        OSError,
        ParseError,
        TypeError,
        ValueError,
    ) as error:
        parser.error(str(error))
    print(
        json.dumps({name: group["summary"] for name, group in report["splits"].items()}, indent=2)
    )


if __name__ == "__main__":
    main()
