"""Reconcile archived cash distributions on the approved XLF and SPY dates."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from audit_sector_distributions import issuer_history_receipt, parse_issuer_payments
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import archived_response_bytes, decode_archived_pages
from observe_sector_distributions import parse_time
from probe_sector_quote_clock import checked_path

from tradingbuddy.config import parse_config, read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/approved-distribution-reconciliation-v1")
FUNDS = {"SPY": "78462F103", "XLF": "81369Y605"}
SPLITS = ("exploration", "validation")
KIND = "corporate_actions"


def approved_scopes(config_dir):
    raw = (config_dir / "experiment_v0.yaml").read_bytes()
    approval = read_config(config_dir / "replay_approval_v1.yaml")
    experiment = parse_config(raw)
    digest = sha256(raw).hexdigest()
    if (
        approval["experiment_sha256"] != digest
        or tuple(approval["approved_splits"]) != SPLITS
        or experiment["universe"] != ["XLF"]
    ):
        raise ValueError("Expected the approved XLF exploration and validation dates")
    scopes = {
        split: tuple(
            date.fromisoformat(str(experiment["date_splits"][split][edge]))
            for edge in ("start", "end")
        )
        for split in SPLITS
    }
    first, boundary = scopes["exploration"]
    next_start, last = scopes["validation"]
    if not first <= boundary < next_start <= last:
        raise ValueError("Approved date ranges must be ordered and disjoint")
    return scopes, digest


def vendor_request(start, end):
    return {
        "symbols": ",".join(FUNDS),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "data_quality": "all",
        "region": "us",
        "sort": "asc",
        "limit": 1000,
    }


def read_vendor(path, start, end, client, *, available_by=None):
    request = vendor_request(start, end)
    raw = archived_response_bytes(path, KIND, request, client)
    envelope = json.loads(raw)
    receipts = [parse_time(page["retrieved_at_utc"]) for page in envelope["pages"]]
    if not receipts or receipts != sorted(receipts):
        raise ValueError("Vendor page receipts are missing or unordered")
    if available_by is not None and receipts[-1] > available_by:
        return None
    rows = {symbol: {} for symbol in FUNDS}
    counts = Counter()
    for page in decode_archived_pages(envelope, path.name, KIND, request, parse_float=Decimal):
        for category, batch in page["corporate_actions"].items():
            if not batch:
                continue
            counts[category] += len(batch)
            if category != "cash_dividends":
                continue
            for row in batch:
                symbol = row["symbol"]
                process = date.fromisoformat(row["process_date"])
                if symbol not in FUNDS or not start <= process <= end:
                    raise ValueError(
                        "Vendor distribution is outside the requested symbol or processing scope"
                    )
                ex_value = row.get("ex_date")
                if not ex_value:
                    counts["cash_dividends_without_ex_date"] += 1
                    continue
                ex = date.fromisoformat(ex_value)
                if not start <= ex <= end:
                    counts["cash_dividends_outside_ex_date_scope"] += 1
                    continue
                if ex in rows[symbol] or row["cusip"] != FUNDS[symbol]:
                    raise ValueError(
                        f"Ambiguous or wrong vendor distribution identity for {symbol} on {ex}"
                    )
                rate = Decimal(str(row["rate"])) if row.get("rate") is not None else None
                if rate is not None and (not rate.is_finite() or rate <= 0):
                    raise ValueError(f"Invalid vendor cash amount for {symbol} on {ex}")
                rows[symbol][ex] = {
                    "record_date": row.get("record_date"),
                    "payable_date": row.get("payable_date"),
                    "amount_per_share": rate,
                    "process_date": process.isoformat(),
                    "calendar_days_from_ex_date_to_process": (process - ex).days,
                }
    return rows, receipts, sha256(raw).hexdigest(), dict(counts)


def compare_payments(vendor, issuer, start, end):
    vendor = {ex.isoformat(): terms for ex, terms in vendor.items() if start <= ex <= end}
    issuer = {
        ex: terms for ex, terms in issuer.items() if start.isoformat() <= ex <= end.isoformat()
    }
    matched = []
    for ex in sorted(vendor.keys() & issuer.keys()):
        pay, amount, record = issuer[ex]
        vendor_terms = vendor[ex]
        fields = {"payable_date": pay, "amount_per_share": amount, "record_date": record}
        matched.append(
            {
                "ex_date": ex,
                "issuer": fields,
                "vendor": vendor_terms,
                "same_terms": all(
                    value is not None and vendor_terms[key] == value
                    for key, value in fields.items()
                ),
            }
        )
    return {
        "matched_ex_dates": matched,
        "issuer_only_ex_dates": sorted(issuer.keys() - vendor.keys()),
        "vendor_only_ex_dates": sorted(vendor.keys() - issuer.keys()),
    }


def audit(root, config_dir, *, as_of=None, fetch=False):
    scopes, config_digest = approved_scopes(config_dir)
    start, end = scopes["exploration"][0], scopes["validation"][1]
    archive = checked_path(root / ARCHIVE)
    client = HistoricalClient(Credentials.from_environment()) if fetch else None
    vendor_archive = read_vendor(
        checked_path(archive / "vendor.json"), start, end, client, available_by=as_of
    )
    if vendor_archive is None:
        return {"status": "archive_not_yet_received"}
    vendor, page_receipts, digest, counts = vendor_archive
    issuer = {
        symbol: issuer_history_receipt(
            symbol, checked_path(archive / "issuer" / f"{symbol}.json"), fetch, available_by=as_of
        )
        for symbol in FUNDS
    }
    if any(entry is None for entry in issuer.values()):
        return {"status": "archive_not_yet_received"}
    received = max(page_receipts[-1], *(entry[1] for entry in issuer.values()))
    if received > (as_of or datetime.now(UTC)):
        return {"status": "archive_not_yet_received"}

    payments = {
        symbol: parse_issuer_payments(
            body, symbol, start.isoformat(), end.isoformat(), include_record_date=True
        )
        for symbol, (body, _, _) in issuer.items()
    }
    return {
        "status": "verified",
        "scope": "approved_cash_distribution_reconciliation",
        "experiment_sha256": config_digest,
        "available_at_utc": received.isoformat(),
        "original_publication_times": "unobserved",
        "vendor": {
            "process_date_bounds": [start.isoformat(), end.isoformat()],
            "page_receipts_utc": [stamp.isoformat() for stamp in page_receipts],
            "archive_sha256": digest,
            "record_counts": counts,
        },
        "issuer": {
            symbol: {"received_at_utc": stamp.isoformat(), "archive_sha256": source}
            for symbol, (_, stamp, source) in issuer.items()
        },
        "splits": {
            split: {
                "ex_date_bounds": [first.isoformat(), last.isoformat()],
                "funds": {
                    symbol: compare_payments(vendor[symbol], payments[symbol], first, last)
                    for symbol in FUNDS
                },
            }
            for split, (first, last) in scopes.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fetch", action="store_true")
    mode.add_argument("--as-of", type=parse_time)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir() or (args.as_of is not None and args.as_of > datetime.now(UTC)):
            raise ValueError("Expected an existing private archive and a current or earlier clock")
        config = Path(__file__).resolve().parents[1] / "configs"
        report = audit(root, config, as_of=args.as_of, fetch=args.fetch)
        if args.retain and report["status"] == "verified":
            publish(checked_path(root / ARCHIVE / "report.json"), report)
        print(json.dumps(report, default=str, sort_keys=True))
    except (ArithmeticError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
