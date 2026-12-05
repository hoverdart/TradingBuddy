"""Rebuild the shared XLF candidate calendar and its opening input coverage."""

import argparse
import json
from collections import defaultdict
from datetime import date, timedelta
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import audit_approved_feed_coverage as bars
import audit_opening_candidate_calendar as candidates
import audit_opening_nfci_risk as nfci
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-candidate-cohort-v1")
FEEDS = ("sip", "iex")
BAR_SERIES = ("XLF", "paired")


def verified_report(path, rebuild):
    raw = checked_path(path).read_bytes()
    saved = json.loads(raw)
    reproduced = json.loads(json.dumps(rebuild(), default=str, allow_nan=False))
    if saved != reproduced:
        raise ValueError(f"Archived coverage does not reproduce for {path.parent.name}/{path.name}")
    return saved, sha256(raw).hexdigest()


def bar_report(repo, archive):
    return {
        "scope": "approved_dates_historical_minute_coverage",
        "original_provider_receipt_times": "unobserved",
        "splits": {split: bars.audit_split(repo, archive, split) for split in SPLITS},
    }


def cohort_rows(calendar, candidates_by_day, nfci_by_day, weekly, bar_coverage):
    dates = set(calendar.index.strftime("%Y-%m-%d"))
    series = {
        feed: {symbol: bar_coverage[feed][symbol]["sessions"] for symbol in BAR_SERIES}
        for feed in FEEDS
    }
    calendars = (
        candidates_by_day,
        nfci_by_day,
        *(rows for feed in series.values() for rows in feed.values()),
    )
    if any(set(rows) != dates for rows in calendars):
        raise ValueError("Candidate and bar reports must have the same approved session dates")

    result = {}
    for session in calendar.itertuples():
        day = session.Index.date().isoformat()
        candidate, vintage = candidates_by_day[day], nfci_by_day[day]
        cutoff = (session.open + timedelta(minutes=30)).isoformat()
        regular = session.close - session.open == timedelta(minutes=390)
        if any(
            row["opening_cutoff_utc"] != cutoff or row["regular_session"] != regular
            for row in (candidate, vintage)
        ):
            raise ValueError(
                f"Candidate reports disagree with the session cutoff or length on {day}"
            )
        reference = vintage["latest_new_reference_before_opening_date"]
        first_vintage = weekly[reference]["first_observed_vintage"] if reference else None
        if (
            reference
            and not date.fromisoformat(reference)
            < date.fromisoformat(first_vintage)
            < session.Index.date()
        ):
            raise ValueError(f"NFCI vintage must precede the opening date on {day}")
        candidate_dates = {
            "cboe_term": candidate["cboe_prior_pair_present"],
            "treasury_curve": candidate["treasury_prior_pair_present"],
            "funding_basis": candidate["funding_latest_dates_match"],
            "nfci_risk": reference is not None,
        }
        result[day] = {
            "opening_cutoff_utc": cutoff,
            "regular_session": regular,
            "candidate_input_dates_present": candidate_dates,
            "all_candidate_dates_present": all(candidate_dates.values()),
            "prior_calendar_day_treasury_pair": candidate[
                "alfred_prior_calendar_vintage_pair_present"
            ],
            "nfci_reference_friday": reference,
            "nfci_first_vintage_date": first_vintage,
            "nfci_new_reference_in_same_date_vintage": vintage[
                "opening_date_vintage_adds_reference"
            ],
            "complete_first_30_minutes": {
                feed: {symbol: rows[day]["first_30"] for symbol, rows in columns.items()}
                for feed, columns in series.items()
            },
        }
    return result


def summarize(rows):
    regular = {day: row for day, row in rows.items() if row["regular_session"]}
    common = {day: row for day, row in regular.items() if row["all_candidate_dates_present"]}
    weekly_groups = defaultdict(list)
    for day, row in common.items():
        weekly_groups[row["nfci_reference_friday"]].append(day)
    return {
        "regular_openings": len(regular),
        "regular_openings_with_all_candidate_dates": len(common),
        "regular_openings_with_all_candidate_dates_and_first_30_minutes": {
            feed: {
                symbol: sum(
                    row["complete_first_30_minutes"][feed][symbol] for row in common.values()
                )
                for symbol in BAR_SERIES
            }
            for feed in FEEDS
        },
        "regular_joint_dates_with_prior_day_treasury_vintage": sum(
            row["prior_calendar_day_treasury_pair"] for row in common.values()
        ),
        "regular_joint_dates_with_new_same_date_nfci_vintage": sum(
            row["nfci_new_reference_in_same_date_vintage"] for row in common.values()
        ),
        "distinct_nfci_references_on_regular_joint_dates": len(weekly_groups),
    }, dict(weekly_groups)


def audit(root, repo):
    calendar, config_hash = approved_calendar(repo)
    macro, macro_hash = verified_report(
        root / candidates.ARCHIVE / "coverage.json", lambda: candidates.audit(root, repo, repo)
    )
    vintages, vintage_hash = verified_report(
        root / nfci.ARCHIVE / "coverage.json", lambda: nfci.audit(root, repo)
    )
    bar_archive = checked_path(root / bars.ARCHIVE)
    market, market_hash = verified_report(
        bar_archive / "both.json", lambda: bar_report(repo, bar_archive)
    )
    if any(source["experiment_config_sha256"] != config_hash for source in (macro, vintages)):
        raise ValueError("Opening candidate sources disagree with the approved configuration")

    splits, groups = {}, {}
    for split in SPLITS:
        coverage = market["splits"][split]
        rows = cohort_rows(
            calendar.loc[coverage["approved_dates"]["start"] : coverage["approved_dates"]["end"]],
            macro["splits"][split]["openings"],
            vintages["splits"][split]["openings"],
            vintages["weekly_evidence"],
            coverage["coverage"],
        )
        summary, groups[split] = summarize(rows)
        splits[split] = {"summary": summary, "openings": rows}

    shared = sorted(groups["exploration"].keys() & groups["validation"].keys())
    return {
        "scope": "historical_xlf_candidate_comparison_coverage_only",
        "experiment_config_sha256": config_hash,
        "market_bar_availability_basis": "historical_bar_end_assumption",
        "original_local_candidate_receipts_by_cutoff": "unverified",
        "inputs_sha256": {
            "candidate_calendar": macro_hash,
            "nfci_vintages": vintage_hash,
            "bars": market_hash,
        },
        "nfci_reference_dates_shared_between_splits": {
            reference: {split: groups[split][reference] for split in SPLITS} for reference in shared
        },
        "splits": splits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, Path(__file__).resolve().parents[1])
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
        json.dumps(
            {
                "splits": {name: split["summary"] for name, split in report["splits"].items()},
                "nfci_reference_dates_shared_between_splits": report[
                    "nfci_reference_dates_shared_between_splits"
                ],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
