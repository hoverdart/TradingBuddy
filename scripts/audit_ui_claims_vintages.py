"""Verify dated DOL claims editions and retain public release observations."""

import argparse
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from io import BytesIO
from itertools import pairwise
from pathlib import Path
from zoneinfo import ZoneInfo

import scheduled_publisher_receipts as receipts
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/ui-claims-vintages-v1")
PUBLISHER = "https://oui.doleta.gov/press"
HISTORICAL_DATES = tuple(date(2026, 11, day) for day in (5, 12, 19, 25)) + (date(2026, 12, 3),)
PILOT_DATE = date(2026, 12, 10)
PILOT_DATES = tuple(date(2026, 12, day) for day in (10, 17, 24, 31))
EASTERN = ZoneInfo("America/New_York")
WEEK = timedelta(days=7)
UNREADABLE = (OSError, ValueError, KeyError, IndexError, TypeError, PdfReadError)
DATE = r"[A-Z][a-z]+ \d{1,2}"
COUNT = r"[1-9]\d{0,2}(?:,\s*\d\s*\d\s*\d)*"
MOTION = rf"(?:(?:an? (?P<direction>increase|decrease) of (?P<change>{COUNT}))|unchanged)"
HEADLINE = (
    rf"was (?P<advance>{COUNT}), {MOTION} from the previous week's "
    rf"(?:(?P<basis>revised|unrevised) )?level(?: of (?P<prior_level>{COUNT}))?\."
)
INITIAL = (
    rf"In the week ending (?P<week>{DATE}), the advance figure for "
    "seasonally adjusted initial claims "
)
CONTINUING = (
    "The advance number for seasonally adjusted insured unemployment "
    rf"during the week ending (?P<week>{DATE}) "
)
REVISION = re.compile(
    rf"The previous week's level was revised (?P<direction>up|down) (?:by )?"
    rf"(?P<change>{COUNT}) from (?P<old>{COUNT}) to (?P<new>{COUNT})\."
)
LEVEL_CONTEXT = re.compile(
    rf"^This is the (?:highest|lowest) level for (?:initial claims|insured unemployment) "
    rf"since {DATE}, \d{{4}} when it was {COUNT}\.\s*"
)


def dated_pdf(day):
    return f"{PUBLISHER}/{day.year}/{day:%m%d%y}.pdf"


def number(value):
    return int(re.sub(r"[\s,]", "", value))


def reference_week(text, release_day):
    week = datetime.strptime(f"{text} {release_day.year}", "%B %d %Y").date()
    if week > release_day:
        week = week.replace(year=release_day.year - 1)
    if week.weekday() != 5:
        raise ValueError("Claims reference week must end on a Saturday")
    return week


def claims_series(section, prefix, headline, day):
    match = re.search(prefix + HEADLINE, section)
    if match is None:
        raise ValueError(f"Missing seasonally adjusted {headline} headline")
    advance = number(match["advance"])
    change = number(match["change"]) if match["change"] else 0
    if match["direction"] == "decrease":
        change = -change
    prior_revised = advance - change
    if prior_revised <= 0:
        raise ValueError(f"Invalid previous {headline} level")
    if match["prior_level"] and number(match["prior_level"]) != prior_revised:
        raise ValueError(f"Inconsistent {headline} explicit prior level")
    prior_advance = prior_revised if match["basis"] == "unrevised" else None
    tail = LEVEL_CONTEXT.sub("", section[match.end() :].lstrip(), count=1)
    revision = REVISION.match(tail)
    if (match["basis"] == "revised") != (revision is not None):
        raise ValueError(f"Inconsistent {headline} prior revision disclosure")
    if revision is not None:
        prior_advance = number(revision["old"])
        revision_change = number(revision["change"]) * (1 if revision["direction"] == "up" else -1)
        if (
            number(revision["new"]) != prior_revised
            or prior_advance + revision_change != prior_revised
        ):
            raise ValueError(f"Inconsistent {headline} revision arithmetic")
    return {
        "week_ending": reference_week(match["week"], day).isoformat(),
        "advance": advance,
        "previous_advance": prior_advance,
        "previous_revised": prior_revised,
        "published_weekly_change": change,
    }


def parse_edition(body, day):
    page = " ".join(PdfReader(BytesIO(body)).pages[0].extract_text().split()).replace("’", "'")
    header = re.search(rf"8:30 A\.M\. \(Eastern\) ([A-Z][a-z]+, {DATE}, \d{{4}})", page)
    if (
        header is None
        or header[1] != f"{day:%A}, {day:%B} {day.day}, {day.year}"
        or "UNEMPLOYMENT INSURANCE WEEKLY CLAIMS" not in page
    ):
        raise ValueError("DOL PDF does not identify the requested 8:30 a.m. claims edition")
    _, section = page.split("SEASONALLY ADJUSTED DATA", 1)
    section = section.split("UNADJUSTED DATA", 1)[0]
    initial = claims_series(section, INITIAL, "initial claims", day)
    continuing = claims_series(section, CONTINUING, "insured unemployment", day)
    first_week = date.fromisoformat(initial["week_ending"])
    if (
        not timedelta(0) < day - first_week <= WEEK
        or continuing["week_ending"] != (first_week - WEEK).isoformat()
    ):
        raise ValueError("Initial and continuing claims disagree with their release-week lags")
    return {
        "release_date_et": day.isoformat(),
        "initial_claims": initial,
        "continuing_claims": continuing,
    }


