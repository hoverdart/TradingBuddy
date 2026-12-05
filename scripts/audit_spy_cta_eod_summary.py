"""Compare public CTA closing summaries with the fixed SPY close evidence."""

import argparse
import csv
import json
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from fractions import Fraction
from io import StringIO
from pathlib import Path
from zoneinfo import ZoneInfo

import requests
from audit_cta_trade_revisions import BASE, capture_summary, verified_body
from audit_sector_close_auctions import ARCA, arca_close
from audit_spy_arca_close import OFFICIAL_CLOSE
from audit_spy_nyse_eod_samples import ARCHIVE as NYSE_ARCHIVE
from audit_spy_nyse_eod_samples import DATES as NYSE_SAMPLE_DATES
from audit_spy_nyse_eod_samples import price_fields, read_sample, text_rows
from audit_spy_official_close_coverage import ARCHIVE as SIP_ARCHIVE
from audit_spy_official_close_coverage import INPUT_AUDIT_SHA256, bound_auctions, bound_daily_bars
from bs4 import BeautifulSoup
from check_sector_data_pilot import timestamp
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-cta-eod-summary-v1")
DATES = ("2019-08-12", *NYSE_SAMPLE_DATES)
EASTERN = ZoneInfo("America/New_York")
CTA_ARCA = "NYSE-ARCA"
COLUMNS = (
    "Msg Cat/Type",
    "TransTime",
    "SeqNum",
    "Symbol",
    "instrumentType",
    "partiId",
    "prevClosePriceDate",
    "lastClosePrice",
    "primaryListingMarketPartiId",
)


def eod_name(day):
    return f"CTA.Summary.EODSUM.{day.replace('-', '')}.csv"


def listed_dates(body, sessions):
    html = BeautifulSoup(body, "html.parser")
    title = html.find("h1")
    if title is None or title.get_text(strip=True) != "Index of /cts_summary_files/":
        raise ValueError("Unexpected CTA file inventory")
    names = {link["href"] for link in html.select("pre a[href]")}
    return [day for day in sessions if eod_name(day) in names]


def inventory(archive, sessions, fetch):
    path = checked_path(archive / "inventory.json")
    exists = path.is_file()
    if not exists and not fetch:
        raise ValueError("Missing CTA file inventory. Use --fetch.")
    record = json.loads(path.read_bytes()) if exists else request(BASE)
    body, received = verify_response(record, BASE, now_utc())
    if not body or record["http_status"] != 200 or record["error"] is not None:
        raise ValueError(f"Unusable CTA file inventory: HTTP {record['http_status']}")
    listed = listed_dates(body, sessions)
    if not exists:
        publish(path, record)
    return {
        "requested_sessions": len(sessions),
        "files_listed": len(listed),
        "missing_file_dates_et": sorted(sessions.keys() - set(listed)),
        "url": BASE,
        "received_at_utc": received.isoformat(),
        "body_sha256": record["body_sha256"],
        "receipt_sha256": sha256(path),
    }


def read_summary(body, session, close):
    rows = csv.reader(StringIO(body.decode("utf-8-sig")), strict=True)
    banner = next(rows, [])
    words = banner[0].split() if len(banner) == 1 else []
    if len(words) != 7 or words[-1] != "prod":
        raise ValueError("Unexpected CTA EOD summary banner")
    created = datetime.strptime(" ".join([*words[:4], words[5]]), "%a %b %d %H:%M:%S %Y")
    created = created.replace(tzinfo=EASTERN)
    if created.date() != session or created.tzname() != words[4]:
        raise ValueError("CTA EOD summary banner disagrees with the session date or zone")
    header = next(rows, [])
    if not set(COLUMNS).issubset(header) or len(header) != len(set(header)):
        raise ValueError("Unexpected CTA EOD summary columns")
    kind_index = header.index("Msg Cat/Type")
    symbol_index = header.index("Symbol")
    by_time = {}
    row_count = 0
    for row in rows:
        if row == [f"total {row_count}"]:
            if any(rows):
                raise ValueError("Additional rows follow the CTA EOD summary total")
            break
        if len(row) != len(header) or row[kind_index] not in ("ConsEOD", "PartEOD"):
            raise ValueError("Invalid CTA EOD summary row or trailer")
        row_count += 1
        if row[symbol_index].strip() != "SPY":
            continue
        fields = dict(zip(header, row, strict=True))
        kind = fields["Msg Cat/Type"]
        participant = fields["partiId"]
        if kind == "PartEOD" and participant != CTA_ARCA:
            continue
        if fields["instrumentType"] != "Equity" or (
            kind == "ConsEOD" and fields["primaryListingMarketPartiId"] != CTA_ARCA
        ):
            raise ValueError("CTA summary SPY listing identity disagrees")
        clock = datetime.strptime(fields["TransTime"], "_%H:%M:%S.%f").time()
        transmitted = datetime.combine(session, clock, EASTERN).astimezone(UTC)
        if not close <= transmitted <= created:
            raise ValueError("CTA summary SPY transmission time falls outside the file window")
        snapshot = by_time.setdefault(transmitted, {})
        price = Decimal(fields["lastClosePrice"])
        if (
            kind in snapshot
            or fields["prevClosePriceDate"] != "_"
            or not price.is_finite()
            or price <= 0
        ):
            raise ValueError("Invalid, duplicate, or carried-forward CTA summary SPY close")
        snapshot[kind] = {
            "price_usd": str(price),
            "last_participant": participant,
            "sequence": fields["SeqNum"],
        }
    else:
        raise ValueError("CTA EOD summary trailer is missing")
    if not by_time or any(pair.keys() != {"ConsEOD", "PartEOD"} for pair in by_time.values()):
        raise ValueError("CTA summary lacks a complete SPY close pair")
    return {
        "row_count": row_count,
        "summary_file_created_at_utc": created.astimezone(UTC).isoformat(),
        "iterations": [
            {
                "transmitted_at_utc": at.isoformat(),
                "consolidated": pair["ConsEOD"],
                "arca_participant": pair["PartEOD"],
            }
            for at, pair in sorted(by_time.items())
        ],
    }


