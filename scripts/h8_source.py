"""Read dated Federal Reserve H.8 balance sheet editions."""

from datetime import datetime, timedelta
from decimal import Decimal
from itertools import pairwise
from pathlib import Path

from bs4 import BeautifulSoup, SoupStrainer

BOARD = "https://www.federalreserve.gov/releases/h8/"
ARCHIVE = Path("data/quarantine/opening-h8-bank-credit-v1")
WEEK = timedelta(weeks=1)
LEGS = {
    "commercial_and_industrial_loans": (10, "Commercial and industrial loans"),
    "deposits": (34, "Deposits"),
}


def release_url(day):
    return f"{BOARD}{day:%Y%m%d}/"


def board_weeks(body, released):
    page = BeautifulSoup(
        body, "html.parser", parse_only=SoupStrainer(class_=["dates", "data-table"])
    )
    dateline = page.select_one(".dates")
    if dateline is None:
        raise ValueError(f"Missing Board H.8 release date on {released}")
    release_text = dateline.get_text(" ", strip=True)
    if datetime.strptime(release_text, "Release Date: %B %d, %Y").date() != released:
        raise ValueError(f"Board H.8 release date disagrees on {released}")
    table = page.select_one("#h8t2")
    if table is None or table.get("title") != (
        "Table 2. Assets and Liabilities of Commercial Banks in the United States"
    ):
        raise ValueError(f"Missing Board H.8 Table 2 on {released}")
    units = table.parent.select_one(".tableunit")
    if (
        units is None
        or units.get_text(" ", strip=True) != "Seasonally adjusted, billions of dollars."
    ):
        raise ValueError(f"Unexpected Board H.8 Table 2 units on {released}")

    columns = {}
    for heading in table.select('thead th[headers="h8t2a10"]'):
        label = heading.get_text(" ", strip=True)
        week = datetime.strptime(f"{label} {released.year}", "%b %d %Y").date()
        if week > released:
            week = datetime.strptime(f"{label} {released.year - 1}", "%b %d %Y").date()
        columns[heading["id"]] = week
    weeks = tuple(columns.values())
    if (
        len(weeks) != 4
        or any(week.weekday() != 2 or week >= released for week in weeks)
        or any(right - left != WEEK for left, right in pairwise(weeks))
    ):
        raise ValueError(f"Invalid Board H.8 Wednesday columns on {released}")

    values = {week: {} for week in weeks}
    for leg, (number, label) in LEGS.items():
        row = table.select_one(f"#h8t2r{number}b")
        if row is None or row.get_text(" ", strip=True) != label:
            raise ValueError(f"Unexpected Board H.8 {leg} row on {released}")
        for column, week in columns.items():
            (cell,) = row.parent.select(f'td[headers~="{column}"]')
            level = Decimal(cell.get_text(strip=True).replace(",", ""))
            if not level.is_finite() or level <= 0:
                raise ValueError(f"Invalid Board H.8 {leg} level for {week} on {released}")
            values[week][leg] = level
    return values
