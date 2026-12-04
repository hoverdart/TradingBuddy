"""Archive public Nasdaq halt notices with local receipt times."""

import argparse
import base64
import fcntl
import json
import re
from collections import Counter
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree
from zoneinfo import ZoneInfo

import requests
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT
from nasdaq_halt_notices import ENDPOINT, notices

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/nasdaq-current-halt-notices-v1")
SYMBOLS = ("SPY", "XLF")
PARAMETERS = {"feed": "tradehalts"}
EASTERN = ZoneInfo("America/New_York")
ATTEMPT = re.compile(r"[0-9]{8}T[0-9]{12}Z\.json")
MINIMUM_INTERVAL = timedelta(minutes=1)
UNREADABLE = (OSError, ValueError, TypeError, KeyError, OverflowError, ElementTree.ParseError)


def stamp(value):
    return utc(datetime.fromisoformat(value))


def attempt_time(path):
    return datetime.strptime(path.stem, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=UTC)


def capture(directory):
    directory = safe_path(directory)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with safe_path(directory / "request.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        last = max(
            (
                attempt_time(path)
                for path in directory.glob("*.json")
                if ATTEMPT.fullmatch(path.name)
            ),
            default=None,
        )
        requested = datetime.now(UTC)
        if last is not None and requested - last < MINIMUM_INTERVAL:
            raise ValueError("Nasdaq requests must be at least one minute apart")
        status, body, error = None, b"", None
        try:
            response = requests.get(
                ENDPOINT, params=PARAMETERS, timeout=(4, 8), allow_redirects=False
            )
            received = datetime.now(UTC)
            status, body = response.status_code, response.content
        except requests.RequestException as failure:
            received = datetime.now(UTC)
            error = type(failure).__name__
        path = safe_path(directory / f"{requested:%Y%m%dT%H%M%S%fZ}.json")
        publish(
            path,
            {
                "endpoint": ENDPOINT,
                "request": PARAMETERS,
                "requested_at_utc": requested.isoformat(),
                "received_at_utc": received.isoformat(),
                "http_status": status,
                "transport_error": error,
                "body_sha256": sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode("ascii"),
            },
        )
    return path


def replay(path, cutoff):
    raw = safe_path(path).read_bytes()
    record = json.loads(raw)
    received = stamp(record["received_at_utc"])
    if received > cutoff:
        return None
    requested = attempt_time(path)
    body = base64.b64decode(record["body"], validate=True)
    if (
        record["endpoint"] != ENDPOINT
        or record["request"] != PARAMETERS
        or stamp(record["requested_at_utc"]) != requested
        or requested > received
        or record["body_sha256"] != sha256(body).hexdigest()
    ):
        raise ValueError("Nasdaq halt board receipt provenance disagrees")
    summary = {
        "received_at_utc": received.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "body_sha256": record["body_sha256"],
    }
    if record["http_status"] != 200 or record["transport_error"] is not None:
        return {**summary, "status": "request_failed", "http_status": record["http_status"]}, []
    rows = notices(body)
    published = ElementTree.fromstring(body).findtext("channel/pubDate")
    publisher_stamp = utc(parsedate_to_datetime(published)) if published else None
    return (
        {
            **summary,
            "status": "observed",
            "reported_at_utc": publisher_stamp.isoformat() if publisher_stamp else None,
            "notice_count": len(rows),
            "halts_by_event_date_et": dict(
                Counter(row.halt_at.tz_convert(EASTERN).date().isoformat() for row in rows)
            ),
            "notices_with_future_halt_time": sum(row.halt_at > received for row in rows),
        },
        [row for row in rows if row.symbol.strip() in SYMBOLS and row.halt_at <= received],
    )


def audit(directory, cutoff):
    cutoff = utc(cutoff)
    observations, evidence, errors = [], [], []
    for path in sorted(safe_path(directory).glob("*.json")):
        if not ATTEMPT.fullmatch(path.name) or attempt_time(path) > cutoff:
            continue
        try:
            visible = replay(path, cutoff)
        except UNREADABLE as error:
            errors.append({"attempt": path.stem, "reason": str(error)})
            continue
        if visible is None:
            continue
        summary, rows = visible
        observations.append(summary)
        evidence.extend(
            {
                "symbol": row.symbol.strip(),
                "market": row.market,
                "reason_code": row.reason,
                "halt_event_at_utc": row.halt_at.isoformat(),
                "scheduled_quotation_at_utc": row.quote_at.isoformat() if row.quote_at else None,
                "scheduled_trading_at_utc": row.trade_at.isoformat() if row.trade_at else None,
                "notice_received_at_utc": summary["received_at_utc"],
                "receipt_sha256": summary["receipt_sha256"],
            }
            for row in rows
        )
    return {
        "scope": "public_halt_and_resumption_schedule_notices",
        "as_of_utc": cutoff.isoformat(),
        "symbols": SYMBOLS,
        "snapshots": observations,
        "matching_notices": evidence,
        "exchange_status_receipt": "unverified",
        "invalid_attempts": errors,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = datetime.now(UTC)
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir() or (args.as_of and (args.mode == "capture" or args.as_of > now)):
            raise ValueError("Expected an archive root and an optional past cutoff for audit only")
        directory = safe_path(root / ARCHIVE)
        if args.mode == "capture":
            capture(directory)
        report = audit(directory, args.as_of or datetime.now(UTC))
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
