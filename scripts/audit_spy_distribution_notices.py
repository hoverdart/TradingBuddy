"""Archive historical ASX release clocks for the five fixed SPY distributions."""

import argparse
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from zoneinfo import ZoneInfo

from audit_sector_distributions import issuer_payments
from audit_spy_official_close_coverage import INPUT_AUDIT_SHA256
from audit_spy_volatility_inputs import ARCHIVE as INPUT_ARCHIVE
from audit_spy_volatility_inputs import LAST_EXECUTION_MONTH, START, SYMBOL, distributions
from bs4 import BeautifulSoup
from check_sector_data_pilot import archived_pages
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, verify_response
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-distribution-notices-v1")
ASX = "https://www.asx.com.au/asx/v2/statistics"
ISSUER_FILES = "https://www.ssga.com/library-content/announcements/etfs/au"
MIRROR_FILES = "https://www.aspecthuntley.com.au/asxdata"
SYDNEY = ZoneInfo("Australia/Sydney")
NY = ZoneInfo("America/New_York")
ANNOUNCEMENTS = {
    "2018-12-21": "02062394",
    "2019-03-15": "02086719",
    "2019-06-21": "02116122",
    "2019-09-20": "02149081",
    "2019-12-20": "02187730",
}
PRINTED_DATE = r"\d{1,2} [A-Za-z]+ \d{4}"


def listing_url(year):
    return f"{ASX}/announcements.do?by=asxCode&asxCode={SYMBOL}&timeframe=Y&year={year}"


def notice_url(day, identifier):
    compact = day.replace("-", "")
    if day == "2019-09-20":
        return f"{MIRROR_FILES}/{compact}/pdf/{identifier}.pdf"
    return f"{ISSUER_FILES}/distribution-announcement-au-en_gb-spy-{compact}.pdf"


def receipt(path, url, fetch):
    exists = path.exists()
    if not exists and not fetch:
        raise ValueError(f"Missing {path.name}. Use --fetch.")
    record = json.loads(path.read_bytes()) if exists else request(url)
    body, received = verify_response(record, url, now_utc())
    if record["http_status"] != 200 or record["error"] is not None or not body:
        raise ValueError(f"Unusable source response for {path.name}: {record['http_status']}")
    if not exists:
        publish(path, record)
    return body, {
        "url": url,
        "received_at_utc": received.isoformat(),
        "body_sha256": record["body_sha256"],
        "receipt_sha256": sha256(path),
    }


def exchange_minutes(body, year, expected):
    html = BeautifulSoup(body, "html.parser")
    heading = " ".join(html.get_text(" ", strip=True).split())
    if f"(SPY) Released between 01/01/{year} and 31/12/{year}" not in heading:
        raise ValueError(f"ASX listing does not identify SPY for {year}")
    dates = {identifier: day for day, identifier in expected.items()}
    minutes = {}
    for link in html.select("tr a[href]"):
        target = urlsplit(link["href"])
        params = parse_qs(target.query)
        identifiers = params.get("idsId", [])
        if not dates.keys() & set(identifiers):
            continue
        if len(identifiers) != 1:
            raise ValueError("Ambiguous ASX distribution notice link")
        (identifier,) = identifiers
        day = dates[identifier]
        cells = link.find_parent("tr").find_all("td", recursive=False)
        if (
            day in minutes
            or target.netloc not in ("", "www.asx.com.au")
            or target.path != "/asx/v2/statistics/displayAnnouncement.do"
            or params.get("display") != ["pdf"]
            or len(cells) != 3
            or not link.get_text(" ", strip=True).startswith("Distribution Announcement ")
        ):
            raise ValueError(f"Invalid or ambiguous ASX distribution notice {identifier}")
        displayed = " ".join(cells[0].get_text(" ", strip=True).split())
        local = datetime.strptime(displayed.upper(), "%d/%m/%Y %I:%M %p").replace(tzinfo=SYDNEY)
        if local.date().isoformat() != day:
            raise ValueError(f"ASX publication date differs for notice {identifier}")
        minutes[day] = local.astimezone(UTC)
    if minutes.keys() != expected.keys():
        raise ValueError(f"Missing ASX distribution notices for {year}")
    return minutes


def notice_terms(text):
    normalized = "\n".join(" ".join(line.split()) for line in text.splitlines())
    if "Distribution Announcement" not in normalized or "(SPY)" not in normalized:
        raise ValueError("Issuer PDF does not identify a SPY distribution announcement")
    amount = re.findall(r"distribution of\s+USD\s+([0-9]+\.[0-9]+)\s+has been", normalized)
    ex_date = re.findall(rf"^Ex[-‐]date ({PRINTED_DATE})$", normalized, re.M | re.I)
    payable = re.findall(rf"^US pay Date ({PRINTED_DATE})$", normalized, re.M | re.I)
    if [len(field) for field in (amount, ex_date, payable)] != [1, 1, 1]:
        raise ValueError("Issuer PDF lacks unique USD amount, ex-date, or U.S. payable date")
    return (
        datetime.strptime(ex_date[0], "%d %B %Y").date().isoformat(),
        datetime.strptime(payable[0], "%d %B %Y").date().isoformat(),
        Decimal(amount[0]),
    )


