"""Compare candidate SOFR and EFFR dates against dated ALFRED vintages."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from decimal import InvalidOperation
from hashlib import sha256
from itertools import batched
from pathlib import Path

import requests
from alfred_vintage_source import BATCH_SIZE, vintage_observations, vintage_request
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_opening_funding_basis import ARCHIVE as NY_FED_ARCHIVE
from audit_opening_funding_basis import SOURCES, latest_earlier
from audit_spy_cash_rate_coverage import ALFRED, OBSERVATION_LOOKBACK, archived_response
from check_forward_coverage import DEFAULT_ROOT
from effr_source import current_rows
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-funding-alfred-vintages-v1")
DAY = timedelta(days=1)


def ny_fed_history(root, config_hash, start, end):
    folder = root / NY_FED_ARCHIVE
    raw = checked_path(folder / "coverage.json").read_bytes()
    baseline = json.loads(raw)
    params = {"startDate": str(start), "endDate": str(end), "type": "rate"}
    if baseline["experiment_config_sha256"] != config_hash or baseline["request"] != params:
        raise ValueError("New York Fed comparison does not match the approved date scope")
    histories = {}
    for name, url in SOURCES.items():
        body, digest = archived_response(
            checked_path(folder / f"{name}.json"), url, params, fetch=False, source=name
        )
        if digest != baseline["sources"][name]["receipts_sha256"]:
            raise ValueError(f"New York Fed comparison does not match the archived {name} export")
        histories[name] = current_rows(body, start, end, rate_type=name)
    return histories, sha256(raw).hexdigest()


def vintage_history(root, opening_days, *, fetch=False):
    vintages = sorted({vintage for day in opening_days for vintage in (day - DAY, day)})
    batches = [(name, chunk) for chunk in batched(vintages, BATCH_SIZE) for name in SOURCES]
    versions = {name: {} for name in SOURCES}
    receipts = {}

    def read_batch(batch):
        name, chunk = batch
        lower, upper = chunk[0] - OBSERVATION_LOOKBACK, chunk[-1]
        receipt = f"alfred-{name}-{chunk[0]}-to-{chunk[-1]}"
        path = checked_path(root / ARCHIVE / f"{receipt}.json")
        body, digest = archived_response(
            path,
            ALFRED,
            vintage_request(name, chunk, lower, upper),
            fetch=fetch,
            source=f"ALFRED {name}",
        )
        return name, receipt, digest, vintage_observations(body, name, chunk, lower, upper)

    with ThreadPoolExecutor(max_workers=4) as pool:
        for name, receipt, digest, observations in pool.map(read_batch, batches):
            receipts[receipt] = digest
            versions[name].update(observations)
    return versions, receipts


def vintage_pair(vintage, observations, target_dates, histories):
    dates = {
        name: max((day for day in rows if day < vintage), default=None)
        for name, rows in observations.items()
    }
    matched = dates["SOFR"] is not None and dates["SOFR"] == dates["EFFR"]
    return {
        "vintage_date": str(vintage),
        "latest_effective_dates": {
            name: str(day) if day is not None else None for name, day in dates.items()
        },
        "latest_effective_dates_match": matched,
        "latest_pair_matches_ny_fed_export_dates": matched and dates == target_dates,
        "same_as_vintage_effective_dates_excluded": [
            name for name, rows in observations.items() if vintage in rows
        ],
        "different_values_from_ny_fed_export_at_latest_date": [
            name
            for name, day in dates.items()
            if day in histories[name] and observations[name][day] != histories[name][day][0]
        ],
    }


def opening_check(day, histories, observed_dates, vintages):
    target = {name: latest_earlier(dates, day) for name, dates in observed_dates.items()}
    snapshots = {}
    for label, vintage in (("prior_calendar_date", day - DAY), ("opening_calendar_date", day)):
        observations = {name: vintages[name][vintage] for name in SOURCES}
        snapshots[label] = vintage_pair(vintage, observations, target, histories)
    return {
        "latest_ny_fed_export_effective_dates": {
            name: str(date) if date else None for name, date in target.items()
        },
        "latest_ny_fed_export_dates_match": target["SOFR"] is not None
        and target["SOFR"] == target["EFFR"],
        **snapshots,
    }


def summarize(openings):
    before = "prior_calendar_date"
    same = "opening_calendar_date"
    matched = "latest_pair_matches_ny_fed_export_dates"
    return {
        "opening_sessions": len(openings),
        "latest_ny_fed_export_dates_match": sum(
            row["latest_ny_fed_export_dates_match"] for row in openings.values()
        ),
        "expected_pair_in_prior_date_vintage": sum(
            row[before][matched] for row in openings.values()
        ),
        "expected_pair_in_opening_date_vintage": sum(
            row[same][matched] for row in openings.values()
        ),
        "expected_pair_only_in_opening_date_vintage": sum(
            row[same][matched] and not row[before][matched] for row in openings.values()
        ),
        "opening_vintage_latest_value_disagreement_dates": [
            day
            for day, row in openings.items()
            if row[same]["different_values_from_ny_fed_export_at_latest_date"]
        ],
        "opening_vintage_effective_date_mismatch_dates": [
            day for day, row in openings.items() if not row[same]["latest_effective_dates_match"]
        ],
    }


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    first, last = calendar.index[[0, -1]].date
    history, baseline_digest = ny_fed_history(
        root, config_hash, first - OBSERVATION_LOOKBACK, last - DAY
    )
    vintages, receipts = vintage_history(root, calendar.index.date, fetch=fetch)
    observed_dates = {name: sorted(rows) for name, rows in history.items()}
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    splits = {}
    for split in SPLITS:
        findings = {}
        for session in calendar.loc[bounds[split]["start"] : bounds[split]["end"]].itertuples():
            day = session.Index.date()
            findings[str(day)] = {
                "opening_cutoff_utc": (session.open + timedelta(minutes=30)).isoformat(),
                **opening_check(day, history, observed_dates, vintages),
            }
        splits[split] = {"summary": summarize(findings), "openings": findings}
    return {
        "scope": "historical_xlf_funding_pair_calendar_vintage_coverage_only",
        "experiment_config_sha256": config_hash,
        "vintage_resolution": "calendar_date_only",
        "original_morning_receipt_times": "unverified",
        "ny_fed_coverage_report_sha256": baseline_digest,
        "alfred_receipts": receipts,
        "splits": splits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true", help="Archive missing ALFRED vintages")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, Path(__file__).resolve().parents[1], fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (
        InvalidOperation,
        KeyError,
        OSError,
        TypeError,
        ValueError,
        requests.RequestException,
    ) as error:
        parser.error(str(error))
    print(
        json.dumps({name: split["summary"] for name, split in report["splits"].items()}, indent=2)
    )


if __name__ == "__main__":
    main()
