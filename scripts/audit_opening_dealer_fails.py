"""Audit New York Fed nominal Treasury settlement-fail inputs on the XLF calendar."""

import argparse
import json
from bisect import bisect_right
from datetime import UTC, date, datetime, time, timedelta
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import archived_response
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

API = "https://markets.newyorkfed.org/api/pd"
SERIES_BREAK = "SBN2024"
SERIES = {
    "deliver_level": "PDFTD-USTET",
    "receive_level": "PDFTR-USTET",
    "deliver_published_change": "PDFTD-USTETC",
    "receive_published_change": "PDFTR-USTETC",
}
HISTORY = f"{API}/get/{SERIES_BREAK}/timeseries/{'_'.join(SERIES.values())}.json"
ARCHIVE = Path("data/quarantine/opening-dealer-fails-v1")
EASTERN = ZoneInfo("America/New_York")
WEEK = timedelta(weeks=1)


def verify_definitions(body):
    catalog = json.loads(body)["pd"]["timeseries"]
    for label, series in SERIES.items():
        (definition,) = (
            row["description"].casefold()
            for row in catalog
            if row["seriesbreak"] == SERIES_BREAK and row["keyid"] == series
        )
        direction, kind = label.split("_", 1)
        if (
            not definition.startswith("u.s. treasury securities (excluding")
            or f"fails to {direction}" not in definition
            or ("change from previous week" in definition) != (kind == "published_change")
        ):
            raise ValueError(f"Unexpected published definition for {series}")


def fail_weeks(body, start, end, *, latest_export=False):
    labels = {series: label for label, series in SERIES.items()}
    weeks = {}
    for row in json.loads(body)["pd"]["timeseries"]:
        if row["keyid"] not in labels and latest_export:
            continue
        label = labels[row["keyid"]]
        reference = date.fromisoformat(row["asofdate"])
        if not start <= reference <= end:
            continue
        values = weeks.setdefault(reference, {})
        if reference.weekday() != 2 or label in values:
            raise ValueError(f"Unexpected or duplicate Treasury fails value for {reference}")
        value = row["value"]
        values[label] = None if value in {"N/A", "*", ""} else int(value)
        if label.endswith("_level") and values[label] is not None and values[label] < 0:
            raise ValueError(f"Negative Treasury settlement-fail level for {reference}")
    weeks = dict(sorted(weeks.items()))
    first_wednesday = start + timedelta(days=(2 - start.weekday()) % 7)
    last_wednesday = end - timedelta(days=(end.weekday() - 2) % 7)
    if (
        not weeks
        or min(weeks) != first_wednesday
        or max(weeks) != last_wednesday
        or any(values.keys() != SERIES.keys() for values in weeks.values())
    ):
        raise ValueError("Missing Treasury settlement-fail series in the requested weeks")
    if any(right - left != WEEK for left, right in pairwise(weeks)):
        raise ValueError("Treasury settlement-fail reference weeks have a gap")
    return weeks


def nominal_release(reference):
    return datetime.combine(reference + timedelta(days=8), time(16, 15), EASTERN).astimezone(UTC)


def change_checks(weeks, reference):
    current = weeks[reference]
    previous = weeks.get(reference - WEEK, {})
    details = {}
    for key in ("deliver", "receive"):
        earlier = previous.get(f"{key}_level")
        latest, published = current[f"{key}_level"], current[f"{key}_published_change"]
        details[key] = (
            "unavailable"
            if None in (earlier, latest, published)
            else "matches"
            if latest - earlier == published
            else "differs"
        )
    return details


def audit(root, repo, *, fetch=False):
    approved, config_hash = approved_calendar(repo)
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    first, last = approved.index[[0, -1]].date
    folder = checked_path(root / ARCHIVE)
    meta, meta_hash = archived_response(
        checked_path(folder / "definitions.json"),
        f"{API}/list/timeseries.json",
        {},
        fetch=fetch,
        source="New York Fed primary dealer definitions",
    )
    verify_definitions(meta)
    history, history_hash = archived_response(
        checked_path(folder / "series.json"),
        HISTORY,
        {},
        fetch=fetch,
        source="New York Fed primary dealer Treasury fails",
    )
    weeks = fail_weeks(history, first - 3 * WEEK, last)
    clock = [nominal_release(reference) for reference in weeks]
    references = tuple(weeks)
    exchange_days = set(
        schedule((first - 3 * WEEK).isoformat(), (last + WEEK).isoformat()).index.date
    )
    dated = {
        reference.isoformat(): {
            "nominal_release_at_utc": released.isoformat(),
            "nominal_release_date_is_exchange_session": released.astimezone(EASTERN).date()
            in exchange_days,
            "published_changes_agree_with_archived_levels": change_checks(weeks, reference),
        }
        for reference, released in zip(references, clock, strict=True)
    }
    splits = {}
    for split in SPLITS:
        rows = {}
        for session in approved.loc[bounds[split]["start"] : bounds[split]["end"]].itertuples():
            cutoff = session.open + timedelta(minutes=30)
            index = bisect_right(clock, cutoff)
            if not index:
                raise ValueError("Missing lead-in before the first approved XLF opening")
            reference = references[index - 1]
            rows[session.Index.date().isoformat()] = {
                "opening_cutoff_utc": cutoff.isoformat(),
                "reference_wednesday": reference.isoformat(),
                "archive_has_all_four_fields": all(
                    value is not None for value in weeks[reference].values()
                ),
                "reference_age_days": (session.Index.date() - reference).days,
            }
        splits[split] = rows
    return {
        "scope": "nominal_treasury_primary_dealer_settlement_fails_calendar_coverage",
        "experiment_config_sha256": config_hash,
        "source_definitions_sha256": meta_hash,
        "source_series_sha256": history_hash,
        "historical_release_and_local_receipt_times": "unverified",
        "reference_weeks": dated,
        "openings_by_split": splits,
    }


def summary(report):
    return {
        "reference_weeks": len(report["reference_weeks"]),
        "openings_by_split": {
            split: {
                "archived_fields_available_on_nominal_grid": sum(
                    row["archive_has_all_four_fields"] for row in rows.values()
                ),
                "openings": len(rows),
                "distinct_reference_weeks": len(
                    {row["reference_wednesday"] for row in rows.values()}
                ),
            }
            for split, rows in report["openings_by_split"].items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, Path(__file__).resolve().parents[1], fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (ValueError, KeyError, TypeError, OSError, requests.RequestException) as error:
        parser.error(str(error))
    print(json.dumps(summary(report), indent=2))


if __name__ == "__main__":
    main()
