"""Compare receipt-time coverage of SPY closes and EFFR at the existing opening cutoffs."""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import check_spy_issuer_availability as issuer
import observe_spy_cash_rates as cash
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check


def input_coverage(*, elapsed, close_observed, rate):
    if not elapsed:
        return {"status": "pending", "unobserved_inputs_at_cutoff": None}
    missing = []
    if not close_observed:
        missing.append("issuer_close")
    if rate is None:
        missing.append("effr_observation")
    return {
        "status": "incomplete" if missing else "observed",
        "unobserved_inputs_at_cutoff": missing,
    }


def benchmark_evidence(opening):
    rate = opening["latest_rate_observed"]
    return {
        "latest_observation": {
            key: rate[key] for key in ("effective_date", "available_at_utc", "source_sha256")
        }
        if rate is not None
        else None,
        "calendar_day_age": opening["calendar_day_age"],
        "same_day_responses_by_cutoff": opening["same_day_responses_by_cutoff"],
    }


def combine_coverage(issuer_report, cash_report):
    close_by_cutoff = {
        row["cutoff_utc"]: (session, row)
        for session, row in issuer_report["daily_next_open"].items()
    }
    cash_openings = cash_report["openings"]
    cash_by_cutoff = {row["cutoff_utc"]: row for row in cash_openings.values()}
    if issuer_report["as_of_utc"] != cash_report["as_of_utc"] or (
        close_by_cutoff.keys() != cash_by_cutoff.keys()
        or len(close_by_cutoff) != len(issuer_report["daily_next_open"])
        or len(cash_by_cutoff) != len(cash_openings)
    ):
        raise ValueError(
            "SPY issuer and EFFR audits must cover the same cutoffs and evidence clock"
        )

    daily = {}
    for day, opening in cash_openings.items():
        cutoff = opening["cutoff_utc"]
        closed_session, close = close_by_cutoff[cutoff]
        daily[day] = {
            "cutoff_utc": cutoff,
            **input_coverage(
                elapsed=opening["cutoff_elapsed"],
                close_observed=close["status"] == "observed_by_cutoff",
                rate=opening["latest_rate_observed"],
            ),
            "previous_close": {"session_et": closed_session, **close},
            "effr": benchmark_evidence(opening),
        }

    formation = issuer_report["january_formation"]
    opening = cash_by_cutoff[formation["cutoff_utc"]]
    return {
        "scope": "spy_monthly_issuer_close_and_effr_coverage",
        "as_of_utc": issuer_report["as_of_utc"],
        "daily_openings": daily,
        "january_formation": {
            **formation,
            **input_coverage(
                elapsed=formation["cutoff_elapsed"],
                close_observed=formation["observed_by_cutoff"] == formation["required_closes"],
                rate=opening["latest_rate_observed"],
            ),
            "effr": benchmark_evidence(opening),
        },
    }


def audit(root, as_of):
    root = _check(root, collection=True)
    if not root.is_dir():
        raise ValueError("Expected an existing forward archive")
    return combine_coverage(
        issuer.audit(root, as_of, include_distributions=False),
        cash.audit(checked_path(root / cash.ARCHIVE), as_of),
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=cash.parse_time)
    args = parser.parse_args()
    now = datetime.now(UTC)
    at = args.as_of or now
    if at > now:
        parser.error("The archive check requires a current or earlier clock")
    try:
        print(json.dumps(audit(args.root, at), indent=2))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
