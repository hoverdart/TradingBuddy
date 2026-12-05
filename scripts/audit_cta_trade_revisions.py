"""Retain public CTS same-day trade-revision files and their local HTTP receipts."""

import argparse
import csv
import json
from collections import Counter
from datetime import date, datetime
from hashlib import sha256
from io import StringIO
from pathlib import Path
from uuid import uuid4

import requests
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/cta-trade-revisions-v1")
BASE = "https://ftp.nyse.com/cts_summary_files/"
BODY_LIMIT = 128 * 1024**2
SYMBOLS = ("SPY", "XLF")
REQUIRED_FIELDS = (
    "Msg Cat/Type",
    "Symbol",
    "ParticipandID",
    "TransTime",
    "ts2",
    "SeqNum",
    "Prn",
    "origPrn",
    "trfInd",
    "saleCondition",
    "origSaleCondition",
    "cancelErrorAct",
)
CORRECTIONS = {"TradeCorrection", "FractionalTradeCorrection"}
CANCEL_ERRORS = {"TradeCancelError", "FractionalTradeCancelError"}


def cxe_directory(root, session):
    return checked_path(root / ARCHIVE / str(session) / "CXE")


def url_for(session):
    return BASE + f"CTA.Summary.CXE.{session:%Y%m%d}.csv"


def capture(root, session):
    return capture_summary(cxe_directory(root, session), url_for(session), session)


def capture_summary(directory, url, session):
    started = now_utc()
    attempt = checked_path(directory / uuid4().hex)
    attempt.mkdir(parents=True)
    digest = sha256()
    size = 0
    with requests.get(
        url,
        headers={"Accept-Encoding": "identity", "Cache-Control": "no-cache"},
        allow_redirects=False,
        timeout=(5, 20),
        stream=True,
    ) as response:
        if response.headers.get("Content-Encoding", "identity") != "identity":
            raise ValueError("CTS summary response has unexpected content encoding")
        length = response.headers.get("Content-Length")
        if length is not None and not 0 <= int(length) <= BODY_LIMIT:
            raise ValueError("CTS summary response exceeds the file size limit")
        with checked_path(attempt / "body").open("xb") as output:
            for chunk in response.iter_content(1024 * 1024):
                size += len(chunk)
                if size > BODY_LIMIT:
                    raise ValueError("CTS summary response exceeds the file size limit")
                output.write(chunk)
                digest.update(chunk)
        received = now_utc()
        if length is not None and size != int(length):
            raise ValueError("CTS summary response length disagrees with the received body")
        receipt = {
            "url": url,
            "session_date_et": str(session),
            "requested_at_utc": started.isoformat(),
            "received_at_utc": received.isoformat(),
            "http_status": response.status_code,
            "headers": {
                name: response.headers[name]
                for name in ("Content-Length", "Content-Type", "Date", "ETag", "Last-Modified")
                if name in response.headers
            },
            "body_sha256": digest.hexdigest(),
            "body_bytes": size,
        }
    publish(checked_path(attempt / "receipt.json"), receipt)
    return attempt


def verified_body(path, record):
    size = record["body_bytes"]
    if type(size) is not int or not 0 <= size <= BODY_LIMIT:
        raise ValueError("Invalid CTS summary receipt body size")
    with checked_path(path.with_name("body")).open("rb") as source:
        body = source.read(size + 1)
    if len(body) != size or sha256(body).hexdigest() != record["body_sha256"]:
        raise ValueError("CTS summary body disagrees with its receipt")
    return body