def summary_receipt(directory, day, fetch):
    url = BASE + eod_name(day)
    capture_by_time = []
    for candidate in directory.glob("*/receipt.json"):
        candidate = checked_path(candidate)
        record = json.loads(candidate.read_bytes())
        received = stamp(record["received_at_utc"])
        if (
            record["url"] != url
            or record["session_date_et"] != day
            or not stamp(record["requested_at_utc"]) <= received <= now_utc()
        ):
            raise ValueError("CTA EOD summary receipt provenance disagrees")
        if record["http_status"] == 200:
            capture_by_time.append((received, candidate, record))
    if capture_by_time:
        received, path, record = max(capture_by_time, key=lambda item: item[:2])
    elif fetch:
        path = checked_path(
            capture_summary(directory, url, date.fromisoformat(day)) / "receipt.json"
        )
        record = json.loads(path.read_bytes())
        received = stamp(record["received_at_utc"])
    else:
        raise ValueError(f"CTA EOD summary is missing for {day}. Use --fetch.")
    if record["http_status"] != 200:
        raise ValueError(f"CTA EOD summary for {day} returned HTTP {record['http_status']}")
    return verified_body(path, record), {
        "url": url,
        "received_at_utc": received.isoformat(),
        "http_last_modified": record["headers"].get("Last-Modified"),
        "body_sha256": record["body_sha256"],
        "receipt_sha256": sha256(path),
    }


def compare_iteration(row, raw_daily, arca_trade, official_prices, nyse_primary):
    for name in ("consolidated", "arca_participant"):
        field = row[name]
        price = Fraction(field["price_usd"])
        field.update(
            matches_alpaca_raw_daily=price == raw_daily,
            matches_arca_closing_trade=price == arca_trade,
            matches_arca_official_close_message=price in official_prices
            if official_prices
            else None,
            matches_nyse_primary_close_sample=price == nyse_primary
            if nyse_primary is not None
            else None,
        )


def audit(root, *, fetch=False):
    root = _check(root, collection=True)
    archive = checked_path(root / ARCHIVE)
    calendar, prices, raw_hash = bound_daily_bars(root)
    close_by_date = {str(day.date()): close for day, close in calendar.close.items()}
    auctions, auction_evidence = bound_auctions(checked_path(root / SIP_ARCHIVE), close_by_date)
    arca_trades = {
        day: arca_close(auctions.get(day, ()), close) for day, close in close_by_date.items()
    }
    index = inventory(archive, close_by_date, fetch)
    sessions = {}
    for day in DATES:
        close = close_by_date[day]
        body, source = summary_receipt(checked_path(archive / day), day, fetch)
        result = read_summary(body, date.fromisoformat(day), close)
        status, _, trade = arca_trades[day]
        if status != "present":
            raise ValueError(f"Unusable Arca closing-trade comparison on {day}")
        official = [
            {"price_usd": str(row["p"]), "timestamp_utc": timestamp(row).isoformat()}
            for row in auctions[day]
            if (row["x"], row["c"]) == (ARCA, OFFICIAL_CLOSE)
        ]
        official_prices = {Fraction(row["price_usd"]) for row in official}
        primary, sample_receipt = None, None
        if day in NYSE_SAMPLE_DATES:
            sample, sample_receipt = read_sample(
                checked_path(root / NYSE_ARCHIVE), day, "txt", False
            )
            primary = Fraction(
                price_fields(text_rows(sample, ("SPY",))["SPY"], day)[
                    "Primary Exchange Close Price"
                ]
            )
        for iteration in result["iterations"]:
            compare_iteration(iteration, prices[day], trade, official_prices, primary)
        sessions[day] = {
            **result,
            "cta_receipt": source,
            "arca_official_close_messages": official,
            "nyse_primary_close_sample_receipt": sample_receipt,
        }
    return {
        "scope": "historical_cta_spy_summary_sample_comparison",
        "original_local_availability": "unknown",
        "file_inventory": index,
        "arca_auction_price_evidence": {
            "qualifying_round_lot_auction_sessions": sum(
                status == "present" for status, _, _ in arca_trades.values()
            ),
            "sessions_without_qualifying_auction": [
                day for day, (status, _, _) in arca_trades.items() if status != "present"
            ],
            "sessions_reported_at_least_one_minute_after_close": [
                day
                for day, (_, delay, _) in arca_trades.items()
                if delay is not None and delay >= 60_000_000_000
            ],
        },
        "source_hashes": {
            "input_audit": INPUT_AUDIT_SHA256,
            "raw_daily_bars": raw_hash,
            "sip_auction_archive": auction_evidence["archive_sha256"],
        },
        "samples": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true", help="Archive missing public CTA evidence")
    args = parser.parse_args()
    try:
        report = audit(args.root, fetch=args.fetch)
        publish(
            checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage.json"), report
        )
        print(json.dumps(report, indent=2))
    except (
        csv.Error,
        InvalidOperation,
        KeyError,
        OSError,
        RuntimeError,
        TypeError,
        ValueError,
        requests.RequestException,
    ) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
