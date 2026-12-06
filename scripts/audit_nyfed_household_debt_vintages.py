"""Verify dated New York Fed household-credit releases and their scheduled clocks."""

import argparse
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import scheduled_publisher_receipts as receipts
from bs4 import BeautifulSoup
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/nyfed-household-debt-vintages-v1")
PUBLISHER = "https://www.newyorkfed.org/newsevents"
EASTERN = ZoneInfo("America/New_York")
SERIES = {"Auto Loan Debt": "auto_loans", "Credit Card Debt": "credit_cards"}
TABLE = "Flow into Serious Delinquency (90 days or more delinquent)"
UNREADABLE = (OSError, ValueError, KeyError, IndexError, TypeError)


@dataclass(frozen=True)
class Edition:
    quarter: int
    year: int
    day: date
    advisory: str

    @property
    def label(self):
        return f"{self.year}Q{self.quarter}"

    @property
    def sources(self):
        return {
            f"{self.label}-advisory": f"{PUBLISHER}/mediaadvisory/{self.day.year}/{self.advisory}",
            f"{self.label}-release": f"{PUBLISHER}/news/research/{self.day.year}/{self.day:%Y%m%d}",
        }


EDITIONS = (
    Edition(1, 2025, date(2025, 5, 13), "0508-2025a"),
    Edition(2, 2025, date(2025, 8, 5), "0731-2025"),
    Edition(3, 2025, date(2025, 11, 5), "1031-2025"),
    Edition(4, 2025, date(2026, 2, 10), "0203-2026"),
    Edition(1, 2026, date(2026, 5, 12), "0505-2026"),
    Edition(2, 2026, date(2026, 8, 11), "0804-2026"),
    Edition(3, 2026, date(2026, 11, 10), "1104-2026"),
)


def normalized(node):
    return " ".join(node.get_text(" ", strip=True).split())


def scheduled_clock(body, edition):
    page = BeautifulSoup(body, "html.parser")
    day = edition.day
    announced = (
        f"Q{edition.quarter} {edition.year} Household Debt and Credit Report on "
        f"{day:%A}, {day:%B} {day.day}"
    )
    clock = re.compile(rf"{re.escape(announced)}(?:, {day.year})? at 11:00 (?:AM|a\.m\.) ET\b")
    if not any(clock.search(normalized(p)) for p in page.find_all("p")):
        raise ValueError(
            f"{edition.label} advisory does not confirm the 11:00 a.m. Eastern release"
        )
    return datetime.combine(day, time(11), EASTERN).astimezone(UTC)


def parse_release(body, edition):
    page = BeautifulSoup(body, "html.parser")
    day = edition.day
    labels = {f"{day:%B} {day.day}, {day.year}", f"{day:%B %d, %Y}"}
    if labels.isdisjoint(normalized(node) for node in page.select("div.ts-contact-info")):
        raise ValueError(f"{edition.label} press release date differs")
    tables = [
        table
        for table in page.find_all("table")
        if (label := table.find_previous_sibling()) is not None and normalized(label) == TABLE
    ]
    if len(tables) != 1:
        raise ValueError(f"{edition.label} has no unique flow into serious delinquency table")
    if "Rates represent annualized shares of balances transitioning into delinquency" not in (
        normalized(page)
    ):
        raise ValueError(f"{edition.label} does not confirm annualized balance-share units")
    columns, *rows = [
        [normalized(cell) for cell in tr.find_all(["th", "td"], recursive=False)]
        for tr in tables[0].find_all("tr")
    ]
    expected = [f"Q{edition.quarter} {edition.year - 1}", f"Q{edition.quarter} {edition.year}"]
    if columns[1:] != expected:
        raise ValueError(f"{edition.label} same-quarter comparison columns differ")
    rates = {}
    for row in rows:
        if not row or row[0] not in SERIES:
            continue
        key = SERIES[row[0]]
        if (
            key in rates
            or len(row) != 3
            or any(re.fullmatch(r"(?:\d{1,2}\.\d{2}|100\.00)%", value) is None for value in row[1:])
        ):
            raise ValueError(f"{edition.label} contains invalid or duplicate {key} rates")
        rates[key] = {"prior_year_percent": row[1][:-1], "current_percent": row[2][:-1]}
    if rates.keys() != set(SERIES.values()):
        raise ValueError(f"{edition.label} does not contain both required loan categories")
    return rates


def sources():
    return {name: url for edition in EDITIONS for name, url in edition.sources.items()}


def reconstruct(folder):
    def parse(*bodies):
        return {
            "scope": "c27_household_credit_release_source_feasibility",
            "historical_first_receipt_observed": False,
            "editions": {
                edition.label: {
                    "release_date_et": edition.day.isoformat(),
                    "scheduled_at_utc": scheduled_clock(advisory, edition).isoformat(),
                    "rates_annualized_balance_share": parse_release(release, edition),
                }
                for edition, advisory, release in zip(
                    EDITIONS, bodies[::2], bodies[1::2], strict=True
                )
            },
        }

    return receipts.reconstruct(folder, sources(), parse, UNREADABLE)


def verify(folder, cutoff):
    publication = read_timed_report(checked(folder / "observation.json"), cutoff)
    if publication is None:
        return {"status": "not_observed"}
    raw, available = publication
    report = json.loads(raw)
    if report != reconstruct(folder) or stamp(report["last_source_received_at_utc"]) > available:
        raise ValueError("Household-credit archive disagrees with its original receipts")
    return {
        **report,
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("collect", "verify"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "verify" or args.as_of > clock):
        parser.error("Only verify accepts a past cutoff")
    try:
        root = checked(_check(args.root, collection=True) / ARCHIVE)
        if args.mode == "collect":
            attempt = receipts.preflight(
                root,
                clock,
                lambda folder, started: receipts.capture(folder, sources(), started, request),
                reconstruct,
            )
            report = verify(checked(root / "preflight" / attempt["archive"]), now_utc())
        else:
            if args.archive is None or re.fullmatch(r"tmp[a-z0-9_]+", args.archive) is None:
                raise ValueError("Provide a retained household-credit archive directory name")
            report = verify(checked(root / "preflight" / args.archive), args.as_of or clock)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(report["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
