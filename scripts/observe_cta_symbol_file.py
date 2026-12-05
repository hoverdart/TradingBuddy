"""Archive and verify dated CTA symbol reference files for SPY and XLF."""

import argparse
import csv
import json
import re
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/cta-symbol-files-v1")
DIRECTORY = "https://ftp.nyse.com/cta_symbol_files/"
HEADERS = {"Cache-Control": "no-cache"}
FILENAME = re.compile(r"CTA\.Symbol\.File\.(?P<day>[0-9]{8})(?:\.(?P<clock>[0-9]{6}))?\.csv")
EASTERN = ZoneInfo("America/New_York")
SYMBOLS = {"SPY", "XLF"}
ROUND_LOTS = {"1", "10", "40", "100"}
PRICE_INCREMENTS = {"1": "0.01", "2": "0.005"}


def listing_names(body, file_date):
    names = set()
    day = file_date.strftime("%Y%m%d")
    page = BeautifulSoup(body, "html.parser")
    if page.title is None or page.title.get_text(strip=True) != "Index of /cta_symbol_files/":
        raise ValueError("Unexpected CTA symbol-file listing")
    for link in page.find_all("a", href=True):
        name = link["href"]
        match = FILENAME.fullmatch(name)
        if match is not None and match["day"] == day:
            names.add(name)
    return sorted(names)


def generation_clock(name):
    match = FILENAME.fullmatch(name)
    if match is None:
        raise ValueError("Unexpected CTA symbol filename")
    clock = match["clock"]
    if clock is None:
        return None
    local = datetime.strptime(match["day"] + clock, "%Y%m%d%H%M%S").replace(tzinfo=EASTERN)
    return local.astimezone(UTC)


def selected_symbols(body, *, include_close=False):
    rows = csv.DictReader(StringIO(body.decode("utf-8-sig")))
    required = {"Symbol", "PrimaryListingMarketParticipantID", "RoundLotSize", "Test"}
    fields = rows.fieldnames or []
    if not required.issubset(fields) or len(fields) != len(set(fields)):
        raise ValueError("Unexpected CTA symbol-file columns")
    selected = {}
    for row in rows:
        if None in row or None in row.values():
            raise ValueError("Incomplete row in CTA symbol file")
        symbol = row["Symbol"].strip()
        if symbol not in SYMBOLS:
            continue
        lot = row["RoundLotSize"].strip()
        participant = row["PrimaryListingMarketParticipantID"].strip()
        price_increment = row.get("MinimumPricingIncrementIndicator", "").strip()
        if (
            symbol in selected
            or lot not in ROUND_LOTS
            or len(participant) != 1
            or row["Test"].strip() != "0"
            or price_increment not in {"", *PRICE_INCREMENTS}
        ):
            raise ValueError(f"Unresolved or duplicated CTA reference row for {symbol}")
        selected[symbol] = {
            "primary_listing_participant": participant,
            "round_lot_shares": int(lot),
            "minimum_price_increment_indicator": price_increment or None,
            "minimum_quote_increment_usd": PRICE_INCREMENTS.get(price_increment),
        }
        if include_close:
            for name, field in (
                ("primary_previous_close", "PrimaryListingMarketPreviousClosingPrice"),
                ("consolidated_close", "ConsolidatedClosingPrice"),
            ):
                raw = row.get(field, "").strip()
                value = Decimal(raw) if raw else None
                if value is not None and (not value.is_finite() or value < 0):
                    raise ValueError(f"Invalid {name} in CTA reference row for {symbol}")
                selected[symbol][name] = str(value) if value else None
    if set(selected) != SYMBOLS:
        raise ValueError("The CTA symbol file is missing a requested ETF")
    return selected


def capture(root, file_date):
    started = now_utc()
    directory = checked_path(
        root / ARCHIVE / str(file_date) / f"{started:%Y%m%dT%H%M%S.%fZ}-{uuid4().hex}"
    )
    listing = request(DIRECTORY, headers=HEADERS)
    publish(directory / "listing.json", listing)
    if listing["http_status"] != 200 or listing["error"] is not None:
        return {"status": "listing_unavailable", "capture": str(directory)}
    body, observed = verify_response(listing, DIRECTORY, now_utc())
    names = listing_names(body, file_date)
    responses = {}
    for name in names:
        receipt = request(DIRECTORY + name, headers=HEADERS)
        publish(directory / f"{name}.http.json", receipt)
        responses[name] = receipt["http_status"]
    status = "not_listed"
    if names:
        status = "captured" if all(code == 200 for code in responses.values()) else "incomplete"
    return {
        "status": status,
        "file_date_et": str(file_date),
        "listing_received_at_utc": observed.isoformat(),
        "filenames": names,
        "file_http_statuses": responses,
        "capture": str(directory),
    }


