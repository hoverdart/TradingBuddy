"""Compare delayed SIP minute receipts with later historical SIP minute bars."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import probe_delayed_sip_trades as probe
from audit_expiration_close_auctions import read_pages
from audit_iex_opening_bar_versions import bar_fields, historical_rows, version_differences
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import timestamp
from opening_receipt_publication import publish_timed_report
from replay_delayed_sip_candles import checked, replay_attempt

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient
from tradingbuddy.features import FIVE_MINUTES

SESSION = date(2026, 12, 11)


def historical_request(start, last):
    return {
        "symbols": ",".join(probe.SYMBOLS),
        "feed": "sip",
        "adjustment": "raw",
        "asof": "-",
        "timeframe": "1Min",
        "start": start.isoformat(),
        "end": last.isoformat(),
        "sort": "asc",
        "limit": 10000,
    }


def captured_bars(frames, expected):
    observed = defaultdict(list)
    for line in frames.splitlines():
        envelope = json.loads(line)
        received = probe.parse_utc(envelope["received_at"])
        for row in json.loads(envelope["raw"], parse_float=Decimal):
            if row["T"] != "b":
                continue
            key = (row["S"], timestamp(row))
            if key in expected:
                observed[key].append((received, bar_fields(key[1], row)))
    return observed


def compare(expected, stream, historical):
    reports = {}
    for symbol in probe.SYMBOLS:
        minute_rows = []
        coverage = Counter()
        for key in sorted(key for key in expected if key[0] == symbol):
            start = key[1]
            cutoff = start + probe.MINUTE + probe.DELAY
            receipts = stream.get(key, [])
            visible = sum(received <= cutoff for received, _ in receipts)
            row = {
                "bar_start_utc": start.isoformat(),
                "nominal_delayed_cutoff_utc": cutoff.isoformat(),
                "stream_receipts": len(receipts),
                "stream_receipts_at_cutoff": visible,
                "historical_present": key in historical,
            }
            if len(receipts) == 1:
                ((received, fields),) = receipts
                row["stream_available_at_utc"] = received.isoformat()
                row["stream_delay_after_nominal_ms"] = round(
                    (received - cutoff).total_seconds() * 1000, 3
                )
                coverage[
                    "unique_stream_at_cutoff" if visible else "unique_stream_after_cutoff"
                ] += 1
                if key in historical:
                    differences = version_differences(fields, historical[key])
                    row.update(differences)
                    if differences["unavailable_fields"]:
                        coverage["pairs_with_missing_fields"] += 1
                    if differences["different_fields"]:
                        coverage["pairs_with_changed_fields"] += 1
                    if not any(differences.values()):
                        coverage["exact_pairs"] += 1
            else:
                coverage["duplicate_stream_minutes" if receipts else "missing_stream_minutes"] += 1
            if key not in historical:
                coverage["missing_historical_minutes"] += 1
            minute_rows.append(row)
        reports[symbol] = {
            "expected_minutes": len(minute_rows),
            "coverage": dict(coverage),
            "minutes": minute_rows,
        }
    return reports


def audit(attempt, client, *, preflight, session=None):
    capture = replay_attempt(attempt, preflight=preflight)
    if session is not None and capture["session_date_et"] != str(session):
        raise ValueError("Delayed SIP capture disagrees with the requested session")
    frames_name = "bar-frames.jsonl" if preflight else "frames.jsonl"
    frames = probe.safe_read(attempt / frames_name)
    if sha256(frames).hexdigest() != capture["frames_sha256"]:
        raise ValueError("Delayed SIP frames changed after capture verification")
    candles = [probe.parse_utc(window["candle_start_utc"]) for window in capture["windows"]]
    starts = {
        candle + offset * probe.MINUTE
        for candle in candles
        for offset in range(FIVE_MINUTES // probe.MINUTE)
    }
    expected = {(symbol, stamp) for symbol in probe.SYMBOLS for stamp in starts}
    request = historical_request(min(starts), max(starts))
    finished = probe.parse_utc(capture["capture_finished_at_utc"])
    pages, archive = read_pages(
        checked(attempt / "historical-sip-bars.json"), "bars", request, finished, client
    )
    return {
        "scope": "delayed_sip_stream_and_historical_sip_bar_agreement",
        "session_date_et": capture["session_date_et"],
        "manifest_sha256": capture["manifest_sha256"],
        "frames_sha256": capture["frames_sha256"],
        "capture_finished_at_utc": capture["capture_finished_at_utc"],
        "archive": archive,
        "symbols": compare(
            expected,
            captured_bars(frames, expected),
            historical_rows(pages, expected, source="historical SIP minute bar"),
        ),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--session", type=date.fromisoformat, choices=(SESSION,))
    mode.add_argument("--preflight", type=Path)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        if args.preflight is not None:
            attempt = checked(args.preflight.absolute())
        else:
            root = _check(args.root, collection=True)
            base = checked(
                probe.opening_archive_parent(root, args.session, probe.COMPARISON_MINUTES)
            )
            attempts = sorted(base.glob("attempt-*"))
            if len(attempts) != 1:
                raise ValueError("Expected one retained delayed SIP comparison capture")
            (attempt,) = attempts
        client = HistoricalReceiptClient(Credentials.from_environment()) if args.fetch else None
        report = audit(
            checked(attempt), client, preflight=args.preflight is not None, session=args.session
        )
        if args.retain:
            publish_timed_report(attempt / "sip-bar-comparison.json", report)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
