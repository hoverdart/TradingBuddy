"""Compare each eligible H.8 opening edition with the prior-date ALFRED vintage."""

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from itertools import batched
from pathlib import Path

import requests
from alfred_vintage_source import BATCH_SIZE, vintage_observations, vintage_request
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_opening_h8_bank_credit import board_editions, opening_coverage, release_evidence
from audit_opening_h41_liquidity import ALFRED_METADATA, UNITS_TO_MILLIONS, vintage_units
from audit_spy_cash_rate_coverage import ALFRED, archived_response
from check_forward_coverage import DEFAULT_ROOT
from h8_source import ARCHIVE, WEEK
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

SERIES = {"commercial_and_industrial_loans": "TOTCI", "deposits": "DPSACBW027SBOG"}
DAY = timedelta(days=1)
BOARD_PRECISION = Decimal("0.1")


def vintage_histories(folder, required, *, fetch):
    vintages = sorted(required)
    jobs = [
        (series, chunk) for series in SERIES.values() for chunk in batched(vintages, BATCH_SIZE)
    ]

    def batch(job):
        series, chunk = job
        start, end = min(required[day] for day in chunk), chunk[-1]
        name = f"{series}-{chunk[0]}-to-{end}"
        body, digest = archived_response(
            checked_path(folder / f"{name}.json"),
            ALFRED,
            vintage_request(series, chunk, start, end),
            fetch=fetch,
            source=f"ALFRED H.8 {series}",
        )
        return series, name, digest, vintage_observations(body, series, chunk, start, end)

    histories = {series: {} for series in SERIES.values()}
    receipts = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        for series, name, digest, rows in pool.map(batch, jobs):
            histories[series].update(rows)
            receipts[name] = digest
    return histories, receipts


def compare_vintage(weeks, vintage, histories, units):
    latest = max(weeks)
    values = {}
    for leg, series in SERIES.items():
        (unit,) = (name for start, end, name in units[series] if start <= vintage <= end)
        rows = histories[series][vintage]
        observed = {}
        for label, week in (("latest", latest), ("previous", latest - WEEK)):
            value = rows.get(week)
            if value is None:
                observed[label] = "missing"
                continue
            in_billions = value * UNITS_TO_MILLIONS[unit] / 1000
            rounded = in_billions.quantize(BOARD_PRECISION, rounding=ROUND_HALF_UP)
            observed[label] = "matches" if rounded == weeks[week][leg] else "differs"
        values[leg] = observed
    if all(set(leg_status.values()) == {"matches"} for leg_status in values.values()):
        status = "matches"
    elif any("differs" in leg_status.values() for leg_status in values.values()):
        status = "differs"
    else:
        status = "missing"
    return {"vintage_date": vintage.isoformat(), "status": status, "levels": values}


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    first, last = calendar.index[[0, -1]].date
    documents, index_hash = board_editions(root, first, last)
    evidence = release_evidence(documents)
    folder = checked_path(root / ARCHIVE / "alfred-vintages")

    metadata, units = {}, {}
    for series in SERIES.values():
        body, digest = archived_response(
            checked_path(folder / f"{series}-metadata.json"),
            ALFRED_METADATA,
            {"seid": series},
            fetch=fetch,
            source=f"ALFRED H.8 {series} units",
        )
        units[series] = vintage_units(body, series)
        metadata[series] = {"metadata_sha256": digest, "unit_periods": units[series]}

    splits = {
        split: opening_coverage(calendar, bounds[split], tuple(documents), evidence)["openings"]
        for split in SPLITS
    }
    required = {day: max(weeks) - WEEK for day, (weeks, _) in documents.items()}
    for openings in splits.values():
        for day, row in openings.items():
            vintage = date.fromisoformat(day) - DAY
            released = date.fromisoformat(row["board_release_date_et"])
            previous_week = date.fromisoformat(evidence[released]["previous_wednesday"])
            required[vintage] = min(required.get(vintage, previous_week), previous_week)
    histories, receipts = vintage_histories(folder, required, fetch=fetch)
    releases = {
        day.isoformat(): {
            **evidence[day],
            "release_date_agreement": compare_vintage(weeks, day, histories, units),
        }
        for day, (weeks, _) in documents.items()
    }
    for openings in splits.values():
        for day, row in openings.items():
            released = date.fromisoformat(row["board_release_date_et"])
            weeks, _ = documents[released]
            row["prior_calendar_date_agreement"] = compare_vintage(
                weeks, date.fromisoformat(day) - DAY, histories, units
            )
    return {
        "scope": "xlf_opening_h8_alfred_prior_date_corroboration",
        "experiment_config_sha256": config_hash,
        "board_release_index_receipt_sha256": index_hash,
        "original_local_receipts_by_opening": "unverified",
        "alfred_metadata": metadata,
        "alfred_receipts": receipts,
        "board_releases": releases,
        "splits": splits,
    }


def summary(report):
    return {
        "board_edition_agreement_on_release_date": dict(
            Counter(
                row["release_date_agreement"]["status"] for row in report["board_releases"].values()
            )
        ),
        "prior_date_agreement_by_split": {
            split: {
                "all_openings": dict(
                    Counter(
                        row["prior_calendar_date_agreement"]["status"] for row in openings.values()
                    )
                ),
                "full_sessions": dict(
                    Counter(
                        row["prior_calendar_date_agreement"]["status"]
                        for row in openings.values()
                        if row["full_session"]
                    )
                ),
            }
            for split, openings in report["splits"].items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Archive absent ALFRED vintages")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, Path(__file__).resolve().parents[1], fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "alfred-vintage-coverage.json"), report)
    except (InvalidOperation, KeyError, OSError, ValueError, requests.RequestException) as error:
        parser.error(str(error))
    print(json.dumps(summary(report), indent=2))


if __name__ == "__main__":
    main()
