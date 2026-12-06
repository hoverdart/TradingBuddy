"""Audit the event-time coverage of the registered XLF SIP active-interval tape."""

import argparse
import gzip
import json
import zlib
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from itertools import chain, groupby
from math import ceil
from pathlib import Path
from statistics import median

import collect_huber_active as active
import pandas as pd
from check_forward_health import DEFAULT_ROOT, active_quote_pages, active_request, due_sessions
from check_sector_data_pilot import usable_quote
from collect_huber_active_receipts import checked
from opening_quote_clock import MINUTE, checkpoint_cadence, event_books
from quote_update_cadence import SECOND

from tradingbuddy.data.access import _check
from tradingbuddy.research.quote_price_agreement import price_agreement
from tradingbuddy.research.registration import publish, verify_bindings

ARCHIVE = Path("data/quarantine/huber-active-quote-clock-v1")
REGISTRATION = "huber-account-v1"


def displayed_liquidity(minutes, start, duration):
    """Take the last event within each second, without carrying a book forward."""
    spreads, bids, asks = [], [], []
    counts = Counter()
    end = start + duration
    for minute in pd.date_range(start, end, freq="min", inclusive="left"):
        last_books = {
            (stamp - minute) // SECOND: tuple(books.values())
            for stamp, books in event_books(minutes.get(minute, ()), minute, feed="sip")
            if stamp < end
        }
        counts["no_update"] += min(MINUTE, end - minute) // SECOND - len(last_books)
        for books in last_books.values():
            status = price_agreement(
                (row.get("bp"), row.get("ap"), usable_quote(row)) for row in books
            )
            if status != "two_sided_quote":
                counts[status] += 1
                continue
            quote = books[0]
            bid, ask = Decimal(quote["bp"]), Decimal(quote["ap"])
            spreads.append((ask - bid) * 20_000 / (ask + bid))
            if len(books) != 1:
                counts["price_agreement_only"] += 1
                continue
            bid_size, ask_size = quote["bs"], quote["as"]
            if int(bid_size) != bid_size or int(ask_size) != ask_size:
                counts["invalid_share_count"] += 1
                continue
            bids.append(int(bid_size))
            asks.append(int(ask_size))
            counts["unambiguous_depth"] += 1

    def depth(values):
        if not values:
            return None
        ordered = sorted(values)
        return {
            "minimum": ordered[0],
            "p10": ordered[ceil(len(ordered) / 10) - 1],
            "median": median(ordered),
        }

    return {
        "seconds": duration // SECOND,
        "latest_status_counts": dict(counts),
        "spread_sampled_seconds": len(spreads),
        "median_spread_bps": str(round(median(spreads), 6)) if spreads else None,
        "p90_spread_bps": str(round(sorted(spreads)[ceil(len(spreads) * 0.9) - 1], 6))
        if spreads
        else None,
        "bid_displayed_shares": depth(bids),
        "ask_displayed_shares": depth(asks),
    }


def project_minutes(records, start, end, *, include_liquidity=False):
    previous = start
    at_expiry = 0
    by_minute = {}
    for minute, group in groupby(records, key=lambda row: row[0].floor("min")):
        if not previous <= minute <= end:
            raise ValueError("Active SIP quote minutes are outside the ordered request")
        previous = minute
        evidence = list(group)
        if minute == end:
            if any(stamp != end for stamp, _ in evidence):
                raise ValueError("Active SIP quote is after expiry")
            at_expiry = len(evidence)
        else:
            by_minute[minute] = evidence
    intervals = [
        {
            "minute_start_utc": minute.isoformat(),
            "minute_end_utc": (minute + MINUTE).isoformat(),
            **checkpoint_cadence(by_minute.get(minute, ()), minute + MINUTE, feed="sip"),
        }
        for minute in pd.date_range(start, end, freq="min", inclusive="left")
    ]
    result = {
        "minutes": intervals,
        "records_at_exclusive_expiry": at_expiry,
        "active_records": sum(row["records"] for row in intervals),
        "latest_full_book_status_counts": dict(
            Counter(row["latest_event"]["status"] for row in intervals)
        ),
        "latest_price_status_counts": dict(
            Counter(row["latest_event_price_agreement"]["status"] for row in intervals)
        ),
    }
    if include_liquidity:
        result["displayed_liquidity"] = {
            "size_units": "shares",
            "first_minute": displayed_liquidity(by_minute, start, MINUTE),
            "whole_interval": displayed_liquidity(by_minute, start, end - start),
        }
    return result


