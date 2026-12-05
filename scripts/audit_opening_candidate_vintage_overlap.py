"""Measure historical date-evidence overlap on the common XLF opening cohort."""

import argparse
import json
from collections import Counter
from datetime import date
from decimal import InvalidOperation
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zipfile import BadZipFile

import audit_opening_candidate_cohort as cohort
import audit_opening_cboe_vix_vintages as cboe
import audit_opening_funding_vintages as funding
import audit_opening_treasury_release_calendar as treasury
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-candidate-vintage-overlap-v1")
LAGS = ("1", "2", "3")


def date_evidence(day, base, vix, rates, financing):
    prior_funding = financing["prior_calendar_date"]
    matched_funding_date = (
        prior_funding["latest_effective_dates"]["SOFR"]
        if prior_funding["latest_effective_dates_match"]
        else None
    )
    age = (
        (date.fromisoformat(day) - date.fromisoformat(matched_funding_date)).days
        if matched_funding_date
        else None
    )
    nfci = base["nfci_first_vintage_date"]
    prior_vix = vix["prior_vintage_close_matches_cboe"] is True
    current_vix = vix["opening_vintage_vix_matches_cboe"] is True
    current_funding = financing["opening_calendar_date"]["latest_pair_matches_ny_fed_export_dates"]
    by_opening_date = (
        (prior_vix or current_vix)
        and current_funding
        and rates["prior_session_pair_in_opening_date_alfred_vintage"]
        and nfci is not None
    )
    prior_funding_agrees = bool(
        matched_funding_date
        and not prior_funding["different_values_from_ny_fed_export_at_latest_date"]
    )
    treasury_lags = rates["exact_equity_session_lags"]
    return {
        "opening_cutoff_utc": base["opening_cutoff_utc"],
        "nfci_reference_friday": base["nfci_reference_friday"],
        "nfci_first_vintage_date": nfci,
        "vix_agrees_with_cboe_in_prior_day_vintage": prior_vix,
        "vix_agrees_with_cboe_in_opening_date_vintage": current_vix,
        "opening_date_vix_vintage_already_includes_own_close": vix[
            "decision_date_vintage_includes_session_close"
        ],
        "required_funding_pair_in_prior_day_vintage": prior_funding[
            "latest_pair_matches_ny_fed_export_dates"
        ],
        "required_funding_pair_in_opening_date_vintage": current_funding,
        "prior_day_funding_latest_effective_dates": prior_funding["latest_effective_dates"],
        "prior_day_matched_funding_age_calendar_days": age,
        "prior_day_matched_funding_agrees_with_ny_fed_export": prior_funding_agrees,
        "required_treasury_pair_in_opening_date_vintage": rates[
            "prior_session_pair_in_opening_date_alfred_vintage"
        ],
        "overlap_by_opening_date_for_dated_legs": by_opening_date,
        "treasury_lags": treasury_lags,
        "prior_day_overlap_for_earlier_inputs_by_treasury_lag": {
            lag: prior_vix
            and bool(nfci)
            and prior_funding_agrees
            and treasury_lags[lag]["prior_vintage_matches_latest_treasury_pair"]
            for lag in LAGS
        },
    }


