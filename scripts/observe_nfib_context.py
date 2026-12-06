"""Retain the NFIB editions that share the December 8 productivity research day."""

import argparse
import json
import re
from datetime import UTC, date, datetime, time
from io import BytesIO
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import urlsplit

import observe_productivity_release as productivity
import scheduled_publisher_receipts as receipts
from audit_eia_crude_inventory import EASTERN
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response
from pypdf import PdfReader

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

PORTAL = "https://www.nfib-sbet.org/"
INDEX = "https://api.nfib-sbet.org/rest/sbetdb/sbet_config"
HEADER = {"X-DreamFactory-Application-Name": "sbet"}
RELATIVE = Path("nfib-context")
MONTH = date(2026, 11, 1)
CONTROL = date(2026, 10, 1)
JOBS_DATE = date(2026, 12, 3)
RELEASE = datetime.combine(productivity.REVISED, time(6), EASTERN).astimezone(UTC)
FULL_SLOTS = {
    **receipts.release_slots(RELEASE),
    "before-bls": datetime.combine(productivity.REVISED, time(8, 26), EASTERN).astimezone(UTC),
    "before-open": datetime.combine(productivity.REVISED, time(9, 26), EASTERN).astimezone(UTC),
}
JOBS_URL = {
    CONTROL: "https://www.nfib.com/wp-content/uploads/2026/11/NFIB-October-2026-Jobs-Report.pdf",
    MONTH: "https://www.nfib.com/wp-content/uploads/2026/12/NFIB-November-2026-Jobs-Report.pdf",
}
TABLE_FIELDS = {
    "real_sales_expectations": "Expect Real Sales Higher (net)",
    "hiring_plans": "Plans to Increase Employment (net)",
    "job_openings": "Current Job Openings",
}
UNREADABLE = productivity.UNREADABLE


def plan():
    return {
        "scope": "c25_nfib_competing_release_v1",
        "reference_month": f"{MONTH:%Y-%m}",
        "release_date_et": productivity.REVISED.isoformat(),
        "scheduled_at_utc": RELEASE.isoformat(),
        "index": INDEX,
        "slots": receipts.slot_plan(FULL_SLOTS),
    }


def index_edition(body, month):
    (row,) = json.loads(body)["record"]
    if (row["currentYear"], row["currentMonth"]) != (month.year, month.month):
        raise ValueError("NFIB currently published month differs from the expected edition")
    survey = row["currentSurvey"]
    url = urlsplit(row["sbetReportURL"])
    if (
        type(survey) is not int
        or survey <= 0
        or url.scheme != "https"
        or url.netloc != "www.nfib.com"
        or url.query
        or url.fragment
        or re.fullmatch(r"/wp-content/uploads/\d{4}/\d{2}/[A-Za-z0-9._-]+\.pdf", url.path) is None
    ):
        raise ValueError("NFIB configuration points outside its public PDF archive")
    return {"reference_month": f"{month:%Y-%m}", "survey_number": survey, "pdf_url": url.geturl()}


def cover_lines(body):
    page = PdfReader(BytesIO(body)).pages[0]
    return [
        " ".join(line.split()).replace("−", "-")
        for line in page.extract_text(
            extraction_mode="layout", layout_mode_space_vertically=False
        ).splitlines()
        if line.strip()
    ]


def full_report(body, month):
    lines = cover_lines(body)
    cover = " ".join(lines)
    heading = (
        "Seasonally Change from Contribution to "
        "Index Component Adjusted Level Last Month Index Change"
    )
    if (
        not cover.startswith(f"{month:%B %Y} NFIB SMALL BUSINESS ECONOMIC TRENDS ")
        or "SMALL BUSINESS OPTIMISM INDEX COMPONENTS" not in lines
        or heading not in cover
    ):
        raise ValueError("NFIB PDF month, report title or table units disagree")
    result = {}
    for field, label in TABLE_FIELDS.items():
        matches = [
            match
            for line in lines
            if (
                match := re.fullmatch(
                    rf"{re.escape(label)} ([-+]?\d+)% ([-+]?\d+) (\*|[-+]?\d+%?)", line
                )
            )
        ]
        if len(matches) != 1:
            raise ValueError(f"Expected one seasonally adjusted NFIB row for {label}")
        level, change, _ = matches[0].groups()
        result[field] = {
            "level_percent": int(level),
            "monthly_change_percentage_points": int(change),
        }
    return result


def jobs_report(body, month):
    cover = "".join(" ".join(cover_lines(body)).lower().split())
    period = month.strftime("%B").lower()
    sample = re.search(rf"basedon(\d+)respondentstothe{period}survey", cover)
    if (
        sample is None
        or re.search(rf"surveyedthrough{month.month}/\d{{1,2}}/{month.year}\.", cover) is None
    ):
        raise ValueError("NFIB jobs PDF does not identify the expected survey month")
    patterns = {
        "hiring_plans": (
            r"(?:employmentoverthenextthreemonths(?:rose|fell)\d+points?toanet|anet)"
            r"(\d+)%\(seasonallyadjusted\)(?:,and|plantohireoverthenext)"
        ),
        "job_openings": (
            rf"jobopenings(?:rose|declined)\d+points?in{period}to"
            r"(\d+)%\(seasonallyadjusted\)"
        ),
        "compensation_plans": (
            r"anet(\d+)%\(seasonallyadjusted\)(?:ofsmallbusinessowners)?"
            r"plantoraisecompensationinthenextthreemonths"
        ),
    }
    fields = {}
    for name, pattern in patterns.items():
        matches = set(re.findall(pattern, cover))
        if len(matches) != 1:
            raise ValueError(f"Expected one NFIB jobs value for {name}")
        fields[name] = int(matches.pop())
    return {
        "reference_month": f"{month:%Y-%m}",
        "respondents_at_jobs_release": int(sample[1]),
        **fields,
    }


