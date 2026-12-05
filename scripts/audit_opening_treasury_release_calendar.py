"""Compare the Fed's scheduled H.15 release clocks with archived Treasury vintages."""

import argparse
import json
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path
from xml.etree.ElementTree import ParseError
from zoneinfo import ZoneInfo

import audit_opening_treasury_curve as treasury
import audit_opening_treasury_vintages as alfred
from alfred_vintage_source import release_dates
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, verify_response

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-treasury-release-calendar-v1")
FED = "https://www.federalreserve.gov/newsevents"
ALFRED_RELEASES = "https://alfred.stlouisfed.org/release/downloaddates"
EASTERN = ZoneInfo("America/New_York")
H15 = "H.15 - Selected Interest Rates"


def release_slots(body, month, *, release_name=H15):
    page = BeautifulSoup(body, "html.parser")
    if (
        not page.title
        or page.title.get_text(strip=True) != f"Federal Reserve Board - Calendar: {month:%B %Y}"
    ):
        raise ValueError(f"Fed release calendar is not for {month:%B %Y}")
    slots = {}
    for row in page.select(".row"):
        name = row.select_one(":scope > .col-xs-7 > p")
        if name is None or name.get_text(" ", strip=True) != release_name:
            continue
        clock = row.select_one(":scope > .col-xs-2 > p")
        dates = row.select_one(":scope > .col-xs-3 > p")
        if clock is None or dates is None:
            raise ValueError(f"Missing {release_name} schedule cells in {month:%B %Y}")
        at = datetime.strptime(clock.get_text(" ", strip=True).replace(".", ""), "%I:%M %p").time()
        for value in dates.get_text(" ", strip=True).split(","):
            day = month.replace(day=int(value))
            if day in slots or day.weekday() >= 5:
                raise ValueError(f"Unexpected or duplicate {release_name} slot on {day}")
            slots[day] = datetime.combine(day, at, EASTERN).astimezone(UTC)
    if not slots:
        raise ValueError(f"Fed calendar has no {release_name} slots in {month:%B %Y}")
    return slots


def monthly_archive(archive, month, *, fetch, release_name=H15):
    path = checked_path(archive / f"fed-{month:%Y-%m}.json")
    urls = (f"{FED}/{month:%Y}-{month:%B}.htm".lower(), f"{FED}/{month:%Y-%m}.htm")
    if path.is_file():
        raw = path.read_bytes()
        records = json.loads(raw)
    else:
        raw = None
        if not fetch:
            raise ValueError(f"Missing {path.name}. Use --fetch to archive Fed release calendars.")
        records = [request(urls[0])]
        if records[0]["http_status"] == 404 and records[0]["error"] is None:
            records.append(request(urls[1]))

    if len(records) not in (1, 2):
        raise ValueError(f"Unexpected number of Fed calendar responses in {path.name}")
    now = now_utc()
    if len(records) == 2:
        prior_body, prior_received = verify_response(records[0], urls[0], now)
        if (
            prior_body is None
            or records[0]["http_status"] != 404
            or records[0]["error"] is not None
            or prior_received > datetime.fromisoformat(records[1]["requested_at_utc"])
        ):
            raise ValueError(f"Fed calendar fallback lacks a preceding 404 in {path.name}")
    response = records[-1]
    body, received = verify_response(response, urls[len(records) - 1], now)
    if body is None or response["http_status"] != 200 or response["error"] is not None:
        raise ValueError(f"Could not verify the Fed calendar for {month:%B %Y}")
    slots = release_slots(body, month, release_name=release_name)
    if raw is None:
        publish(path, records)
        raw = path.read_bytes()
    return slots, {
        "url": response["url"],
        "archive_sha256": sha256(raw).hexdigest(),
        "retrieved_at_utc": received.isoformat(),
        "scheduled_releases": len(slots),
    }


def opening_row(opened, prior_sessions, slots, ordered, latest, versions):
    day = opened.astimezone(EASTERN).date()
    cutoff = opened + timedelta(minutes=30)
    prior = prior_sessions[0]
    check = alfred.opening_check(day, prior, latest, versions)
    position = bisect_right(ordered, prior)
    first_later_slot = slots[ordered[position]] if position < len(ordered) else None
    before = day - alfred.DAY
    lag_evidence = {}
    for lag, effective in enumerate(prior_sessions, start=1):
        complete = all(effective in versions[maturity][before] for maturity in alfred.SERIES)
        treasury_pair = latest.get(effective, {})
        agrees = complete and all(
            versions[maturity][before][effective] == treasury_pair.get(maturity)
            for maturity in alfred.SERIES
        )
        lag_evidence[str(lag)] = {
            "equity_session_et": effective.isoformat(),
            "pair_in_latest_treasury_export": treasury_pair.keys() == alfred.SERIES.keys(),
            "pair_in_prior_calendar_day_vintage": complete,
            "prior_vintage_matches_latest_treasury_pair": agrees,
        }
    return check, {
        "opening_cutoff_utc": cutoff.isoformat(),
        "previous_equity_session_et": prior.isoformat(),
        "opening_date_h15_slot_utc": slots[day].isoformat() if day in slots else None,
        "first_h15_slot_after_previous_equity_session_utc": first_later_slot.isoformat()
        if first_later_slot
        else None,
        "prior_session_pair_in_latest_treasury": len(check["treasury_maturities_present"])
        == len(alfred.SERIES),
        "prior_session_pair_in_opening_date_alfred_vintage": check[
            "opening_date_vintage_pair_present"
        ],
        "prior_session_pair_in_prior_date_alfred_vintage": check["prior_vintage_pair_present"],
        "first_later_h15_slot_after_opening_cutoff": first_later_slot > cutoff
        if first_later_slot
        else None,
        "opening_date_only_alfred_pair_and_h15_slot_after_cutoff": (
            check["opening_date_vintage_pair_present"]
            and not check["prior_vintage_pair_present"]
            and day in slots
            and slots[day] > cutoff
        ),
        "exact_equity_session_lags": lag_evidence,
    }