def audit_session(folder, timing, *, include_liquidity=False):
    manifest = checked(folder / "manifest.json")
    if not manifest.is_file():
        return {"status": "missing_manifest"}
    raw = manifest.read_bytes()
    record = json.loads(raw)
    expected = active_request(timing)
    if record["params"] != expected:
        raise ValueError("Active SIP quote request differs from the registered interval")
    tape = checked(folder / "pages.gz")
    proof = {"request": expected, "manifest_sha256": sha256(raw).hexdigest()}
    if record.get("status") == "exceeds_limit":
        if record["limit"] != active.LIMIT or tape.exists():
            raise ValueError("Inconsistent active SIP byte-cap marker")
        return {**proof, "status": "exceeds_limit"}
    count, size = record["pages"], record["bytes"]
    if type(count) is not int or type(size) is not int or not 0 < 4 * count < size <= active.LIMIT:
        raise ValueError("Invalid active SIP page metadata")
    compressed = tape.read_bytes()
    checksum = sha256(compressed).hexdigest()
    if checksum != record["sha256"]:
        raise ValueError("Changed archived active SIP tape")
    start, end = (pd.Timestamp(expected[field]) for field in ("start", "end"))
    with gzip.GzipFile(fileobj=BytesIO(compressed)) as stream:
        pages = active_quote_pages(
            stream, count, size, start, end, expected["limit"], parse_float=Decimal
        )
        observations = chain.from_iterable(zip(stamps, rows, strict=True) for stamps, rows in pages)
        coverage = project_minutes(observations, start, end, include_liquidity=include_liquidity)
    return {
        **proof,
        "status": "verified" if coverage["active_records"] else "empty",
        "tape_sha256": checksum,
        "page_count": count,
        **coverage,
    }


def audit(root, repo, through, now, *, include_liquidity=False):
    binding = verify_bindings(repo, REGISTRATION)
    binding_path = checked(repo / "research/registrations" / REGISTRATION / "bindings.json")
    binding_raw = binding_path.read_bytes()
    if json.loads(binding_raw) != binding:
        raise ValueError("Registration bindings changed during the audit")
    due = due_sessions(now).iloc[1:]
    due = due[due.close - due.open == timedelta(minutes=390)]
    if due.empty or through > due.index[-1].date():
        raise ValueError("Quote diagnostics require completed, due exchange sessions")
    sessions = {}
    for stamp, timing in due.iterrows():
        day = stamp.date()
        if day > through:
            break
        try:
            result = audit_session(
                checked(root / active.ARCHIVE / day.isoformat()),
                timing,
                include_liquidity=include_liquidity,
            )
        except (OSError, EOFError, ValueError, TypeError, KeyError, zlib.error) as error:
            result = {"status": "invalid", "reason": str(error)}
        sessions[day.isoformat()] = result
    if not sessions:
        raise ValueError("No registered active-interval sessions are due through that date")
    return {
        "scope": "registered_active_quote_displayed_liquidity"
        if include_liquidity
        else "registered_active_quote_event_clock_coverage_only",
        "registration": REGISTRATION,
        "registration_bindings_sha256": sha256(binding_raw).hexdigest(),
        "through_session_et": through.isoformat(),
        "original_quote_receipts": "unobserved",
        "sessions": sessions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--through", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--displayed-liquidity", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive root")
        repo = Path(__file__).resolve().parents[1]
        report = audit(
            root, repo, args.through, datetime.now(UTC), include_liquidity=args.displayed_liquidity
        )
        incomplete = any(
            day["status"] in {"missing_manifest", "invalid"} for day in report["sessions"].values()
        )
        if not incomplete:
            name = "displayed-liquidity.json" if args.displayed_liquidity else "coverage.json"
            publish(checked(root / ARCHIVE / args.through.isoformat() / name), report)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return int(incomplete)


if __name__ == "__main__":
    raise SystemExit(main())
