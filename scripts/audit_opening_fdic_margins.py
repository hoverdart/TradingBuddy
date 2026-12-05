"""Compare FDIC release vintages for an XLF opening research lead."""

import argparse
import json
import re
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.config import read_config
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

FDIC = "https://www.fdic.gov"
PROFILE = f"{FDIC}/quarterly-banking-profile/quarterly-banking-profile"
ARCHIVE = Path("data/quarantine/opening-fdic-margins-v1")
EDITIONS = ((2024, 4), *((2025, q) for q in range(1, 5)), *((2026, q) for q in range(1, 4)))
PRESS_PATH = "/news/press-releases/"
Q3_2025_SLUG = "fdic-insured-institutions-reported-return-assets-127-percent-and-net"
PRESS_ALIAS = {
    f"{PRESS_PATH}{Q3_2025_SLUG}-income-793": f"{PRESS_PATH}2025/{Q3_2025_SLUG}",
}
MARGIN = re.compile(r"\b(?:net interest margin\b(?: \(NIM\))?|industry[’']s NIM\b)", re.I)
LEVEL = re.compile(r"\b(\d+\.\d{2})\s*(?:percent\b|%)", re.I)
SIGNS = {
    "increased": 1,
    "improving": 1,
    "rose": 1,
    "up": 1,
    "declined": -1,
    "decreased": -1,
    "down": -1,
    "fell": -1,
}
NUMBER_WORDS = {"one": 1, "two": 2, "five": 5}
DIRECTION = "|".join(SIGNS)
CHANGE = re.compile(
    rf"\b({DIRECTION})(?:\s+(?:by|just|modestly))*\s+"
    rf"(\d+|{'|'.join(NUMBER_WORDS)})\s+basis points?\b",
    re.I,
)


def original(folder, name, url, *, fetch):
    path = checked(folder / f"{name}.json")
    capture = fetch and not path.exists()
    record = request(url) if capture else json.loads(path.read_bytes())
    main, receipt = source_document(record, url, now_utc())
    if capture:
        publish(path, record)
    return main, receipt


def source_document(record, url, cutoff):
    body, received = verify_response(record, url, cutoff)
    if body is None or record["http_status"] != 200 or record["error"] is not None:
        raise ValueError(f"FDIC HTML response unavailable for {url}")
    main = BeautifulSoup(body, "html.parser").select_one("main")
    if main is None:
        raise ValueError(f"FDIC main content missing for {url}")
    return main, {
        "url": url,
        "received_at_utc": received.isoformat(),
        "body_sha256": record["body_sha256"],
    }


def linked_document(overview, role):
    prefix = f"/news/{role}/"
    paths = set()
    for link in overview.select("a[href]"):
        url = urlsplit(urljoin(FDIC, link["href"]))
        if url.netloc == "www.fdic.gov" and url.scheme == "https" and url.path.startswith(prefix):
            paths.add(PRESS_ALIAS.get(url.path, url.path))
    if len(paths) != 1:
        raise ValueError(f"Expected a unique official FDIC {role} link")
    return FDIC + paths.pop()


def margin_summary(main, *, require_level=False):
    for node in main.select("p, li"):
        for sentence in re.split(r"\.\s+", node.get_text(" ", strip=True)):
            head = MARGIN.search(sentence)
            if head is None or "community bank" in sentence[: head.start()].lower():
                continue
            data = sentence[head.end() :]
            level = LEVEL.search(data)
            if require_level and level is None:
                continue
            change = CHANGE.search(data)
            direction = re.search(rf"\b({DIRECTION})\b", data, re.I)
            if change is not None:
                sign, quantity = map(str.lower, change.groups())
                magnitude = int(quantity) if quantity.isdigit() else NUMBER_WORDS[quantity]
                return level.group(1) if level else None, SIGNS[sign] * magnitude, SIGNS[sign]
            if level is not None or direction is not None:
                return (
                    level.group(1) if level else None,
                    None,
                    SIGNS[direction.group(1).lower()] if direction else None,
                )
    return None, None, None