def read_cxe(body, session, *, selected_symbols=SYMBOLS):
    rows = csv.reader(StringIO(body.decode("utf-8-sig")), strict=True)
    banner = next(rows, [])
    words = banner[0].split() if len(banner) == 1 else []
    if len(words) != 7 or words[-1] != "prod":
        raise ValueError("Unexpected CTS CXE banner")
    banner_date = datetime.strptime(" ".join([*words[:3], words[5]]), "%a %b %d %Y").date()
    if banner_date != session:
        raise ValueError("CTS CXE banner disagrees with the requested session")
    header = next(rows, [])
    if not set(REQUIRED_FIELDS).issubset(header) or len(header) != len(set(header)):
        raise ValueError("Unexpected CTS CXE column names")
    indexes = {field: header.index(field) for field in REQUIRED_FIELDS}
    required_width = max(indexes.values()) + 1
    counts = Counter()
    symbols = {symbol: [] for symbol in selected_symbols}
    for row in rows:
        if len(row) == 1 and row[0].startswith("total "):
            if row[0] != f"total {counts.total()}" or any(rows):
                raise ValueError("CTS CXE total disagrees with the data rows")
            break
        # Some editions omit the final participant summary field from every row.
        if not max(required_width, len(header) - 1) <= len(row) <= len(header):
            raise ValueError("Incomplete or oversized CTS CXE row")
        fields = {field: row[index] for field, index in indexes.items()}
        kind = fields["Msg Cat/Type"]
        action = fields["cancelErrorAct"]
        if kind in CORRECTIONS and action == "":
            revision = "correction"
        elif kind in CANCEL_ERRORS and action in {"1", "2"}:
            revision = "cancel" if action == "1" else "error"
        else:
            raise ValueError("Unsupported CTS CXE message or action")
        counts[revision] += 1
        symbol = fields["Symbol"]
        if symbol in symbols:
            symbols[symbol].append(
                {
                    "revision": revision,
                    "participant": fields["ParticipandID"],
                    "trade_reporting_facility_code": fields["trfInd"],
                    "reported_transmission_time": fields["TransTime"],
                    "reported_timestamp_2": fields["ts2"],
                    "reported_output_sequence": fields["SeqNum"],
                    "participant_reference": fields["Prn"],
                    "prior_participant_reference": fields["origPrn"],
                    "sale_conditions": fields["saleCondition"],
                    "prior_sale_conditions": fields["origSaleCondition"],
                }
            )
    else:
        raise ValueError("CTS CXE trailer is missing")
    return {
        "banner": banner[0],
        "rows": counts.total(),
        "revision_counts": dict(sorted(counts.items())),
        "symbols": symbols,
    }


def audit(root, session, as_of, *, retain=False, selected_symbols=SYMBOLS):
    visible = []
    for path in cxe_directory(root, session).glob("*/receipt.json"):
        receipt_raw = checked_path(path).read_bytes()
        record = json.loads(receipt_raw)
        received = stamp(record["received_at_utc"])
        if received > as_of:
            continue
        if (
            record["url"] != url_for(session)
            or record["session_date_et"] != str(session)
            or stamp(record["requested_at_utc"]) > received
        ):
            raise ValueError("CTS CXE receipt provenance disagrees")
        visible.append((received, path, record, sha256(receipt_raw).hexdigest()))
    report = {"scope": "cta_same_day_trade_revisions", "session_date_et": str(session)}
    if not visible:
        return {**report, "status": "receipt_pending"}
    succeeded = [item for item in visible if item[2]["http_status"] == 200]
    received, path, record, digest = max(succeeded or visible, key=lambda item: item[:2])
    body = verified_body(path, record)
    report |= {
        "url": record["url"],
        "archive_received_at_utc": received.isoformat(),
        "http_status": record["http_status"],
        "receipt_sha256": digest,
        "body_sha256": record["body_sha256"],
    }
    if not succeeded:
        return {**report, "status": "http_unavailable"}
    report |= {"status": "verified", **read_cxe(body, session, selected_symbols=selected_symbols)}
    if retain:
        publish(checked_path(path.with_name("audit.json")), report)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retain", action="store_true")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        if args.fetch:
            capture(root, args.session)
        report = audit(root, args.session, args.as_of or now_utc(), retain=args.retain)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        csv.Error,
        requests.RequestException,
    ) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