def reconcile_editions(editions):
    pairs = []
    for previous, current in pairwise(editions):
        pair = {"release_date_et": current["release_date_et"]}
        for kind in ("initial_claims", "continuing_claims"):
            old, new = previous[kind], current[kind]
            cutoff = date.fromisoformat(new["week_ending"])
            if (
                old["week_ending"] != (cutoff - WEEK).isoformat()
                or old["advance"] != new["previous_advance"]
            ):
                raise ValueError(
                    f"First estimate disagrees with the next edition's prior value for {kind}"
                )
            pair[kind] = {"prior_revision": new["previous_revised"] - old["advance"]}
        pairs.append(pair)
    return pairs


def historical_sources():
    return {day.isoformat(): dated_pdf(day) for day in HISTORICAL_DATES}


def reconstruct_history(folder):
    def extract(*bodies):
        editions = [
            parse_edition(body, day) for body, day in zip(bodies, HISTORICAL_DATES, strict=True)
        ]
        return {"editions": editions, "pairs": reconcile_editions(editions)}

    return receipts.reconstruct(folder, historical_sources(), extract, UNREADABLE)


def scheduled_at(day):
    return datetime.combine(day, time(8, 30), EASTERN).astimezone(UTC)


def read_scheduled_edition(folder, start, day):
    sources = {"dated-pdf": dated_pdf(day)}
    return receipts.reconstruct(
        folder, sources, lambda body: parse_edition(body, day), UNREADABLE, start
    )


def scheduled_attempts(archive, day, cutoff):
    folder = checked(archive / "scheduled" / str(day))
    return receipts.replay(
        folder,
        cutoff,
        receipts.release_slots(scheduled_at(day)),
        lambda slot, start: read_scheduled_edition(slot, start, day),
    )


def plan(day=PILOT_DATE):
    release = scheduled_at(day)
    return {
        "scheduled_at_utc": release.isoformat(),
        "source": dated_pdf(day),
        "slots": receipts.slot_plan(receipts.release_slots(release)),
        "scope": "publisher_receipt_pilot",
        **(
            {"simultaneous_releases": ["November CPI", "November real earnings"]}
            if day == PILOT_DATE
            else {}
        ),
    }


def verify_history(archive, attempt, cutoff):
    if re.fullmatch(r"tmp[a-z0-9_]+", attempt) is None:
        raise ValueError("Expected the name of a historical receipt directory")
    folder = checked(archive / "preflight" / attempt)
    snapshot = read_timed_report(folder / "observation.json", cutoff)
    if snapshot is None:
        return {"status": "not_observed"}
    raw, at = snapshot
    report = json.loads(raw)
    if report != reconstruct_history(folder) or stamp(report["last_source_received_at_utc"]) > at:
        raise ValueError("Claims archive differs from its original releases or publication clock")
    return {**report, "archive": attempt, "available_at_utc": at.isoformat()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("plan", "collect-history", "verify-history", "run-due", "status")
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--history-archive")
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--session", type=date.fromisoformat, choices=PILOT_DATES)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (
        args.mode not in {"status", "verify-history"} or args.as_of > clock
    ):
        parser.error("Only verification and status accept a past cutoff")
    if args.mode == "verify-history" and args.history_archive is None:
        parser.error("Provide the historical receipt directory name")
    local_day = clock.astimezone(EASTERN).date()
    day = args.session or (
        local_day if args.mode == "run-due" and local_day in PILOT_DATES else PILOT_DATE
    )
    try:
        archive = checked(_check(args.root, collection=True) / ARCHIVE)
        cutoff = args.as_of or clock
        if args.mode == "plan":
            report = plan(day)
        elif args.mode == "collect-history":
            report = receipts.preflight(
                archive,
                clock,
                lambda folder, started: receipts.capture(
                    folder, historical_sources(), started, request
                ),
                reconstruct_history,
            )
        elif args.mode == "verify-history":
            report = verify_history(archive, args.history_archive, cutoff)
        else:
            sources = {"dated-pdf": dated_pdf(day)}
            folder = checked(archive / "scheduled" / str(day))
            slots = receipts.release_slots(scheduled_at(day))

            if args.mode == "run-due" and not receipts.run_due(
                folder,
                clock,
                slots,
                lambda slot, started: receipts.capture(slot, sources, started, request),
                lambda slot, start: read_scheduled_edition(slot, start, day),
            ):
                report = {"status": "outside_capture_window"}
            else:
                report = {
                    **plan(day),
                    "attempts": scheduled_attempts(archive, day, args.as_of or now_utc()),
                }
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(
        args.mode in {"collect-history", "verify-history"} and report["status"] != "verified"
    )


if __name__ == "__main__":
    raise SystemExit(main())