def configuration_only(folder, month, start=None):
    return receipts.reconstruct(
        folder, {"configuration": INDEX}, lambda body: index_edition(body, month), UNREADABLE, start
    )


def capture(folder, started, month=MONTH):
    receipts.capture(
        folder,
        {"configuration": INDEX},
        started,
        lambda url, headers: request(url, headers={**headers, **HEADER}),
    )
    configuration = configuration_only(folder, month)
    if configuration["status"] == "verified":
        raw = request(configuration["pdf_url"], headers={"Cache-Control": "no-cache"})
        publish(receipts.receipt_path(folder, "report"), raw)


def reconstruct(folder, start=None, *, month=MONTH):
    configuration = configuration_only(folder, month, start)
    if configuration["status"] != "verified":
        return configuration

    def verify(index, pdf):
        return {**index_edition(index, month), "components": full_report(pdf, month)}

    return receipts.reconstruct(
        folder,
        {"configuration": INDEX, "report": configuration["pdf_url"]},
        verify,
        UNREADABLE,
        start,
    )


def inspect_jobs(record, month, cutoff):
    body, received = verify_response(record, JOBS_URL[month], cutoff)
    if body is None:
        raise ValueError("NFIB jobs publication precedes its receipt")
    if record["http_status"] != 200 or record["error"] is not None:
        raise ValueError("NFIB jobs PDF request did not succeed")
    return {
        **jobs_report(body, month),
        "source_body_sha256": record["body_sha256"],
        "received_at_utc": received.isoformat(),
    }


def preflight(archive, clock):
    report = receipts.preflight(
        archive,
        clock,
        lambda folder, started: capture(folder, started, CONTROL),
        lambda folder: reconstruct(folder, month=CONTROL),
    )
    if report["status"] != "verified":
        return report
    folder = checked(archive / "preflight" / report["archive"])
    jobs = request(JOBS_URL[CONTROL], headers={"Cache-Control": "no-cache"})
    publish_timed_report(folder / "jobs.json", jobs)
    early = inspect_jobs(jobs, CONTROL, now_utc())
    equal = all(
        report["components"][field]["level_percent"] == early[field]
        for field in ("hiring_plans", "job_openings")
    )
    if not equal:
        raise ValueError("October hiring and jobs values disagree across the two NFIB editions")
    return {**report, "october_jobs": early, "jobs_values_corroborated": True}


def jobs_path(archive):
    return checked(archive / "early-jobs" / "2026-11.json")


def earlier_jobs(archive, cutoff):
    published = read_timed_report(jobs_path(archive), cutoff)
    if published is None:
        return None
    raw, available = published
    if not JOBS_DATE <= available.astimezone(EASTERN).date() or available >= RELEASE:
        raise ValueError("NFIB jobs baseline must be captured before the full-report release")
    return {
        **inspect_jobs(json.loads(raw), MONTH, available),
        "dated_public_release_et": JOBS_DATE.isoformat(),
        "available_at_utc": available.isoformat(),
    }


def stage_jobs(archive, clock):
    if not JOBS_DATE <= clock.astimezone(EASTERN).date() or clock >= RELEASE:
        raise ValueError("Stage NFIB jobs between the dated jobs release and full report")
    existing = earlier_jobs(archive, clock)
    if existing is not None:
        return existing
    parent = checked(archive / "jobs-preflight")
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = Path(mkdtemp(dir=parent))
    record = request(JOBS_URL[MONTH], headers={"Cache-Control": "no-cache"})
    publish_timed_report(folder / "jobs.json", record)
    inspect_jobs(record, MONTH, now_utc())
    path = jobs_path(archive)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    publish_timed_report(path, record)
    return earlier_jobs(archive, now_utc())


def replay(archive, cutoff):
    jobs = earlier_jobs(archive, cutoff)
    folder = checked(archive / "scheduled" / str(productivity.REVISED))
    attempts = receipts.replay(folder, cutoff, FULL_SLOTS, reconstruct)
    if jobs is not None:
        for attempt in attempts.values():
            if attempt["status"] == "verified":
                attempt["changes_from_early_jobs_pp"] = {
                    field: attempt["components"][field]["level_percent"] - jobs[field]
                    for field in ("hiring_plans", "job_openings")
                }
    return {**plan(), "as_of_utc": cutoff.isoformat(), "earlier_jobs": jobs, "attempts": attempts}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "stage-jobs", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > clock):
        parser.error("Only status accepts a past --as-of clock")
    try:
        archive = checked(_check(args.root, collection=True) / productivity.ARCHIVE / RELATIVE)
        folder = checked(archive / "scheduled" / str(productivity.REVISED))
        if args.mode == "plan":
            report = plan()
        elif args.mode == "preflight":
            report = preflight(archive, clock)
        elif args.mode == "stage-jobs":
            report = stage_jobs(archive, clock)
        elif args.mode == "run-due" and not receipts.run_due(
            folder, clock, FULL_SLOTS, capture, reconstruct
        ):
            report = {"status": "outside_capture_window"}
        else:
            report = replay(archive, args.as_of or now_utc())
        print(json.dumps(report, indent=2, allow_nan=False))
        return int(args.mode == "preflight" and report["status"] != "verified")
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
