"""Read the CFTC E-mini S&P 500 futures-only positioning report."""

import json
import re
from datetime import date, datetime
from pathlib import Path

from bs4 import BeautifulSoup
from public_http_receipt import stamp

API = "https://publicreporting.cftc.gov/resource/gpe5-46if.json"
ARCHIVE = Path("data/quarantine/opening-cftc-equity-positioning-v1")
CONTRACT = "13874A"
MARKET = "E-MINI S&P 500 - CHICAGO MERCANTILE EXCHANGE"
CLOCK = "report_date_as_yyyy_mm_dd"
FIELDS = {
    "open_interest": "open_interest_all",
    "leveraged_long": "lev_money_positions_long",
    "leveraged_short": "lev_money_positions_short",
    "published_long_change": "change_in_lev_money_long",
    "published_short_change": "change_in_lev_money_short",
}


def report_query(start, end):
    columns = (
        "id",
        "market_and_exchange_names",
        "cftc_contract_market_code",
        CLOCK,
        "futonly_or_combined",
        *FIELDS.values(),
        ":created_at",
        ":updated_at",
    )
    return {
        "$select": ",".join(columns),
        "$where": (
            f"cftc_contract_market_code='{CONTRACT}' and "
            f"{CLOCK} between '{start}T00:00:00' and '{end}T23:59:59'"
        ),
        "$order": CLOCK,
        "$limit": 160,
    }


def report_rows(body, start, end, received_at):
    rows = {}
    for row in json.loads(body):
        raw_date = datetime.fromisoformat(row[CLOCK])
        day = raw_date.date()
        if (
            raw_date != datetime.combine(day, datetime.min.time())
            or day in rows
            or not start <= day <= end
            or row["cftc_contract_market_code"] != CONTRACT
            or row["market_and_exchange_names"] != MARKET
            or row["futonly_or_combined"] != "FutOnly"
            or row["id"] != f"{day:%y%m%d}{CONTRACT}F"
        ):
            raise ValueError(f"Unexpected or duplicate futures-only COT row for {day}")
        created, updated = (stamp(row[key]) for key in (":created_at", ":updated_at"))
        if not day < created.date() or not created <= updated <= received_at:
            raise ValueError(f"Unexpected COT row timestamp for {day}")
        numbers = {name: row[field] for name, field in FIELDS.items()}
        if any(
            not isinstance(value, str) or not re.fullmatch(r"-?\d+", value)
            for value in numbers.values()
        ):
            raise ValueError(f"Unexpected COT position count for {day}")
        values = {name: int(value) for name, value in numbers.items()}
        if not values["open_interest"] or any(
            not 0 <= values[name] <= values["open_interest"]
            for name in ("leveraged_long", "leveraged_short")
        ):
            raise ValueError(f"Unexpected E-mini open interest or positions on {day}")
        rows[day] = {
            "api_row_created_at_utc": created.isoformat(),
            "api_row_updated_at_utc": updated.isoformat(),
            "values": values,
        }
    return rows


def dated_url(day):
    return (
        "https://www.cftc.gov/sites/default/files/files/dea/cotarchives/"
        f"{day.year}/futures/financial_lf{day:%m%d%y}.htm"
    )


def dated_positions(body, day: date):
    page = BeautifulSoup(body, "html.parser")
    header = page.find("pre")
    if header is None:
        raise ValueError("Could not locate the dated CFTC report body")
    report = header.get_text()
    label = f"{day:%B} {day.day}, {day.year}"
    identifier = f"CFTC Code #{CONTRACT}"
    if f"Futures Only Positions as of {label}" not in report or report.count(identifier) != 1:
        raise ValueError("CFTC dated report has a different date or contract")
    name, data = report.split(identifier, maxsplit=1)
    lines = name.rstrip().splitlines()
    if not lines or MARKET not in lines[-1]:
        raise ValueError("CFTC dated report market name disagrees")
    found = re.match(
        r"\s+Open Interest is ([\d,]+)\s+Positions\s*\n([^\n]+)"
        r"\s+Changes from:[^\n]+\n([^\n]+)",
        data,
    )
    if found is None:
        raise ValueError("Could not read CFTC dated E-mini positions and changes")
    interest, positions, changes = found.groups()
    rows = [line.replace(",", "").split() for line in (positions, changes)]
    if any(len(values) != 14 for values in rows):
        raise ValueError("Unexpected CFTC dated position columns")
    return {
        "open_interest": int(interest.replace(",", "")),
        "leveraged_long": int(rows[0][6]),
        "leveraged_short": int(rows[0][7]),
        "published_long_change": int(rows[1][6]),
        "published_short_change": int(rows[1][7]),
    }
