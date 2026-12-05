"""Verify FINRA daily off-exchange short-sale volume coverage for XLF and SPY."""

import argparse
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import NamedTuple

from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import write_json

ARCHIVE = Path("data/quarantine/finra-short-sale-volume-pilot-v1/pilot-http")
BASE_URL = "https://cdn.finra.org/equity/regsho/daily/"
FIRST = date(2026, 11, 30)
LAST = date(2026, 12, 4)
SYMBOLS = ("XLF", "SPY")
FACILITIES = {"FNQC": "B", "FNRA": "D", "FNYX": "N", "FNSQ": "Q"}
FIELDS = ("short_volume", "short_exempt_volume", "total_volume")
HEADER = "Date|Symbol|ShortVolume|ShortExemptVolume|TotalVolume|Market"
SHARES = re.compile(r"[0-9]+(?:\.[0-9]{1,6})?")


class Volume(NamedTuple):
    """Published counts and facility codes from one FINRA row."""

    shares: tuple[Decimal, Decimal, Decimal]
    markets: frozenset[str]


def file_name(session, source):
    return f"{source}shvol{session:%Y%m%d}.txt"


def pilot_sessions():
    return schedule(FIRST.isoformat(), LAST.isoformat()).index.date


def receipt_path(root, session, source):
    return _check(root / f"{session:%Y%m%d}-{source}.json", collection=True)


def capture_pilot(root):
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    sources = [(session, "CNMS") for session in pilot_sessions()]
    sources.extend((LAST, source) for source in FACILITIES)
    for session, source in sources:
        path = receipt_path(root, session, source)
        if path.exists():
            continue
        receipt = request(
            BASE_URL + file_name(session, source), headers={"Accept-Encoding": "identity"}
        )
        try:
            write_json(path, receipt)
        except FileExistsError:
            pass


def parse_daily_file(body, session, source):
    lines = body.decode("ascii").splitlines()
    if len(lines) < 2 or lines[0] != HEADER or lines[-1] != str(len(lines) - 2):
        raise ValueError("FINRA header or trailer does not match the file")
    expected_day = session.strftime("%Y%m%d")
    permitted_markets = set(FACILITIES.values()) if source == "CNMS" else {FACILITIES[source]}
    seen, selected = set(), {}
    for line in lines[1:-1]:
        day, symbol, short, exempt, total, market_codes = line.split("|")
        if day != expected_day or not symbol or symbol in seen:
            raise ValueError("Wrong FINRA trade date or duplicate symbol")
        seen.add(symbol)
        codes = market_codes.split(",")
        markets = frozenset(codes)
        if len(codes) != len(markets) or not markets <= permitted_markets:
            raise ValueError("Unexpected or repeated FINRA reporting facility")
        raw_counts = (short, exempt, total)
        if not all(SHARES.fullmatch(value) for value in raw_counts):
            raise ValueError("Invalid FINRA share quantity")
        short_count, exempt_count, total_count = map(Decimal, raw_counts)
        if not exempt_count <= short_count <= total_count:
            raise ValueError("FINRA short or short-exempt volume exceeds its inclusive total")
        if symbol in SYMBOLS:
            selected[symbol] = Volume((short_count, exempt_count, total_count), markets)
    return len(seen), selected


def inspect_receipt(archive, session, source, as_of, *, expected_url=None):
    url = expected_url if expected_url is not None else BASE_URL + file_name(session, source)
    body, received = verify_response(archive, url, as_of)
    if body is None:
        return {"status": "not_yet_received"}, {}
    info = {
        "requested_at_utc": archive["requested_at_utc"],
        "http_received_at_utc": received.isoformat(),
        "body_sha256": archive["body_sha256"],
        "http_status": archive["http_status"],
    }
    if archive["http_status"] != 200 or archive["error"] is not None:
        return {**info, "status": "http_unavailable"}, {}
    count, rows = parse_daily_file(body, session, source)
    return {
        **info,
        "status": "verified_file",
        "source_row_count": count,
        "covered_symbols": sorted(rows),
    }, rows


def audit_file(path, session, source, as_of):
    try:
        archive = json.loads(path.read_bytes())
    except FileNotFoundError:
        return {"status": "missing_receipt"}, {}
    return inspect_receipt(archive, session, source, as_of)


def reconcile_symbol(symbol, consolidated, facilities):
    aggregate = consolidated.get(symbol)
    if aggregate is None:
        return {"status": "missing_consolidated_symbol"}
    components = [rows[symbol] for rows in facilities.values() if symbol in rows]
    markets = frozenset().union(*(row.markets for row in components))
    if markets != aggregate.markets:
        return {"status": "reporting_facilities_disagree"}
    columns = zip(*(row.shares for row in components), strict=True)
    counts = tuple(sum(values, Decimal(0)) for values in columns)
    fields = [
        name
        for name, actual, expected in zip(FIELDS, counts, aggregate.shares, strict=True)
        if actual == expected
    ]
    return {
        "status": "agrees" if len(fields) == len(FIELDS) else "share_counts_disagree",
        "reporting_facilities": sorted(markets),
        "matching_share_fields": fields,
    }


def pilot(root, as_of):
    listings, reference = {}, {}
    for session in pilot_sessions():
        summary, rows = audit_file(receipt_path(root, session, "CNMS"), session, "CNMS", as_of)
        listings[session.isoformat()] = summary
        if session == LAST:
            reference = rows
    checks, components = {}, {}
    for source in FACILITIES:
        checks[source], components[source] = audit_file(
            receipt_path(root, LAST, source), LAST, source, as_of
        )
    complete = all(row["status"] == "verified_file" for row in checks.values())
    return {
        "scope": "finra_short_sale_volume_source_coverage",
        "as_of_utc": as_of.isoformat(),
        "symbols": list(SYMBOLS),
        "consolidated_files": listings,
        "facility_comparison_session_et": LAST.isoformat(),
        "facility_files": checks,
        "facility_reconciliation": {
            symbol: reconcile_symbol(symbol, reference, components)
            if complete
            else {"status": "missing_verified_facility_file"}
            for symbol in SYMBOLS
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ARCHIVE)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--capture", action="store_true", help="capture the missing pilot files")
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.capture or args.as_of > now):
        parser.error("--as-of requires a read-only audit and a current or earlier clock")
    try:
        root = _check(args.root, collection=True)
        if args.capture:
            capture_pilot(root)
        result = pilot(root, args.as_of or now_utc())
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
