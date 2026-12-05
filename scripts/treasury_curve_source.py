"""Validate the U.S. Treasury daily par yield curve exports and publisher manifest."""

import json
from datetime import date, datetime
from decimal import Decimal
from hashlib import sha256
from xml.etree import ElementTree as ET

from public_http_receipt import stamp

BASE = "https://home.treasury.gov"
RATE_TYPE = "daily_treasury_yield_curve"
CURRENT = f"/api/rates/{RATE_TYPE}/current.json"
MANIFEST = "/api/rates/manifest.json"
CURRENT_XML = (
    "/resource-center/data-chart-center/interest-rates/current-month/"
    "par-yield-curve/xml/current-month.xml"
)
ATOM = "{http://www.w3.org/2005/Atom}"
DATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices}"
METADATA = "{http://schemas.microsoft.com/ado/2007/08/dataservices/metadata}"
FIELDS = {"2y": "BC_2YEAR", "10y": "BC_10YEAR"}


def treasury_rows(body, month):
    feed = ET.fromstring(body)
    if feed.tag != f"{ATOM}feed" or any(
        link.get("rel") == "next" for link in feed.findall(f"{ATOM}link")
    ):
        raise ValueError("Expected one unpaginated monthly Treasury Atom feed")
    rows = {}
    for entry in feed.findall(f"{ATOM}entry"):
        properties = entry.find(f"{ATOM}content/{METADATA}properties")
        if properties is None:
            raise ValueError("Treasury curve entry lacks its properties")
        raw_date = properties.findtext(f"{DATA}NEW_DATE")
        if raw_date is None:
            raise ValueError("Treasury curve entry lacks its source date")
        session = datetime.strptime(raw_date, "%Y-%m-%dT00:00:00").date()
        if session.replace(day=1) != month or session in rows:
            raise ValueError(f"Unexpected or duplicate Treasury curve date {session}")
        maturities = {}
        for maturity, field in FIELDS.items():
            value = properties.findtext(f"{DATA}{field}")
            if value is None or value == "":
                continue
            level = Decimal(value)
            if not level.is_finite():
                raise ValueError(f"Invalid Treasury {maturity} yield on {session}")
            maturities[maturity] = level
        rows[session] = maturities
    return rows


def verify_release(bodies, first_received):
    manifest, current = (json.loads(bodies[path]) for path in (MANIFEST, CURRENT))
    if (
        manifest["schema_version"] != 1
        or manifest["pipeline"] != "dfu-rates-publisher"
        or manifest["manifest_path"] != MANIFEST
        or manifest["complete"] is not True
        or current["schema_version"] != 1
        or current["render_mode"] != "rate_type"
        or current["legacy_type"] != RATE_TYPE
        or current["rate_type"] != "par_yield_curve"
        or current["complete"] is not True
    ):
        raise ValueError("Unexpected Treasury rate publication contract")
    effective = date.fromisoformat(current["effective_date"])
    published = stamp(current["published_at"])
    if (
        date.fromisoformat(manifest["effective_date"]) != effective
        or stamp(manifest["published_at"]) != published
        or published.date() < effective
        or published > first_received
    ):
        raise ValueError("Treasury manifest and current artifact publication clocks disagree")
    for path in (CURRENT, CURRENT_XML):
        entries = [item for item in manifest["artifacts"] if item["path"] == path]
        if len(entries) != 1:
            raise ValueError(f"Treasury manifest lacks a unique entry for {path}")
        entry = entries[0]
        if (
            entry["bytes"] != len(bodies[path])
            or entry["sha256"] != sha256(bodies[path]).hexdigest()
        ):
            raise ValueError(f"Treasury artifact does not match the manifest for {path}")

    row = current["current"]
    if datetime.strptime(row["Date"], "%m/%d/%Y").date() != effective:
        raise ValueError("Treasury current row disagrees with the release date")
    pair = {"2y": Decimal(row["2 Yr"]), "10y": Decimal(row["10 Yr"])}
    xml_dates = treasury_rows(bodies[CURRENT_XML], effective.replace(day=1))
    if max(xml_dates, default=None) != effective or pair != xml_dates[effective]:
        raise ValueError("Treasury current JSON and current-month XML disagree on the pair")
    return effective, published
