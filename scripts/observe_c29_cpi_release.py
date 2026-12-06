"""Measure when the three C29 CPI series appear in the BLS Public Data API."""

import argparse
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import scheduled_publisher_receipts as receipts
from audit_c29_cpi_vintages import rounded_change
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/c29-cpi-release-observer-v1")
BASELINE = Path("data/quarantine/c29-bls-api-preflight-v1/preflight/tmp6gsw_ui9")
BASELINE_SHA256 = "8ae3d66ae243dfd84c54961fea8a228d59b1badbf7f198b346c447638a180e84"
RELEASE_DAY = date(2026, 12, 10)
EASTERN = ZoneInfo("America/New_York")
RELEASE = datetime.combine(RELEASE_DAY, time(8, 30), EASTERN).astimezone(UTC)
SCHEDULE_URL = "https://www.bls.gov/schedule/news_release/cpi.htm"
REFERENCE_MONTH = "2026-11"
MONTHS = tuple(f"2026-{month:02d}" for month in range(1, 12))
SERIES = {"core": "CUSR0000SA0L1E", "goods": "CUSR0000SACL1E", "services": "CUSR0000SASLE"}
SOURCES = {
    name: f"https://api.bls.gov/publicAPI/v2/timeseries/data/{series}?startyear=2026&endyear=2026"
    for name, series in SERIES.items()
}
SLOTS = {
    "minus-1m": RELEASE - receipts.MINUTE,
    "scheduled-release": RELEASE,
    **receipts.release_slots(RELEASE),
    **{f"plus-{lag}m": RELEASE + lag * receipts.MINUTE for lag in (15, 30, 55)},
}
RECOVERY = RELEASE + timedelta(minutes=58)
UNREADABLE = (ArithmeticError, OSError, ValueError, KeyError, TypeError)


def plan():
    return {
        "reference_month": REFERENCE_MONTH,
        "release_date_et": RELEASE_DAY.isoformat(),
        "scheduled_at_utc": RELEASE.isoformat(),
        "schedule_url": SCHEDULE_URL,
        "sources": SOURCES,
        "slots": receipts.slot_plan(SLOTS),
        "recovery_at_utc": RECOVERY.isoformat(),
    }


def api_levels(body, series):
    payload = json.loads(body)
    if payload.get("status") != "REQUEST_SUCCEEDED":
        raise ValueError(f"BLS API request failed for {series}")
    rows = payload["Results"]["series"]
    if len(rows) != 1 or rows[0]["seriesID"] != series:
        raise ValueError(f"BLS API response does not identify {series}")
    levels = {}
    for row in rows[0]["data"]:
        period, value = row["period"], row["value"]
        if row["year"] != "2026" or not re.fullmatch(r"M(0[1-9]|1[0-2])", period):
            raise ValueError(f"Unexpected BLS API observation period for {series}")
        month = f"2026-{period[1:]}"
        if month in levels or not re.fullmatch(r"[0-9]+\.[0-9]{3}", value) or Decimal(value) <= 0:
            raise ValueError(f"Duplicate or invalid BLS API reading for {series} in {month}")
        levels[month] = value
    return levels


def cohort(bodies, months):
    levels = {
        name: api_levels(body, series)
        for (name, series), body in zip(SERIES.items(), bodies, strict=True)
    }
    for name, indexes in levels.items():
        if set(indexes) != set(months):
            latest = max(indexes, default="none")
            raise ValueError(f"BLS {name} edition incomplete for {months[-1]}; latest was {latest}")
    return levels


def load_baseline(root, cutoff):
    folder = checked(root / BASELINE)
    publication = read_timed_report(folder / "observation.json", cutoff)
    if publication is None:
        return None
    raw, available = publication
    if sha256(raw).hexdigest() != BASELINE_SHA256 or available >= RELEASE:
        raise ValueError("C29 baseline digest or pre-release publication clock differs")
    report = json.loads(raw)
    rebuilt = receipts.reconstruct(
        folder,
        SOURCES,
        lambda *bodies: {"levels": cohort(bodies, MONTHS[:-1])},
        UNREADABLE,
    )
    if (
        rebuilt["status"] != "verified"
        or stamp(rebuilt["last_source_received_at_utc"]) > available
        or any(report[key] != value for key, value in rebuilt.items())
    ):
        raise ValueError("C29 baseline differs from the original BLS API receipts")
    return {"available_at_utc": available.isoformat(), "sha256": BASELINE_SHA256, **rebuilt}