def received_file(directory, name, listed_at, cutoff):
    path = checked_path(directory / f"{name}.http.json")
    if not path.is_file():
        return None
    raw = path.read_bytes()
    receipt = json.loads(raw)
    if stamp(receipt["requested_at_utc"]) < listed_at:
        raise ValueError("CTA file was requested before its listing receipt")
    body, received = verify_response(receipt, DIRECTORY + name, cutoff)
    if body is None or receipt["http_status"] != 200 or receipt["error"] is not None:
        return None
    return body, received, sha256(raw).hexdigest()


def audit(root, file_date, cutoff, *, include_close=False):
    day_root = checked_path(root / ARCHIVE / str(file_date))
    names_by_observation = {}
    files = {}
    observed_listings = 0
    for path in day_root.glob("*/listing.json"):
        listing_raw = checked_path(path).read_bytes()
        listing = json.loads(listing_raw)
        body, listed_at = verify_response(listing, DIRECTORY, cutoff)
        if body is None or listing["http_status"] != 200 or listing["error"] is not None:
            continue
        observed_listings += 1
        listing_hash = sha256(listing_raw).hexdigest()
        for name in listing_names(body, file_date):
            generated_at = generation_clock(name)
            if generated_at is not None and generated_at > listed_at:
                raise ValueError("CTA listing contains a file dated after its receipt")
            listed = (listed_at, listing_hash)
            names_by_observation[name] = min(listed, names_by_observation.get(name, listed))
            file = received_file(path.parent, name, listed_at, cutoff)
            if file is None:
                continue
            if name in files and file[0] != files[name][0]:
                raise ValueError(f"CTA changed the contents of an already named file: {name}")
            files[name] = min(file, files.get(name, file), key=lambda value: value[1:])

    ordered_names = sorted(
        names_by_observation, key=lambda name: (generation_clock(name) is not None, name)
    )
    report = {
        "scope": "cta_dated_symbol_reference",
        "file_date_et": str(file_date),
        "as_of_utc": cutoff.isoformat(),
        "verified_listing_receipts": observed_listings,
        "filenames_observed": ordered_names,
    }
    if not ordered_names:
        return {**report, "status": "not_listed" if observed_listings else "listing_unobserved"}
    latest = ordered_names[-1]
    generated_at = generation_clock(latest)
    listed_at, listing_hash = names_by_observation[latest]
    report.update(
        selected_filename=latest,
        generated_at_utc=generated_at.isoformat() if generated_at is not None else None,
        first_listed_by_local_receipt_utc=listed_at.isoformat(),
        listing_receipt_sha256=listing_hash,
    )
    if latest not in files:
        return {**report, "status": "latest_file_unobserved"}
    body, received, receipt_hash = files[latest]
    next_session = None
    if generated_at is not None:
        sessions = schedule(file_date.isoformat(), (file_date + timedelta(days=14)).isoformat())
        if sessions.empty or sessions.index[0].date() != file_date or len(sessions) < 2:
            raise ValueError("Expected a dated CTA file on an exchange session")
        next_session = sessions.index[1].date().isoformat()
    return {
        **report,
        "status": "verified",
        "intended_next_session_date_et": next_session,
        "available_at_utc": received.isoformat(),
        "file_body_sha256": sha256(body).hexdigest(),
        "file_receipt_sha256": receipt_hash,
        "symbols": selected_symbols(body, include_close=include_close),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file-date", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        if not args.audit and (args.as_of is not None or args.retain):
            raise ValueError("--as-of and --retain require --audit")
        now = now_utc()
        cutoff = args.as_of or now
        if cutoff > now:
            raise ValueError("CTA audits require a current or earlier clock")
        report = (
            audit(root, args.file_date, cutoff) if args.audit else capture(root, args.file_date)
        )
        if args.retain:
            name = f"{cutoff:%Y%m%dT%H%M%S.%fZ}.json"
            publish(checked_path(root / ARCHIVE / str(args.file_date) / "audits" / name), report)
        print(json.dumps(report, sort_keys=True))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