def summarize(rows):
    no_slot = [day for day, row in rows.items() if row["opening_date_h15_slot_utc"] is None]
    return {
        "opening_sessions": len(rows),
        "opening_dates_without_h15_slot": no_slot,
        "opening_dates_listed_by_alfred_without_board_slot": [
            day for day in no_slot if rows[day]["opening_date_alfred_h15_release_listed"]
        ],
        "opening_dates_with_pair_in_date_vintage_without_board_slot": [
            day for day in no_slot if rows[day]["prior_session_pair_in_opening_date_alfred_vintage"]
        ],
        "opening_date_only_alfred_pairs_with_board_slot_after_cutoff": sum(
            row["opening_date_only_alfred_pair_and_h15_slot_after_cutoff"] for row in rows.values()
        ),
        "prior_date_vintage_pairs_with_first_later_board_slot_before_cutoff": [
            day
            for day, row in rows.items()
            if row["prior_session_pair_in_prior_date_alfred_vintage"]
            and row["first_later_h15_slot_after_opening_cutoff"] is False
        ],
        "exact_equity_session_lags": {
            lag: {
                field: sum(row["exact_equity_session_lags"][lag][field] for row in rows.values())
                for field in (
                    "pair_in_latest_treasury_export",
                    "pair_in_prior_calendar_day_vintage",
                    "prior_vintage_matches_latest_treasury_pair",
                )
            }
            for lag in ("1", "2", "3")
        },
    }


def audit(root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    ranges = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    first, last = calendar.index[[0, -1]].date
    lead_in = first - alfred.OBSERVATION_LOOKBACK
    equity_days = list(schedule(lead_in.isoformat(), last.isoformat()).index.date)
    preceding = {
        day: equity_days[index - 3 : index][::-1]
        for index, day in enumerate(equity_days)
        if index >= 3
    }
    latest, treasury_receipts = treasury.treasury_history(root, lead_in, last - alfred.DAY)
    versions, vintage_receipts = alfred.vintage_history(root, calendar.index.date)
    bound_path = checked_path(root / alfred.ARCHIVE / "coverage.json")
    raw_report = bound_path.read_bytes()
    bound = json.loads(raw_report)
    if (
        bound["experiment_config_sha256"] != config_hash
        or bound["alfred_receipts"] != vintage_receipts
        or bound["treasury_monthly_source_receipts"] != treasury_receipts
    ):
        raise ValueError("Treasury source receipts disagree with the archived vintage report")

    months = tuple(treasury.month_starts(lead_in, last))
    slots, receipts = {}, {}
    archive = checked_path(root / ARCHIVE)
    release_body, release_hash = alfred.archived_response(
        checked_path(archive / "alfred-release-dates.json"),
        ALFRED_RELEASES,
        {"ff": "txt", "rid": "18"},
        fetch=fetch,
        source="ALFRED H.15 release dates",
    )
    alfred_release_days = set(release_dates(release_body, "H.15 Selected Interest Rates"))
    with ThreadPoolExecutor(max_workers=4 if fetch else 1) as pool:
        reports = pool.map(lambda month: monthly_archive(archive, month, fetch=fetch), months)
        for month, (monthly_slots, receipt) in zip(months, reports, strict=True):
            slots.update(monthly_slots)
            receipts[month.strftime("%Y-%m")] = receipt
    ordered = sorted(slots)
    splits = {}
    for split in SPLITS:
        rows = {}
        for session in calendar.loc[ranges[split]["start"] : ranges[split]["end"]].itertuples():
            day = session.Index.date()
            rebuilt, row = opening_row(
                session.open, preceding[day], slots, ordered, latest, versions
            )
            if rebuilt != bound["splits"][split]["opening_checks"][day.isoformat()]:
                raise ValueError(
                    f"Treasury archive no longer reproduces its prior comparison for {day}"
                )
            rows[day.isoformat()] = {
                **row,
                "opening_date_alfred_h15_release_listed": day in alfred_release_days,
            }
        splits[split] = {"summary": summarize(rows), "openings": rows}
    return {
        "scope": "historical_h15_scheduled_release_and_alfred_lag_coverage",
        "experiment_config_sha256": config_hash,
        "original_h15_publication_and_local_receipts": "unverified",
        "original_direct_treasury_publication_and_local_receipts": "unverified",
        "alfred_coverage_sha256": sha256(raw_report).hexdigest(),
        "alfred_release_date_receipt_sha256": release_hash,
        "board_calendar_receipts": receipts,
        "splits": splits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--fetch", action="store_true", help="Archive missing Federal Reserve calendars"
    )
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, Path(__file__).resolve().parents[1], fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "reconciliation.json"), report)
    except (OSError, KeyError, InvalidOperation, ParseError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(
        json.dumps({split: entry["summary"] for split, entry in report["splits"].items()}, indent=2)
    )


if __name__ == "__main__":
    main()
