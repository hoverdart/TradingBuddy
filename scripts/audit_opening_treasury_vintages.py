"""Check prior-equity-session Treasury pairs against dated ALFRED H.15 vintages."""

import argparse
import csv
import json
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import StringIO
from itertools import batched, pairwise
from pathlib import Path
from xml.etree.ElementTree import ParseError

from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_opening_treasury_curve import ARCHIVE as TREASURY_ARCHIVE
from audit_opening_treasury_curve import treasury_history
from audit_spy_cash_rate_coverage import ALFRED, OBSERVATION_LOOKBACK, archived_response
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-treasury-alfred-vintages-v1")
SERIES = {"2y": "DGS2", "10y": "DGS10"}
DAY = timedelta(days=1)
BATCH_SIZE = 12  # The public graph silently truncates larger and mixed-series requests.


def vintage_request(series, vintages, start, end):
    return {
        "id": ",".join([series] * len(vintages)),
        "cosd": ",".join([start.isoformat()] * len(vintages)),
        "coed": ",".join([end.isoformat()] * len(vintages)),
        "vintage_date": ",".join(day.isoformat() for day in vintages),
    }


def vintage_yields(body, series, vintages, start, end):
    rows = csv.reader(StringIO(body.decode("utf-8-sig")))
    expected = ["observation_date", *(f"{series}_{d:%Y%m%d}" for d in vintages)]
    if next(rows, None) != expected:
        raise ValueError(f"ALFRED did not return every requested {series} vintage in order")
    versions, seen = {vintage: {} for vintage in vintages}, set()
    for observed_date, *rates in rows:
        observed = date.fromisoformat(observed_date)
        if observed in seen or not start <= observed <= end or len(rates) != len(vintages):
            raise ValueError(f"Duplicate or malformed {series} row on {observed}")
        seen.add(observed)
        for vintage, rate in zip(vintages, rates, strict=True):
            if rate in ("", "."):
                continue
            value = Decimal(rate)
            if observed > vintage or not value.is_finite():
                raise ValueError(
                    f"Invalid {series} observation on {observed} for vintage {vintage}"
                )
            versions[vintage][observed] = value
    return versions


def opening_check(day, prior, history, versions):
    def snapshot(vintage):
        return {
            maturity: versions[maturity][vintage][prior]
            for maturity in SERIES
            if prior in versions[maturity][vintage]
        }

    before, same = snapshot(day - DAY), snapshot(day)
    reference = history.get(prior, {})
    return {
        "prior_equity_session_et": prior.isoformat(),
        "prior_calendar_vintage": (day - DAY).isoformat(),
        "treasury_maturities_present": list(reference),
        "prior_vintage_maturities_present": list(before),
        "opening_date_vintage_maturities_present": list(same),
        "prior_vintage_pair_present": before.keys() == SERIES.keys(),
        "opening_date_vintage_pair_present": same.keys() == SERIES.keys(),
        "opening_date_vintage_includes_opening_session_maturities": [
            maturity for maturity in SERIES if day in versions[maturity][day]
        ],
        "changed_between_vintages": [
            name
            for name in SERIES
            if name in before and name in same and before[name] != same[name]
        ],
        "prior_vintage_disagrees_with_treasury": [
            name
            for name in SERIES
            if name in before and name in reference and before[name] != reference[name]
        ],
        "opening_date_vintage_disagrees_with_treasury": [
            name
            for name in SERIES
            if name in same and name in reference and same[name] != reference[name]
        ],
    }


def summary(openings):
    return {
        "opening_sessions": len(openings),
        "required_pairs_in_latest_treasury_export": sum(
            len(row["treasury_maturities_present"]) == len(SERIES) for row in openings.values()
        ),
        "required_pairs_in_prior_calendar_vintage": sum(
            row["prior_vintage_pair_present"] for row in openings.values()
        ),
        "required_pairs_in_opening_date_vintage": sum(
            row["opening_date_vintage_pair_present"] for row in openings.values()
        ),
        "required_pairs_only_in_opening_date_vintage": sum(
            row["opening_date_vintage_pair_present"] and not row["prior_vintage_pair_present"]
            for row in openings.values()
        ),
        "opening_dates_with_opening_session_values_in_same_day_vintage": [
            day
            for day, row in openings.items()
            if row["opening_date_vintage_includes_opening_session_maturities"]
        ],
        "required_value_changes_between_vintages": [
            day for day, row in openings.items() if row["changed_between_vintages"]
        ],
        "opening_date_vintage_disagreement_dates": [
            day
            for day, row in openings.items()
            if row["opening_date_vintage_disagrees_with_treasury"]
        ],
    }


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    first, last = calendar.index[[0, -1]].date
    start = first - OBSERVATION_LOOKBACK
    equity = schedule(start.isoformat(), last.isoformat()).index.date
    preceding = {day: prior for prior, day in pairwise(equity)}
    treasury, treasury_receipts = treasury_history(root, start, last - DAY)
    treasury_report_path = checked_path(root / TREASURY_ARCHIVE / "coverage.json")
    treasury_report_bytes = treasury_report_path.read_bytes()
    treasury_report = json.loads(treasury_report_bytes)
    if (
        treasury_report["experiment_config_sha256"] != config_hash
        or treasury_report["monthly_sources"] != treasury_receipts
    ):
        raise ValueError("Latest Treasury comparison does not match the archived coverage report")

    versions = {maturity: {} for maturity in SERIES}
    receipts = {}
    vintages = sorted({vintage for day in calendar.index.date for vintage in (day - DAY, day)})
    for chunk in batched(vintages, BATCH_SIZE):
        lower, upper = chunk[0] - OBSERVATION_LOOKBACK, chunk[-1]
        for maturity, series in SERIES.items():
            name = f"alfred-{series}-{chunk[0]}-to-{chunk[-1]}"
            body, receipts[name] = archived_response(
                checked_path(root / ARCHIVE / f"{name}.json"),
                ALFRED,
                vintage_request(series, chunk, lower, upper),
                fetch=fetch,
                source=f"ALFRED {series}",
            )
            versions[maturity].update(vintage_yields(body, series, chunk, lower, upper))

    openings = {
        split: {
            day.isoformat(): opening_check(day, preceding[day], treasury, versions)
            for day in calendar.loc[bounds[split]["start"] : bounds[split]["end"]].index.date
        }
        for split in SPLITS
    }
    return {
        "scope": "historical_treasury_alfred_calendar_vintage_coverage_only",
        "experiment_config_sha256": config_hash,
        "source_series": SERIES,
        "vintage_resolution": "calendar_date_only",
        "original_local_receipt_times": "unverified",
        "treasury_coverage_report_sha256": sha256(treasury_report_bytes).hexdigest(),
        "treasury_monthly_source_receipts": treasury_receipts,
        "alfred_receipts": receipts,
        "splits": {
            name: {**summary(openings[name]), "opening_checks": openings[name]} for name in SPLITS
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--fetch", action="store_true", help="Collect missing ALFRED vintage batches"
    )
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        repo = Path(__file__).resolve().parents[1]
        report = audit(root, repo, fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (InvalidOperation, KeyError, OSError, ParseError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                name: {k: v for k, v in values.items() if k != "opening_checks"}
                for name, values in report["splits"].items()
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
