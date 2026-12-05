"""Verify prospective SPY issuer input coverage at declared cutoffs."""

import argparse
import json
from datetime import UTC, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import observe_sector_closes as closes
import observe_sector_distributions as distributions
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule

FIRST_CLOSE = "2026-12-03"
FORMATION_BASELINE = "2026-12-31"
EX_DATES = ("2026-12-18", "2026-12-31")


def latest_close(versions, cutoff):
    return next((row for received, row in reversed(versions) if received <= cutoff), None)


def close_coverage(report, calendar, as_of):
    history = {}
    for day, funds in report["versions"].items():
        received = [(closes.parse_time(row["available_at_utc"]), row) for row in funds["SPY"]]
        history[day] = [(at, row) for at, row in received if at <= as_of]
    close_receipts = sorted(
        (closes.parse_time(at), row)
        for at, row in report.get("successful_receipts", {}).get("SPY", {}).items()
    )
    sessions = list(calendar.itertuples())
    daily = {}
    for completed, following in pairwise(sessions):
        day = str(completed.Index.date())
        cutoff = following.open + timedelta(minutes=2)
        versions = history.get(day, ())
        first_at, first = versions[0] if versions else (None, None)
        selected = latest_close(versions, cutoff)
        last_response = next(
            (
                row
                for at, row in reversed(close_receipts)
                if completed.close <= at <= min(as_of, cutoff)
            ),
            None,
        )
        daily[day] = {
            "cutoff_utc": cutoff.isoformat(),
            "first_receipt_utc": first_at.isoformat() if first_at is not None else None,
            "first_receipt_source_sha256": first["source_sha256"] if first is not None else None,
            "selected_close_by_cutoff": selected,
            "latest_successful_post_close_response_by_cutoff": last_response,
            "latest_post_close_response_status": (
                "no_successful_response"
                if last_response is None
                else "target_close_listed"
                if last_response["session_date_et"] == day
                else "other_session_listed"
            ),
            "status": (
                "observed_by_cutoff"
                if selected is not None
                else "cutoff_pending"
                if as_of < cutoff
                else "unobserved_at_cutoff"
            ),
        }

    formation_cutoff = sessions[-1].open + timedelta(minutes=2)
    required = [day for day in daily if day >= FORMATION_BASELINE]
    formation_closes = {}
    for day in required:
        selected = latest_close(history.get(day, ()), formation_cutoff)
        if selected is not None:
            formation_closes[day] = selected
    return {
        "daily_next_open": daily,
        "january_formation": {
            "cutoff_utc": formation_cutoff.isoformat(),
            "baseline_session_et": FORMATION_BASELINE,
            "required_closes": len(required),
            "observed_by_cutoff": len(formation_closes),
            "selected_closes_by_cutoff": formation_closes,
            "unobserved_sessions_et": sorted(set(required) - formation_closes.keys()),
            "cutoff_elapsed": as_of >= formation_cutoff,
        },
    }


def distribution_coverage(report, calendar, as_of):
    history = report["versions"]["SPY"]
    receipts = {
        distributions.parse_time(at): row
        for at, row in report["successful_receipts"]["SPY"].items()
    }
    receipt_times = sorted(receipts, reverse=True)
    result = {}
    for day in EX_DATES:
        cutoff = calendar.loc[day, "open"] + timedelta(minutes=2)
        visible_at = min(as_of, cutoff)
        last_response = next((receipts[at] for at in receipt_times if at <= visible_at), None)
        last_change = next(
            (
                row
                for row in reversed(history.get(day, ()))
                if distributions.parse_time(row["observed_at_utc"]) <= visible_at
            ),
            None,
        )
        version = None
        if last_change is not None:
            source = receipts[distributions.parse_time(last_change["observed_at_utc"])]
            if source["source_sha256"] != last_change["source_sha256"]:
                raise ValueError(f"SPY distribution version receipt disagrees on {day}")
            version = {**last_change, "source_receipt_sha256": source["source_receipt_sha256"]}
        issuer_record = version["issuer_record"] if version else None
        result[day] = {
            "cutoff_utc": cutoff.isoformat(),
            "observed_by_cutoff": issuer_record is not None,
            "payable_date_seen_by_cutoff": issuer_record["payable_date"] if issuer_record else None,
            "latest_version_receipt_by_cutoff_utc": version["observed_at_utc"] if version else None,
            "cutoff_elapsed": as_of >= cutoff,
            "selected_issuer_version_by_cutoff": version,
            "latest_successful_response_by_cutoff": last_response,
            "issuer_response_status": (
                "distribution_listed"
                if issuer_record is not None
                else "distribution_not_listed"
                if last_response is not None
                else "no_successful_response"
            ),
        }
    return result


def audit(root, as_of, *, include_distributions=True):
    root = _check(root, collection=True)
    calendar = schedule(FIRST_CLOSE, closes.SPY_END)
    cohort = distributions.SPY_SYMBOLS
    close_report = closes.audit(
        checked_path(root / closes.SPY_ARCHIVE), as_of, symbols=cohort, include_receipt_hashes=True
    )
    report = {
        "as_of_utc": close_report["as_of_utc"],
        "successful_close_responses": close_report["successful_observations"],
        "failed_close_responses": close_report["failed_observations"].get("SPY", 0),
        **close_coverage(close_report, calendar, as_of),
    }
    if include_distributions:
        payment_report = distributions.audit(
            checked_path(root / distributions.SPY_ARCHIVE),
            as_of,
            symbols=cohort,
            include_receipts=True,
        )
        report.update(
            successful_distribution_responses=payment_report["successful_observations"]["SPY"],
            failed_distribution_responses=payment_report["failed_observations"].get("SPY", 0),
            december_distribution_ex_dates=distribution_coverage(payment_report, calendar, as_of),
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=closes.parse_time)
    args = parser.parse_args()
    try:
        print(json.dumps(audit(args.root, args.as_of or datetime.now(UTC)), indent=2))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
