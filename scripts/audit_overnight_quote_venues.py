"""Attribute overnight rollout quote sides to the exchange codes in their source."""

import argparse
import json
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import audit_overnight_quote_rollout as rollout
import observe_overnight_delayed_quotes as delayed
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import decode_archived_pages, market_rows, usable_quote
from public_http_receipt import request, stamp, verify_response

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.research.registration import publish

CODES_URL = "https://data.alpaca.markets/v2/stocks/meta/exchanges"
ARCHIVE = Path("data/quarantine/overnight-quote-venues-v1")


def capture_codes(path):
    if path.exists():
        return
    credentials = Credentials.from_environment()
    response = request(
        CODES_URL,
        headers={"APCA-API-KEY-ID": credentials.key, "APCA-API-SECRET-KEY": credentials.secret},
    )
    if response["http_status"] != 200 or response["error"] is not None:
        raise ValueError(f"Exchange code metadata returned HTTP {response['http_status']}")
    publish(path, response)


def exchange_codes(path, at):
    if not path.is_file():
        return {"status": "not_observed"}
    raw = path.read_bytes()
    record = json.loads(raw)
    body, received = verify_response(record, CODES_URL, at)
    if body is None:
        return {"status": "not_observed"}
    labels = json.loads(body)
    if (
        record["http_status"] != 200
        or record["error"] is not None
        or not isinstance(labels, dict)
        or not labels
        or any(
            not code.strip() or not isinstance(label, str) or not label.strip()
            for code, label in labels.items()
        )
    ):
        raise ValueError("Archived exchange code metadata is unusable")
    return {
        "status": "observed",
        "label_scope": "sip_stock_exchange_codes",
        "received_at_utc": received.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "labels": labels,
    }


def summarize_venues(rows, start, mark, end):
    buckets = {"before": [], "after": []}
    for event, row in rows:
        if not start <= event <= end:
            raise ValueError("Venue quote event is outside the requested window")
        if event < end:
            buckets["before" if event < mark else "after"].append(row)
    result = {}
    for side, updates in buckets.items():
        two_sided = [row for row in updates if usable_quote(row)]
        summary = {"quote_updates": len(updates), "two_sided_updates": len(two_sided)}
        for name, field in (("bid", "bx"), ("ask", "ax")):
            counts = Counter(
                code
                for row in two_sided
                if isinstance(code := row.get(field), str) and code.strip()
            )
            summary[f"{name}_venue_codes"] = dict(counts)
            summary[f"{name}_missing_venue"] = len(two_sided) - counts.total()
        result[side] = summary
    return result


def historical_venues(root, phase, at):
    periods, opening, closing = rollout.windows(rollout.SESSIONS[phase])
    directory = safe_path(root / rollout.ARCHIVE / phase)
    result = {}
    for name, (mark, feeds) in periods.items():
        result[name] = {}
        for feed in feeds:
            proof = rollout.inspect_window(directory, name, feed, mark, opening, closing, at, None)
            if proof["status"] != "verified_archive":
                result[name][feed] = {
                    key: value for key, value in proof.items() if key != "symbols"
                }
                continue
            path = safe_path(directory / f"{name}-{feed}.json")
            raw = path.read_bytes()
            if sha256(raw).hexdigest() != proof["receipt_sha256"]:
                raise ValueError("Historical venue archive changed during verification")
            pages = decode_archived_pages(
                json.loads(raw),
                path.name,
                "quotes",
                rollout.quote_request(feed, mark),
                parse_float=Decimal,
            )
            rows = market_rows(pages, "quotes", symbols=rollout.SYMBOLS)
            counts = {
                symbol: summarize_venues(
                    rows[symbol], mark - rollout.WINDOW, mark, mark + rollout.WINDOW
                )
                for symbol in rollout.SYMBOLS
            }
            result[name][feed] = {
                **proof,
                "venue_label_scope": "sip_stock_exchange_codes"
                if feed == "sip"
                else "raw_feed_codes",
                "symbols": counts,
            }
    return result


def delayed_venues(root, at):
    start, mark, end = delayed.marks()
    delayed_end = end + delayed.DELAY
    deadline = delayed_end + delayed.CAPTURE_GRACE
    if at < deadline:
        return {"status": "pending"}
    attempt = safe_path(root / delayed.ARCHIVE / str(delayed.SESSION) / "capture")
    manifest = safe_path(attempt / "manifest.json")
    if not manifest.is_file():
        return {"status": "not_observed"}
    raw = manifest.read_bytes()
    if stamp(json.loads(raw)["finished_at_utc"]) > at:
        return {"status": "not_observed"}
    evidence, quotes = delayed.read_capture(attempt)
    if raw != manifest.read_bytes():
        raise ValueError("Delayed venue capture changed during verification")
    if evidence["status"] != "verified_capture":
        return {"status": "incomplete"}
    return {
        "status": "verified_capture",
        "feed": delayed.FEED,
        "venue_label_scope": "sip_stock_exchange_codes",
        "frames_sha256": evidence["frames_sha256"],
        "manifest_sha256": sha256(raw).hexdigest(),
        "checkpoints": {
            label: {
                "receipt_cutoff_utc": cutoff.isoformat(),
                "symbols": {
                    symbol: summarize_venues(
                        (
                            (event, row)
                            for received, event, row in quotes[symbol]
                            if received <= cutoff
                        ),
                        start,
                        mark,
                        end,
                    )
                    for symbol in delayed.SYMBOLS
                },
            }
            for label, cutoff in (
                ("delayed_window_end", delayed_end),
                ("capture_deadline", deadline),
            )
        },
    }


def audit(root, phase, at):
    report = {
        "scope": "overnight_quote_side_venue_codes",
        "regular_session_date_et": rollout.SESSIONS[phase].isoformat(),
        "evidence_as_of_utc": at.isoformat(),
        "exchange_code_metadata": exchange_codes(
            safe_path(root / ARCHIVE / "exchange-codes.json"), at
        ),
        "historical": historical_venues(root, phase, at),
    }
    if phase == "launch":
        report["original_stream"] = delayed_venues(root, at)
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=tuple(rollout.SESSIONS))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fetch-codes", action="store_true")
    mode.add_argument("--as-of", type=datetime.fromisoformat)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        if args.fetch_codes:
            capture_codes(safe_path(root / ARCHIVE / "exchange-codes.json"))
        now = datetime.now(UTC)
        at = utc(args.as_of) if args.as_of is not None else now
        if at > now:
            raise ValueError("The archive check requires a current or earlier clock")
        report = audit(root, args.phase, at)
        if args.retain:
            publish(safe_path(root / ARCHIVE / f"{args.phase}-{at:%Y%m%dT%H%M%S.%fZ}.json"), report)
    except (*rollout.UNREADABLE, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
