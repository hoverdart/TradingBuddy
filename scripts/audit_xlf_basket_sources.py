"""Archive the issuer's XLF files and check their dates against a research cutoff."""

import argparse
import base64
import json
import re
import xml.etree.ElementTree as xml
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import requests
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/xlf-basket-source-v1")
BASE_URL = "https://www.ssga.com/library-content/products/fund-data/etfs/us/"
SOURCES = {"holdings": "holdings-daily-us-en-xlf.xlsx", "nav": "navhist-us-en-xlf.xlsx"}
WORKBOOK_TYPE = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
XML = {"s": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
INCOMPLETE = (
    OSError,
    ValueError,
    KeyError,
    TypeError,
    BadZipFile,
    xml.ParseError,
    InvalidOperation,
)


def safe_path(path):
    if _check(path, collection=True) != path:
        raise ValueError("Issuer evidence must have a regular path in quarantine")
    return path


def worksheet_rows(raw, *, part="xl/worksheets/sheet1.xml"):
    """Read an issuer worksheet using the workbook's stored cell values."""
    with ZipFile(BytesIO(raw)) as workbook:
        sheet = xml.fromstring(workbook.read(part))
        try:
            strings = xml.fromstring(workbook.read("xl/sharedStrings.xml"))
        except KeyError:
            shared = []
        else:
            shared = [
                "".join(part.text or "" for part in item.findall(".//s:t", XML))
                for item in strings.findall("s:si", XML)
            ]
    rows = []
    for row in sheet.findall("s:sheetData/s:row", XML):
        values = {}
        for cell in row.findall("s:c", XML):
            column = re.sub(r"\d+$", "", cell.attrib["r"])
            value = cell.findtext("s:v", namespaces=XML)
            if cell.get("t") == "s":
                if value is None or not value.isdecimal() or int(value) >= len(shared):
                    raise ValueError("Unresolved shared string in issuer workbook")
                value = shared[int(value)]
            elif cell.get("t") == "inlineStr":
                value = "".join(part.text or "" for part in cell.findall(".//s:t", XML))
            if value:
                values[column] = value.strip()
        if values:
            rows.append(values)
    return rows


def issuer_rows(raw):
    rows = worksheet_rows(raw)
    if len(rows) < 5 or rows[1] != {"A": "Ticker Symbol:", "B": "XLF"}:
        raise ValueError("Issuer workbook is missing the XLF identity")
    return rows


def statement_date(value):
    return datetime.strptime(value, "%d-%b-%Y").date()


def holdings_table(raw):
    rows = issuer_rows(raw)
    heading = rows[2]
    columns = {
        "A": "Name",
        "B": "Ticker",
        "C": "Identifier",
        "E": "Weight",
        "G": "Shares Held",
        "H": "Local Currency",
    }
    if (
        heading.get("A") != "Holdings:"
        or not heading["B"].startswith("As of ")
        or any(rows[3].get(column) != label for column, label in columns.items())
    ):
        raise ValueError("Unexpected XLF holdings format")
    effective = statement_date(heading["B"].removeprefix("As of "))
    records = [row for row in rows[4:] if set(row) - {"A"}]
    for row in records:
        if not all(row.get(column) for column in columns):
            raise ValueError("XLF holding is missing required fields")
        if not all(Decimal(row[column]).is_finite() for column in ("E", "G")):
            raise ValueError("XLF holding quantity or weight is invalid")
    if not records or len({row["C"] for row in records}) != len(records):
        raise ValueError("XLF holdings are missing or repeat an identifier")
    return effective, records


def holdings_summary(raw):
    effective, records = holdings_table(raw)
    return {
        "as_of_date": effective,
        "record_count": len(records),
        "tickered_rows": sum(row["B"] != "-" for row in records),
        "untickered_lines": [
            {"name": row["A"], "currency": row["H"]} for row in records if row["B"] == "-"
        ],
        "negative_weight_lines": [
            {"name": " ".join(row["A"].split()), "ticker": row["B"]}
            for row in records
            if Decimal(row["E"]) < 0
        ],
    }


def share_history(raw):
    rows = issuer_rows(raw)
    if rows[2] != {"A": "Date", "B": "NAV", "C": "Shares Outstanding", "D": "Total Net Assets"}:
        raise ValueError("Unexpected XLF NAV format")
    result = {}
    for row in rows[3:]:
        if not {"B", "C", "D"}.intersection(row):
            continue
        effective = statement_date(row["A"])
        if effective in result:
            raise ValueError("Repeated date in XLF shares history")
        quantity = row.get("C")
        if quantity in (None, "-"):
            result[effective] = None
            continue
        shares = Decimal(quantity)
        if not shares.is_finite() or shares <= 0 or shares != shares.to_integral_value():
            raise ValueError("XLF shares outstanding must be a positive whole number")
        result[effective] = int(shares)
    if not result:
        raise ValueError("XLF shares outstanding history is empty")
    return result


def archive_source(path, key):
    url = BASE_URL + SOURCES[key]
    response = requests.get(url, timeout=15, allow_redirects=False)
    received = datetime.now(UTC)
    response.raise_for_status()
    if response.status_code != 200 or response.headers.get("Content-Type") != WORKBOOK_TYPE:
        raise ValueError(f"Unexpected HTTP response for {key}")
    raw = response.content
    publish(
        safe_path(path),
        {
            "symbol": "XLF",
            "source_url": url,
            "retrieved_at_utc": received,
            "content_type": WORKBOOK_TYPE,
            "sha256": sha256(raw).hexdigest(),
            "body": base64.b64encode(raw).decode("ascii"),
        },
    )


def read_source(path, key, *, available_by=None):
    receipt = safe_path(path).read_bytes()
    record = json.loads(receipt)
    received = utc(datetime.fromisoformat(record["retrieved_at_utc"]))
    if available_by is not None and received > utc(available_by):
        return None
    raw = base64.b64decode(record["body"], validate=True)
    if (
        record["source_url"] != BASE_URL + SOURCES[key]
        or record["symbol"] != "XLF"
        or record["content_type"] != WORKBOOK_TYPE
        or record["sha256"] != sha256(raw).hexdigest()
    ):
        raise ValueError("Issuer receipt does not match the requested file and digest")
    return raw, received, sha256(receipt).hexdigest()


def run_audit(directory, session):
    calendar = schedule(str(session - timedelta(days=14)), str(session))
    if len(calendar) < 2 or calendar.index[-1].date() != session:
        raise ValueError("The requested date must be an exchange session")
    previous = calendar.index[-2].date()
    cutoff = calendar.open.iloc[-1].to_pydatetime() + timedelta(minutes=30)
    holdings_raw, holdings_received, holdings_digest = read_source(
        directory / "holdings.json", "holdings"
    )
    nav_raw, nav_received, nav_digest = read_source(directory / "nav.json", "nav")
    holdings = holdings_summary(holdings_raw)
    shares = share_history(nav_raw)
    same_date_shares = shares.get(holdings["as_of_date"])
    checks = {
        "both_receipts_by_cutoff": max(holdings_received, nav_received) <= cutoff,
        "holdings_match_preceding_session": holdings["as_of_date"] == previous,
        "same_date_shares_outstanding_available": same_date_shares is not None,
    }
    return {
        "scope": "issuer_file_coverage_only",
        "session_date_et": session,
        "preceding_session_date_et": previous,
        "decision_cutoff_at_utc": cutoff,
        "holdings": holdings,
        "latest_nav_date": max(shares),
        "shares_outstanding_on_holdings_date": same_date_shares,
        "retrieval_times_utc": {"holdings": holdings_received, "nav": nav_received},
        "source_receipt_sha256": {"holdings": holdings_digest, "nav": nav_digest},
        "checks": checks,
        "issuer_inputs_ready": all(checks.values()),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument(
        "--reuse", help="Check a retained attempt name instead of fetching new bytes"
    )
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        root = safe_path(root / ARCHIVE / args.session.isoformat())
        attempt = args.reuse or datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
        if not re.fullmatch(r"\d{8}T\d{12}Z", attempt):
            raise ValueError("Unexpected issuer archive attempt name")
        directory = safe_path(root / attempt)
        if not args.reuse:
            directory.mkdir(parents=True, mode=0o700, exist_ok=False)
            for key in SOURCES:
                archive_source(directory / f"{key}.json", key)
        result = run_audit(directory, args.session)
        publish(safe_path(directory / "report.json"), result)
    except (*INCOMPLETE, requests.RequestException) as error:
        parser.error(str(error))
    print(json.dumps(result, default=str, sort_keys=True))
    print(f"Issuer source receipt: {directory / 'report.json'}")
    return int(not result["issuer_inputs_ready"])


if __name__ == "__main__":
    raise SystemExit(main())