def publication_day(main):
    (element,) = main.select(".news-date")
    return datetime.strptime(element.get_text(" ", strip=True), "%B %d, %Y").date()


def verify_edition(overview, briefing, year, quarter):
    (briefing_title,) = briefing.select("h1")
    quarter_name = ("First", "Second", "Third", "Fourth")[quarter - 1]
    period = f"{quarter_name} Quarter {year}"
    if not any(
        heading.get_text(" ", strip=True) == period for heading in overview.select("h2")
    ) or not briefing_title.get_text(" ", strip=True).endswith(period):
        raise ValueError(f"FDIC pages identify a different quarter than {year}-Q{quarter}")


def reconcile(overview, press, briefing):
    released = publication_day(press)
    if released != publication_day(briefing):
        raise ValueError("FDIC press release and briefing dates disagree")
    level, change, direction = margin_summary(briefing, require_level=True)
    press_level, press_change, press_direction = margin_summary(press, require_level=True)
    if (
        level is None
        or change is None
        or press_level != level
        or press_direction != direction
        or (press_change is not None and press_change != change)
    ):
        raise ValueError("FDIC press release and briefing margin figures disagree")
    _, overview_change, overview_direction = margin_summary(overview)
    return {
        "publisher_release_date": released.isoformat(),
        "publisher_intraday_release_clock": None,
        "historical_local_receipt_clock": None,
        "industry_margin_percent": level,
        "published_qoq_basis_points": change,
        "press_qoq_basis_points": press_change,
        "overview_qoq_basis_points": overview_change,
        "overview_direction": overview_direction,
        "overview_disagrees": (overview_direction is not None and overview_direction != direction)
        or (overview_change is not None and overview_change != change),
        "implied_prior_margin_percent": str(Decimal(level) - Decimal(change) / 100),
    }


def audit(folder, repo, *, fetch):
    calendar, config_hash = approved_calendar(repo)
    bounds = read_config(checked(repo / "configs/experiment_v0.yaml"))["date_splits"]
    releases = {}
    prior = None
    for year, quarter in EDITIONS:
        edition = f"{year}-Q{quarter}"
        main, overview = original(
            folder, f"{edition}-overview", f"{PROFILE}-q{quarter}-{year}", fetch=fetch
        )
        press, press_receipt = original(
            folder, f"{edition}-press", linked_document(main, "press-releases"), fetch=fetch
        )
        briefing, briefing_receipt = original(
            folder, f"{edition}-briefing", linked_document(main, "speeches"), fetch=fetch
        )
        verify_edition(main, briefing, year, quarter)
        report = reconcile(main, press, briefing)
        released = date.fromisoformat(report["publisher_release_date"])
        if prior is not None and released <= prior[0]:
            raise ValueError("FDIC edition release dates are out of order")
        first = released + timedelta(days=1)
        opening = schedule(first.isoformat(), (first + timedelta(days=7)).isoformat()).index[0]
        day = opening.date().isoformat()
        split = next(
            (name for name in SPLITS if bounds[name]["start"] <= day <= bounds[name]["end"]), None
        )
        if (split is not None) != (opening in calendar.index):
            raise ValueError("FDIC candidate opening disagrees with the approved calendar")
        report.update(
            first_opening_after_release_date_et=day,
            approved_split=split,
            previous_edition_margin_percent=(prior[1] if prior else None),
            sources={"overview": overview, "press": press_receipt, "briefing": briefing_receipt},
            evidence_received_at_utc=max(
                stamp(receipt["received_at_utc"])
                for receipt in (overview, press_receipt, briefing_receipt)
            ).isoformat(),
        )
        releases[edition] = report
        prior = (released, report["industry_margin_percent"])
    return {
        "scope": "fdic_dated_release_coverage_only",
        "experiment_config_sha256": config_hash,
        "editions": releases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        folder = checked(args.root / ARCHIVE)
        result = audit(folder, Path(__file__).resolve().parents[1], fetch=args.fetch)
        publish(checked(folder / "coverage.json"), result)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