def edition(bodies, baseline, *, before_release):
    months = MONTHS[:-1] if before_release else MONTHS
    levels = cohort(bodies, months)
    result = {
        "reference_month": months[-1],
        "levels": levels,
        "baseline_sha256": baseline["sha256"],
    }
    if before_release:
        return result
    result["rate_basis"] = "calculated_from_bls_api_indices"
    result["monthly_change_percent"] = {
        name: {
            month: f"{rounded_change(Decimal(indexes[month]), Decimal(indexes[prior])):z.1f}"
            for prior, month in zip(months[-3:-1], months[-2:], strict=True)
        }
        for name, indexes in levels.items()
    }
    result["revised_from_baseline"] = {
        name: {
            month: {"baseline": old, "observed": levels[name][month]}
            for month, old in values.items()
            if levels[name][month] != old
        }
        for name, values in baseline["levels"].items()
    }
    return result


def reconstruct(folder, start, baseline):
    before_release = start < RELEASE
    report = receipts.reconstruct(
        folder,
        SOURCES,
        lambda *bodies: edition(bodies, baseline, before_release=before_release),
        UNREADABLE,
        start,
    )
    if before_release and stamp(report["last_source_received_at_utc"]) >= RELEASE:
        return {
            key: report[key]
            for key in ("started_at_utc", "last_source_received_at_utc", "receipt_sha256")
        } | {"status": "pre_release_window_crossed"}
    if before_release and report["status"] == "verified":
        report["status"] = "baseline_observed"
    return report


def run_due(folder, baseline, clock):
    captured = []
    for name, start in SLOTS.items():
        if start > clock:
            break
        slot = checked(folder / name)
        if start <= now_utc() < start + receipts.MINUTE:
            try:
                slot.mkdir(mode=0o700, parents=True)
            except FileExistsError:
                pass
            else:
                started = now_utc()
                if start <= started < start + receipts.MINUTE:
                    receipts.capture(slot, SOURCES, started, request)
                    captured.append(name)
        report_path = checked(slot / "observation.json")
        if read_timed_report(report_path, now_utc()) is not None:
            continue
        if all(receipts.receipt_path(slot, name).is_file() for name in SOURCES):
            report = reconstruct(slot, start, baseline)
            if stamp(report["last_source_received_at_utc"]) > now_utc():
                raise ValueError("CPI capture cannot be published before its original receipts")
            publish_timed_report(report_path, report)
    return captured


def readout(folder, baseline, cutoff):
    attempts = receipts.replay(
        folder, cutoff, SLOTS, lambda slot, start: reconstruct(slot, start, baseline)
    )
    first = min(
        (row for row in attempts.values() if row["status"] == "verified"),
        key=lambda row: stamp(row["available_at_utc"]),
        default=None,
    )
    return {
        **plan(),
        "as_of_utc": cutoff.isoformat(),
        "baseline_available_at_utc": baseline["available_at_utc"],
        "baseline_sha256": baseline["sha256"],
        "attempts": attempts,
        "first_observed_edition": first,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "run-due", "status"))
    parser.add_argument("--root", type=Path, required=True)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > clock):
        parser.error("Only status accepts a past or present cutoff")
    try:
        root = _check(args.root, collection=True)
        cutoff = args.as_of or clock
        baseline = load_baseline(root, cutoff)
        folder = checked(root / ARCHIVE / "scheduled" / str(RELEASE_DAY))
        if args.mode == "plan":
            report = {**plan(), "baseline_verified": baseline is not None}
        elif baseline is None:
            report = {**plan(), "status": "baseline_unavailable", "as_of_utc": cutoff.isoformat()}
        elif args.mode == "run-due":
            captures = run_due(folder, baseline, clock)
            report = {**readout(folder, baseline, now_utc()), "started_slots": captures}
        else:
            report = readout(folder, baseline, cutoff)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(baseline is None and args.mode != "status")


if __name__ == "__main__":
    raise SystemExit(main())