def summarize(rows):
    def count(key):
        return sum(row[key] for row in rows.values())

    ages = Counter(
        str(row["prior_day_matched_funding_age_calendar_days"])
        for row in rows.values()
        if row["prior_day_matched_funding_age_calendar_days"] is not None
    )
    return {
        "regular_common_openings": len(rows),
        "nfci_reference_dated_before_opening": sum(
            row["nfci_first_vintage_date"] is not None for row in rows.values()
        ),
        "vix_in_prior_day_vintage_and_agrees_with_cboe": count(
            "vix_agrees_with_cboe_in_prior_day_vintage"
        ),
        "required_funding_pair_in_prior_day_vintage": count(
            "required_funding_pair_in_prior_day_vintage"
        ),
        "matched_funding_pair_in_prior_day_vintage_by_calendar_day_age": dict(sorted(ages.items())),
        "overlap_by_opening_date_for_dated_legs": count("overlap_by_opening_date_for_dated_legs"),
        "overlap_with_opening_vix_vintage_containing_own_close": sum(
            row["overlap_by_opening_date_for_dated_legs"]
            and not row["vix_agrees_with_cboe_in_prior_day_vintage"]
            and row["opening_date_vix_vintage_already_includes_own_close"]
            for row in rows.values()
        ),
        "treasury_prior_day_agreement_by_equity_session_lag": {
            lag: sum(
                row["treasury_lags"][lag]["prior_vintage_matches_latest_treasury_pair"]
                for row in rows.values()
            )
            for lag in LAGS
        },
        "prior_day_overlap_for_earlier_inputs_by_treasury_lag": {
            lag: sum(
                row["prior_day_overlap_for_earlier_inputs_by_treasury_lag"][lag]
                for row in rows.values()
            )
            for lag in LAGS
        },
    }


def split_rows(calendar, cohort_rows, vix_rows, treasury_rows, funding_rows):
    days = set(calendar.index.strftime("%Y-%m-%d"))
    sources = (cohort_rows, vix_rows, treasury_rows, funding_rows)
    if any(rows.keys() != days for rows in sources):
        raise ValueError("Joint evidence sources must have the same approved opening dates")

    result = {}
    for day, base in cohort_rows.items():
        vix, rates, financing = vix_rows[day], treasury_rows[day], funding_rows[day]
        if any(
            row["opening_cutoff_utc"] != base["opening_cutoff_utc"]
            for row in (vix, rates, financing)
        ):
            raise ValueError(f"Joint evidence sources disagree on the opening cutoff for {day}")
        if vix["prior_session_et"] != rates["previous_equity_session_et"]:
            raise ValueError(
                f"Joint evidence sources disagree on the prior equity session for {day}"
            )
        if base["regular_session"] and base["all_candidate_dates_present"]:
            result[day] = date_evidence(day, base, vix, rates, financing)
    return result


def audit(root, repo):
    calendar, config_hash = approved_calendar(repo)
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    sources = {}
    hashes = {}
    for name, path, rebuild in (
        ("common_cohort", cohort.ARCHIVE / "coverage.json", lambda: cohort.audit(root, repo)),
        ("cboe_vix", cboe.ARCHIVE / "coverage.json", lambda: cboe.audit(root, repo, repo)),
        ("treasury", treasury.ARCHIVE / "reconciliation.json", lambda: treasury.audit(root, repo)),
        ("funding", funding.ARCHIVE / "coverage.json", lambda: funding.audit(root, repo)),
    ):
        source, digest = cohort.verified_report(root / path, rebuild)
        if source["experiment_config_sha256"] != config_hash:
            raise ValueError(
                f"Joint evidence source uses a different approved configuration: {name}"
            )
        sources[name] = source
        hashes[name] = digest

    splits = {}
    for split in SPLITS:
        bounds_for_split = bounds[split]
        split_evidence = {
            name: source["splits"][split]["openings"] for name, source in sources.items()
        }
        rows = split_rows(
            calendar.loc[bounds_for_split["start"] : bounds_for_split["end"]],
            split_evidence["common_cohort"],
            split_evidence["cboe_vix"],
            split_evidence["treasury"],
            split_evidence["funding"],
        )
        splits[split] = {"summary": summarize(rows), "openings": rows}

    return {
        "scope": "historical_xlf_regular_common_opening_date_evidence_only",
        "experiment_config_sha256": config_hash,
        "inputs_sha256": hashes,
        "vix9d_dated_evidence": "unavailable_in_bound_sources",
        "original_local_candidate_receipts_by_cutoff": "unverified",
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
        json.dumps({split: item["summary"] for split, item in report["splits"].items()}, indent=2)
    )


if __name__ == "__main__":
    main()
