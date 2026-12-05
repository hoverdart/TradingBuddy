"""Compare public CTA closing summaries with the fixed SPY close evidence."""

import argparse
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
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
LEGACY_COLUMNS = (
    "MsgCat",
    "MsgType",
    "Network",
    "SeqNum",
    "OutputTime",
    "Symbol",
    "Suffix",
    "PartId",
    "PrClsDate",
    "HighPrice",
    "LowPrice",
    "LastPrice",
    "TotVolume",
    "OpenPrice",
    "Tick",
    "FinStat",
    "ShortSale",
)
LEGACY_KINDS = {"Con_EOD": "ConsEOD", "Part_EOD": "PartEOD"}
LEGACY_WIDTHS = {"Con_EOD": 17, "Part_EOD": 15}
FILE_WORKERS = 4
DAY_ERRORS = (
    csv.Error,
    InvalidOperation,
    KeyError,
    OSError,
    TypeError,
    ValueError,
    requests.RequestException,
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


def summary_fields(row, header, legacy):
    fields = dict(zip(header, row, strict=not legacy))
    if legacy:
        if fields["Suffix"].strip():
            return None
        if fields["MsgCat"] != "Equity" or fields["Network"] != "B":
            raise ValueError("Legacy CTA summary SPY tape or asset class disagrees")
        participant = fields["PartId"]
        return (
            LEGACY_KINDS[fields["MsgType"]],
            CTA_ARCA if participant == "NYSE_ARCA" else participant,
            fields["PrClsDate"].strip(),
            fields["OutputTime"],
            fields["LastPrice"].removeprefix("_"),
            fields["SeqNum"],
        )
    if fields["instrumentType"] != "Equity" or (
        fields["Msg Cat/Type"] == "ConsEOD" and fields["primaryListingMarketPartiId"] != CTA_ARCA
    ):
        raise ValueError("CTA summary SPY listing identity disagrees")
    return (
        fields["Msg Cat/Type"],
        fields["partiId"],
        "" if fields["prevClosePriceDate"] == "_" else fields["prevClosePriceDate"],
        fields["TransTime"],
        fields["lastClosePrice"],
        fields["SeqNum"],
    )


def read_summary(body, session, close):
    rows = csv.reader(StringIO(body.decode("utf-8-sig")), strict=True)
    banner = next(rows, [])
    words = banner[0].split() if len(banner) == 1 else []
    if len(words) != 7 or words[-1] != "prod":
        raise ValueError("Unexpected CTA EOD summary banner")
    created = datetime.strptime(" ".join([*words[:4], words[5]]), "%a %b %d %H:%M:%S %Y")
    created = created.replace(tzinfo=EASTERN)
    header = next(rows, [])
    legacy = tuple(header) == LEGACY_COLUMNS
    # The legacy exporter prints EST even when its Eastern clocks are on daylight time.
    accepted_zones = {"EST", created.tzname()} if legacy else {created.tzname()}
    if created.date() != session or words[4] not in accepted_zones:
        raise ValueError("CTA EOD summary banner disagrees with the session date or zone")
    if not legacy and (not set(COLUMNS).issubset(header) or len(header) != len(set(header))):
        raise ValueError("Unexpected CTA EOD summary columns")
    kind_index = header.index("MsgType" if legacy else "Msg Cat/Type")
    widths = LEGACY_WIDTHS if legacy else dict.fromkeys(("ConsEOD", "PartEOD"), len(header))
    symbol_index = header.index("Symbol")
    iterations = []
    consolidated_at = None
    last_selected_at = None
    row_count = 0
    for row in rows:
        if len(row) == 1:
            # The legacy trailer counts the column header as well as the data rows.
            trailer = str(row_count + 1) if legacy else f"total {row_count}"
            if row[0] != trailer:
                raise ValueError("Invalid CTA EOD summary row or trailer")
            if any(rows):
                raise ValueError("Additional rows follow the CTA EOD summary total")
            break
        # Some legacy consolidated rows carry a spare empty column after ShortSale.
        if legacy and len(row) == len(header) + 1 and row[-1] == "":
            row.pop()
        if len(row) <= symbol_index or len(row) != widths.get(row[kind_index]):
            raise ValueError("Invalid CTA EOD summary row or trailer")
        row_count += 1
        if row[symbol_index].strip() != "SPY":
            continue
        fields = summary_fields(row, header, legacy)
        if fields is None:
            continue
        kind, participant, carried, output_time, last_price, sequence = fields
        if kind == "PartEOD" and participant != CTA_ARCA:
            continue
        clock = datetime.strptime(output_time, "_%H:%M:%S.%f").time()
        transmitted = datetime.combine(session, clock, EASTERN).astimezone(UTC)
        if not close <= transmitted <= created:
            raise ValueError("CTA summary SPY transmission time falls outside the file window")
        if last_selected_at is not None and transmitted < last_selected_at:
            raise ValueError("CTA summary SPY transmission time moved backward")
        last_selected_at = transmitted
        price = Decimal(last_price)
        if carried or not price.is_finite() or price <= 0:
            raise ValueError("Invalid or carried-forward CTA summary SPY close")
        evidence = {
            "price_usd": str(price),
            "last_participant": participant,
            "sequence": sequence,
        }
        if kind == "ConsEOD":
            if consolidated_at is not None and (
                "arca_participant" not in iterations[-1] or transmitted <= consolidated_at
            ):
                raise ValueError("CTA summary lacks an ordered, complete SPY close pair")
            consolidated_at = transmitted
            iterations.append(
                {"transmitted_at_utc": transmitted.isoformat(), "consolidated": evidence}
            )
        else:
            if (
                consolidated_at is None
                or "arca_participant" in iterations[-1]
                or (legacy and int(sequence) <= int(iterations[-1]["consolidated"]["sequence"]))
            ):
                raise ValueError("Misordered or duplicate Arca summary SPY row")
            # The file can cross a clock tick between consolidated and participant rows.
            if transmitted != consolidated_at:
                evidence["transmitted_at_utc"] = transmitted.isoformat()
            iterations[-1]["arca_participant"] = evidence
    else:
        raise ValueError("CTA EOD summary trailer is missing")
    if not iterations or "arca_participant" not in iterations[-1]:
        raise ValueError("CTA summary lacks a complete SPY close pair")
    return {
        "row_count": row_count,
        "summary_file_created_at_utc": created.astimezone(UTC).isoformat(),
        "iterations": iterations,
    }


def summary_receipt(directory, day, fetch):
    url = BASE + eod_name(day)
    captures = []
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
        captures.append((received, candidate, record))
    successful = [item for item in captures if item[2]["http_status"] == 200]
    if successful or (captures and not fetch):
        received, path, record = max(successful or captures, key=lambda item: item[:2])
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


def compare_day(day, close, archive, nyse_archive, raw_daily, auction_rows, arca_trade, fetch):
    body, source = summary_receipt(checked_path(archive / day), day, fetch)
    result = read_summary(body, date.fromisoformat(day), close)
    status, _, trade = arca_trade
    if status != "present":
        raise ValueError(f"Unusable Arca closing-trade comparison on {day}")
    official = [
        {"price_usd": str(row["p"]), "timestamp_utc": timestamp(row).isoformat()}
        for row in auction_rows
        if (row["x"], row["c"]) == (ARCA, OFFICIAL_CLOSE)
    ]
    official_prices = {Fraction(row["price_usd"]) for row in official}
    primary, sample_receipt = None, None
    if day in NYSE_SAMPLE_DATES:
        sample, sample_receipt = read_sample(nyse_archive, day, "txt", False)
        primary = Fraction(
            price_fields(text_rows(sample, ("SPY",))["SPY"], day)["Primary Exchange Close Price"]
        )
    for iteration in result["iterations"]:
        compare_iteration(iteration, raw_daily, trade, official_prices, primary)
    return {
        **result,
        "cta_receipt": source,
        "arca_official_close_messages": official,
        "nyse_primary_close_sample_receipt": sample_receipt,
    }


def compare_grid(days, compare, progress):
    sessions, failures = {}, {}
    with ThreadPoolExecutor(max_workers=FILE_WORKERS) as workers:
        pending = {workers.submit(compare, day): day for day in days}
        for completed, future in enumerate(as_completed(pending), 1):
            day = pending[future]
            try:
                sessions[day] = future.result()
            except DAY_ERRORS as error:
                failures[day] = {"error": type(error).__name__, "detail": str(error)}
            if progress and (completed % 10 == 0 or completed == len(days) or day in failures):
                progress(completed, len(days), day, failures.get(day))
    return dict(sorted(sessions.items())), dict(sorted(failures.items()))


def summarize_grid(sessions):
    by_field = {}
    for name in ("arca_participant", "consolidated"):
        revisions = []
        references = {
            key: {"matching_iterations": 0, "differing_iterations": 0, "differing_sessions_et": []}
            for key in ("arca_closing_trade", "alpaca_raw_daily")
        }
        for day, result in sessions.items():
            fields = [row[name] for row in result["iterations"]]
            if len({Fraction(field["price_usd"]) for field in fields}) > 1:
                revisions.append(day)
            for key, counts in references.items():
                matches = sum(field[f"matches_{key}"] for field in fields)
                differences = len(fields) - matches
                counts["matching_iterations"] += matches
                counts["differing_iterations"] += differences
                if differences:
                    counts["differing_sessions_et"].append(day)
        by_field[name] = {**references, "sessions_with_price_changes_et": revisions}
    return {
        "archive_rows_verified": sum(result["row_count"] for result in sessions.values()),
        "spy_summary_iterations_verified": sum(
            len(result["iterations"]) for result in sessions.values()
        ),
        "fields": by_field,
    }


def audit(root, *, fetch=False, full_grid=False, progress=None):
    root = _check(root, collection=True)
    archive = checked_path(root / ARCHIVE)
    calendar, prices, raw_hash = bound_daily_bars(root)
    close_by_date = {str(day.date()): close for day, close in calendar.close.items()}
    auctions, auction_evidence = bound_auctions(checked_path(root / SIP_ARCHIVE), close_by_date)
    arca_trades = {
        day: arca_close(auctions.get(day, ()), close) for day, close in close_by_date.items()
    }
    index = inventory(archive, close_by_date, fetch)
    nyse_archive = checked_path(root / NYSE_ARCHIVE)

    def compare(day):
        return compare_day(
            day,
            close_by_date[day],
            archive,
            nyse_archive,
            prices[day],
            auctions.get(day, ()),
            arca_trades[day],
            fetch,
        )

    if full_grid:
        sessions, failures = compare_grid(tuple(close_by_date), compare, progress)
    else:
        sessions = {day: compare(day) for day in DATES}
    report = {
        "scope": "historical_cta_spy_summary_full_grid"
        if full_grid
        else "historical_cta_spy_summary_sample_comparison",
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
    if full_grid:
        report.update(
            status="incomplete" if failures else "verified",
            dates_verified=len(sessions),
            failures=failures,
            comparisons=summarize_grid(sessions),
        )
    return report


def print_progress(completed, total, day, failure):
    print(
        f"CTA summaries checked {completed}/{total}"
        + (f": {day}: {failure['detail']}" if failure else ""),
        file=sys.stderr,
        flush=True,
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true", help="Archive missing public CTA evidence")
    parser.add_argument(
        "--full-grid", action="store_true", help="Check all fixed formation sessions"
    )
    args = parser.parse_args()
    try:
        report = audit(
            args.root, fetch=args.fetch, full_grid=args.full_grid, progress=print_progress
        )
        complete = report.get("status") != "incomplete"
        if complete:
            filename = "coverage-full.json" if args.full_grid else "coverage.json"
            publish(checked_path(_check(args.root, collection=True) / ARCHIVE / filename), report)
        print(json.dumps(report, indent=2))
    except (*DAY_ERRORS, RuntimeError) as error:
        parser.error(str(error))
    return 0 if complete else 1


if __name__ == "__main__":
    raise SystemExit(main())
