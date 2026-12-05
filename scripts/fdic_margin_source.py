"""Read and reconcile the FDIC quarterly banking profile source documents."""

import re
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup
from public_http_receipt import verify_response

FDIC = "https://www.fdic.gov"
PROFILE = f"{FDIC}/quarterly-banking-profile/quarterly-banking-profile"
ARCHIVE = Path("data/quarantine/opening-fdic-margins-v1")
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


def linked_paths(overview, role):
    prefix = f"/news/{role}/"
    paths = set()
    for link in overview.select("a[href]"):
        url = urlsplit(urljoin(FDIC, link["href"]))
        if url.netloc == "www.fdic.gov" and url.scheme == "https" and url.path.startswith(prefix):
            paths.add(PRESS_ALIAS.get(url.path, url.path))
    return paths


def linked_document(overview, role):
    paths = linked_paths(overview, role)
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
    if not overview_matches(overview, year, quarter) or not briefing_title.get_text(
        " ", strip=True
    ).endswith(edition_title(year, quarter)):
        raise ValueError(f"FDIC pages identify a different quarter than {year}-Q{quarter}")


def edition_title(year, quarter):
    quarter_name = ("First", "Second", "Third", "Fourth")[quarter - 1]
    return f"{quarter_name} Quarter {year}"


def overview_matches(main, year, quarter):
    return any(
        heading.get_text(" ", strip=True) == edition_title(year, quarter)
        for heading in main.select("h2")
    )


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
