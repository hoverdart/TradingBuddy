"""Match C27 release days to the published calendar and related NY Fed articles."""

import argparse
import json
import re
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

import audit_nyfed_household_debt_vintages as household
import scheduled_publisher_receipts as receipts
from audit_ui_claims_calendar import nyfed_calendar
from bs4 import BeautifulSoup
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/nyfed-household-debt-context-v1")
CALENDAR = "https://www.newyorkfed.org/research/calendars"
BLOG = "https://libertystreeteconomics.newyorkfed.org"
ARTICLES = {
    "2025Q1": "2025/05/student-loan-delinquencies-are-back-and-credit-scores-take-a-tumble",
    "2025Q2": "2025/08/a-check-in-on-the-mortgage-market",
    "2025Q4": "2026/02/where-are-mortgage-delinquencies-rising-the-most",
    "2026Q1": "2026/05/federal-student-loan-defaults-return-after-pandemic-pause",
    "2026Q2": (
        "2026/08/how-distressed-are-consumers-reconciling-"
        "diverging-credit-card-delinquency-measures"
    ),
    "2026Q3": "2026/11/a-look-at-the-wider-divide-in-credit-card-delinquency-by-income",
}


def context_sources():
    calendars = {
        f"{edition.label}-calendar": f"{CALENDAR}/i-{edition.day:%b%y}.html".lower()
        for edition in household.EDITIONS
    }
    return {
        **calendars,
        **{f"{label}-article": f"{BLOG}/{slug}/" for label, slug in ARTICLES.items()},
    }


def calendar_context(body, day, scheduled):
    events = [
        (datetime.combine(day, clock, household.EASTERN).astimezone(UTC), title)
        for clock, title in nyfed_calendar(body, month=day.replace(day=1))[day]
    ]
    target = "Consumer Credit Panel"
    matches = [clock for clock, title in events if title == target]
    if matches != [scheduled]:
        raise ValueError("The Consumer Credit Panel calendar time disagrees with the advisory")
    return [
        {"title": title, "scheduled_at_utc": clock.isoformat()}
        for clock, title in events
        if title != target
    ]


def article_context(body, day):
    soup = BeautifulSoup(body, "html.parser")
    clocks = soup.select('meta[property="article:published_time"]')
    titles = soup.select("h1.ts-blog-article-title")
    if len(clocks) != 1 or len(titles) != 1:
        raise ValueError("Companion article lacks unique title or publisher time metadata")
    published = stamp(clocks[0]["content"])
    if published.astimezone(household.EASTERN).date() != day:
        raise ValueError("Companion article date differs from the household-credit release")
    return {
        "title": household.normalized(titles[0]),
        "publisher_article_time_utc": published.isoformat(),
    }


def mentions_article(folder, edition, evidence, cutoff):
    name = f"{edition.label}-release"
    raw = receipts.receipt_path(folder, name).read_bytes()
    if sha256(raw).hexdigest() != evidence["receipt_sha256"][name]:
        raise ValueError("The dated household-credit press receipt changed")
    body, _ = verify_response(json.loads(raw), edition.sources[name], cutoff)
    if body is None:
        raise ValueError("The press receipt was not available at the cutoff")
    soup = BeautifulSoup(body, "html.parser")
    return any(
        "liberty street economics blog post" in household.normalized(p).casefold()
        for p in soup.find_all("p")
    )


def reconstruct(folder, press_folder, cutoff):
    press = household.verify(press_folder, cutoff)
    if press["status"] != "verified":
        raise ValueError("The original household-credit release audit is unavailable")
    urls = context_sources()

    def parse(*pages):
        bodies = dict(zip(urls, pages, strict=True))
        editions = {}
        for edition in household.EDITIONS:
            label = edition.label
            clock = stamp(press["editions"][label]["scheduled_at_utc"])
            mentioned = mentions_article(press_folder, edition, press, cutoff)
            if mentioned != (label in ARTICLES):
                raise ValueError(f"{label} companion article provenance differs from the release")
            article = (
                article_context(bodies[f"{label}-article"], edition.day) if mentioned else None
            )
            editions[label] = {
                "release_date_et": edition.day.isoformat(),
                "household_credit_scheduled_at_utc": clock.isoformat(),
                "other_calendar_events": calendar_context(
                    bodies[f"{label}-calendar"], edition.day, clock
                ),
                "companion_article": article,
            }
        return {
            "scope": "c27_household_credit_release_context",
            "household_credit_report_sha256": press["report_sha256"],
            "editions": editions,
        }

    return receipts.reconstruct(folder, urls, parse, household.UNREADABLE)


def verify(folder, press_folder, cutoff):
    publication = read_timed_report(checked(folder / "observation.json"), cutoff)
    if publication is None:
        return {"status": "not_observed"}
    raw, available = publication
    report = json.loads(raw)
    if (
        report != reconstruct(folder, press_folder, available)
        or stamp(report["last_source_received_at_utc"]) > available
    ):
        raise ValueError("Household-credit context differs from its receipts or publication clock")
    return {
        **report,
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
    }


def attempt(root, name):
    if name is None or re.fullmatch(r"tmp[a-z0-9_]+", name) is None:
        raise ValueError("Provide a retained archive directory name")
    return checked(root / "preflight" / name)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("collect", "verify"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--household-archive", required=True)
    parser.add_argument("--archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "verify" or args.as_of > clock):
        parser.error("Only verify accepts a past cutoff")
    try:
        root = _check(args.root, collection=True)
        press_folder = attempt(checked(root / household.ARCHIVE), args.household_archive)
        context_root = checked(root / ARCHIVE)
        if args.mode == "collect":
            if household.verify(press_folder, clock)["status"] != "verified":
                raise ValueError(
                    "Verify the original household-credit release audit before collection"
                )
            collected = receipts.preflight(
                context_root,
                clock,
                lambda folder, started: receipts.capture(
                    folder, context_sources(), started, request
                ),
                lambda folder: reconstruct(folder, press_folder, now_utc()),
            )
            report = verify(attempt(context_root, collected["archive"]), press_folder, now_utc())
        else:
            report = verify(attempt(context_root, args.archive), press_folder, args.as_of or clock)
    except household.UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(report["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
