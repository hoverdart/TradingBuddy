"""Compare the SLOOS release schedule with prior-date ALFRED coverage."""

import argparse
import json
import re
import subprocess
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import Path

import audit_opening_sloos as sloos
import audit_opening_treasury_release_calendar as fed_calendar
import requests
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-sloos-release-clock-v1")
DOCUMENTS = "https://www.federalreserve.gov/data/documents"
SURVEY = "Senior Loan Officer Opinion Survey on Bank Lending Practices"
RELEASE_CLOCK = re.compile(
    r"For release at (\d{1,2}:\d{2} [ap]\.m\.) ET ([A-Za-z]+ \d{1,2}, \d{4})\b"
)


def cover_clock(text: str, survey: date) -> datetime:
    cover = " ".join(text.split())
    matches = RELEASE_CLOCK.findall(cover)
    if len(matches) != 1 or f"{survey:%B %Y} {SURVEY}" not in cover:
        raise ValueError(f"SLOOS cover has no unique release clock for {survey:%B %Y}")
    clock, day = matches[0]
    return (
        datetime.strptime(f"{day} {clock.replace('.', '')}", "%B %d, %Y %I:%M %p")
        .replace(tzinfo=fed_calendar.EASTERN)
        .astimezone(UTC)
    )


def cover_evidence(folder: Path, survey: date, *, fetch: bool):
    path = checked_path(folder / f"board-cover-{survey:%Y%m}.json")
    url = f"{DOCUMENTS}/sloos-{survey:%Y%m}.pdf"
    raw = path.read_bytes() if path.is_file() else None
    if raw is None and not fetch:
        raise ValueError(f"Missing {path.name}. Use --fetch to retain the Board survey PDF.")
    receipt = request(url) if raw is None else json.loads(raw)
    body, received = verify_response(receipt, url, now_utc())
    if (
        body is None
        or receipt["http_status"] != 200
        or receipt["error"] is not None
        or not body.startswith(b"%PDF-")
    ):
        raise ValueError(f"Could not verify the Board survey PDF for {survey:%B %Y}")
    text = subprocess.run(
        ["pdftotext", "-f", "1", "-l", "1", "-layout", "-", "-"],
        input=body,
        capture_output=True,
        check=True,
        timeout=15,
    ).stdout.decode("utf-8")
    scheduled = cover_clock(text, survey)
    if scheduled > received:
        raise ValueError(f"Board PDF receipt precedes its scheduled release for {survey:%B %Y}")
    if raw is None:
        publish(path, receipt)
        raw = path.read_bytes()
    return scheduled, {
        "url": url,
        "pdf_sha256": sha256(body).hexdigest(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "retrospective_body_received_at_utc": received.isoformat(),
    }


def first_paired_vintage(board_date, editions):
    for offset, field in enumerate(("alfred_on_board_date", "alfred_day_after")):
        vintage = (board_date + timedelta(days=offset)).isoformat()
        if all(
            row["crosschecked_date_et"] is not None
            and row["crosschecked_date_et"] <= vintage
            and row[field] is not None
            and Decimal(row[field]) == Decimal(row["board_chart_percent"])
            for row in editions
        ):
            return vintage
    return None


def edition_evidence(root, folder, standards, demand, *, fetch):
    survey = date.fromisoformat(standards["survey_label_month"])
    board_fields = (
        "survey_label_month",
        "board_table_update_date_et",
        "board_chart_update_date_et",
        "board_receipts_sha256",
    )
    if any(standards[field] != demand[field] for field in board_fields):
        raise ValueError(f"Demand and standards use different SLOOS editions for {survey}")
    board_date = date.fromisoformat(standards["board_table_update_date_et"])
    cover, cover_source = cover_evidence(folder, survey, fetch=fetch)
    slots, calendar_source = fed_calendar.monthly_archive(
        checked_path(root / fed_calendar.ARCHIVE),
        board_date.replace(day=1),
        fetch=fetch,
        release_name=f"{SURVEY} (SLOOS)",
    )
    if (
        cover.astimezone(fed_calendar.EASTERN).date() != board_date
        or standards["board_chart_update_date_et"] != board_date.isoformat()
        or slots != {board_date: cover}
    ):
        raise ValueError(f"The Board PDF, calendar and survey pages disagree for {survey}")
    dates = {
        sloos.STANDARDS.series: standards["crosschecked_date_et"],
        sloos.DEMAND.series: demand["crosschecked_date_et"],
    }
    return {
        "survey_label_month": survey.isoformat(),
        "scheduled_release_at_utc": cover.isoformat(),
        "scheduled_release_date_et": board_date.isoformat(),
        "board_cover": cover_source,
        "board_calendar": calendar_source,
        "first_matching_alfred_date_et": dates,
        "first_date_with_both_series_et": first_paired_vintage(board_date, (standards, demand)),
        "original_local_receipt_at_utc": None,
    }


def opening_rows(calendar, editions):
    clocks = [datetime.fromisoformat(edition["scheduled_release_at_utc"]) for edition in editions]
    if clocks != sorted(set(clocks)):
        raise ValueError("SLOOS release clocks must be unique and chronological")
    daily = {edition["scheduled_release_date_et"]: edition for edition in editions}
    result = {}
    for session in calendar.itertuples():
        day = session.Index.date().isoformat()
        cutoff = session.open + timedelta(minutes=30)
        index = bisect_right(clocks, cutoff) - 1
        prior = editions[index] if index >= 0 else None
        scheduled_today = daily.get(day)
        vintage_date = prior["first_date_with_both_series_et"] if prior else None
        result[day] = {
            "opening_cutoff_utc": cutoff.isoformat(),
            "latest_scheduled_edition": prior["survey_label_month"] if prior else None,
            "latest_scheduled_edition_pair_date_et": vintage_date,
            "latest_scheduled_edition_prior_date_pair": vintage_date is not None
            and vintage_date < day,
            "same_day_release_after_cutoff": scheduled_today is not None
            and cutoff < datetime.fromisoformat(scheduled_today["scheduled_release_at_utc"]),
            "same_day_edition_pair_in_dated_vintage": scheduled_today is not None
            and scheduled_today["first_date_with_both_series_et"] == day,
        }
    return result


def audit(root: Path, repo: Path, *, fetch: bool):
    calendar, config_hash = approved_calendar(repo)
    folder = checked_path(root / ARCHIVE)
    parents, receipts = {}, {}
    for measure in (sloos.STANDARDS, sloos.DEMAND):
        report_path = checked_path(root / sloos.ARCHIVE / measure.report_name)
        report = sloos.audit(root, repo, measure=measure, fetch=fetch)
        publish(report_path, report)
        raw = report_path.read_bytes()
        if json.loads(raw) != report or report["experiment_config_sha256"] != config_hash:
            raise ValueError(f"SLOOS report binding disagrees for {measure.series}")
        parents[measure.series] = report
        receipts[measure.series] = sha256(raw).hexdigest()
    standards, demand = (parents[measure.series] for measure in (sloos.STANDARDS, sloos.DEMAND))
    paired = zip(standards["editions"], demand["editions"], strict=True)
    with ThreadPoolExecutor(max_workers=4) as pool:
        editions = list(
            pool.map(lambda pair: edition_evidence(root, folder, *pair, fetch=fetch), paired)
        )
    all_openings = opening_rows(calendar, editions)
    splits = {}
    for split in SPLITS:
        openings = {day: all_openings[day] for day in standards["splits"][split]["openings"]}
        splits[split] = {
            "openings": openings,
            "summary": {
                "openings_checked": len(openings),
                "prior_date_pairs": sum(
                    row["latest_scheduled_edition_prior_date_pair"] for row in openings.values()
                ),
                "same_day_releases_after_opening": [
                    day for day, row in openings.items() if row["same_day_release_after_cutoff"]
                ],
                "dated_vintage_pair_on_later_release_days": [
                    day
                    for day, row in openings.items()
                    if row["same_day_release_after_cutoff"]
                    and row["same_day_edition_pair_in_dated_vintage"]
                ],
                "elapsed_board_slot_without_prior_date_pair": [
                    day
                    for day, row in openings.items()
                    if row["latest_scheduled_edition"]
                    and not row["latest_scheduled_edition_prior_date_pair"]
                ],
            },
        }
    return {
        "scope": "sloos_scheduled_release_and_dated_archive_coverage_only",
        "experiment_config_sha256": config_hash,
        "survey_coverage_report_sha256": receipts,
        "editions": editions,
        "splits": splits,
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
    except (
        IndexError,
        InvalidOperation,
        KeyError,
        OSError,
        ValueError,
        requests.RequestException,
        subprocess.SubprocessError,
    ) as error:
        parser.error(str(error))
    print(
        json.dumps({split: item["summary"] for split, item in report["splits"].items()}, indent=2)
    )


if __name__ == "__main__":
    main()