def frozen_distributions(root):
    archive = checked_path(root / INPUT_ARCHIVE)
    coverage = checked_path(archive / "coverage.json")
    if sha256(coverage) != INPUT_AUDIT_SHA256:
        raise ValueError("Changed original SPY input coverage evidence")
    original = json.loads(coverage.read_bytes())
    issuer_path, actions_path = (
        checked_path(archive / name) for name in ("issuer.json", "actions.json")
    )
    hashes = {"issuer": sha256(issuer_path), "actions": sha256(actions_path)}
    if any(value != original["source_hashes"][name] for name, value in hashes.items()):
        raise ValueError("Changed original SPY distribution receipts")
    issuer = issuer_payments(SYMBOL, issuer_path, False, start=START, end=LAST_EXECUTION_MONTH)
    query = {"symbols": SYMBOL, "start": START, "end": LAST_EXECUTION_MONTH}
    pages = list(
        archived_pages(actions_path, "corporate_actions", query, None, parse_float=Decimal)
    )
    reconciled = distributions(pages, issuer)
    if (
        reconciled != original["actions"]
        or issuer.keys() != ANNOUNCEMENTS.keys()
        or reconciled["matched_ex_dates"].keys() != ANNOUNCEMENTS.keys()
        or not all(
            row["exact_amount_match"] and row["vendor_payable_date_status"] != "differs"
            for row in reconciled["matched_ex_dates"].values()
        )
    ):
        raise ValueError("Original SPY issuer and Alpaca distribution evidence does not match")
    return issuer, {"input_coverage": INPUT_AUDIT_SHA256, **hashes}


def compare_notice(day, terms, frozen, minute, session_open):
    if terms != (day, *frozen):
        raise ValueError(f"ASX issuer notice disagrees with the archived SPY distribution on {day}")
    _, payable, amount = terms
    upper = minute + timedelta(minutes=1)
    return {
        "us_ex_date_et": day,
        "usd_per_share": str(amount),
        "us_payable_date": payable,
        "asx_published_minute_sydney": minute.astimezone(SYDNEY).isoformat(),
        "asx_published_minute_et": minute.astimezone(NY).isoformat(),
        "asx_published_minute_utc": minute.isoformat(),
        "asx_publication_upper_bound_utc": upper.isoformat(),
        "us_ex_date_open_utc": session_open.isoformat(),
        "public_by_us_ex_date_open": upper <= session_open,
    }


def audit(root, *, fetch=False):
    root = _check(root, collection=True)
    archive = checked_path(root / ARCHIVE)
    issuer, hashes = frozen_distributions(root)
    listings, minutes = {}, {}
    for year in sorted({date.fromisoformat(day).year for day in ANNOUNCEMENTS}):
        body, listings[str(year)] = receipt(
            checked_path(archive / f"asx-{year}.json"), listing_url(year), fetch
        )
        expected = {
            day: identifier for day, identifier in ANNOUNCEMENTS.items() if day[:4] == str(year)
        }
        minutes.update(exchange_minutes(body, year, expected))

    notices = []
    for day, identifier in ANNOUNCEMENTS.items():
        body, source = receipt(
            checked_path(archive / f"notice-{identifier}.json"), notice_url(day, identifier), fetch
        )
        terms = notice_terms(
            "\n".join(page.extract_text() for page in PdfReader(BytesIO(body)).pages)
        )
        (session_open,) = schedule(day, day).open
        notices.append(
            {
                "asx_announcement_id": identifier,
                **compare_notice(day, terms, issuer[day], minutes[day], session_open),
                "issuer_notice": source,
            }
        )
    return {
        "scope": "historical_public_distribution_announcement_coverage",
        "symbol": SYMBOL,
        "first_us_publication_and_original_local_receipts": "unknown",
        "asx_listing_receipts": listings,
        "original_spy_distribution_evidence": hashes,
        "notices": notices,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true", help="Retrieve missing public ASX evidence")
    args = parser.parse_args()
    try:
        report = audit(args.root, fetch=args.fetch)
        publish(
            checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage.json"), report
        )
        print(json.dumps(report, indent=2))
    except (
        InvalidOperation,
        KeyError,
        OSError,
        PdfReadError,
        RuntimeError,
        TypeError,
        ValueError,
    ) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
