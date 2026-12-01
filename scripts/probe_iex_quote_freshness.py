"""Gather one authenticated IEX quote response for an offline freshness rehearsal."""

import argparse
import json
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256 as hash_bytes
from importlib.metadata import version
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import pandas as pd
import requests
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import Quote, utc
from buddycore.halt import HaltJournal, HealthSample, health_failures
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256, write_json

URL = "https://data.alpaca.markets/v2/stocks/quotes/latest"
SYMBOLS = ("XLF", "SPY")
PARAMS = {"symbols": ",".join(SYMBOLS), "feed": "iex"}
ARCHIVE = Path("data/quarantine/iex-quote-freshness")
EASTERN = ZoneInfo("America/New_York")
DRILL_DATA_AGE_MS = 2000
DRILL_HEARTBEAT_AGE_MS = 5000


def quote_times(raw: bytes) -> dict[str, datetime]:
    quotes = json.loads(raw)["quotes"]
    if set(quotes) != set(SYMBOLS):
        raise ValueError("Expected an IEX quote for both requested symbols")
    result = {}
    for symbol in SYMBOLS:
        row = quotes[symbol]
        stamp = pd.Timestamp(row["t"])
        if stamp.tzinfo is None or pd.isna(stamp):
            raise ValueError(f"Invalid exchange quote timestamp for {symbol}")
        quote = Quote(
            timestamp=stamp, bid=row["bp"], ask=row["ap"], bid_size=row["bs"], ask_size=row["as"]
        )
        if not quote.bid_size or not quote.ask_size:
            raise ValueError(f"Missing positive quote depth for {symbol}")
        result[symbol] = quote.timestamp
    return result


def quote_sample(stamps, received):
    future = [stamp for stamp in stamps.values() if stamp > received]
    event = max(future) if future else min(stamps.values())
    return HealthSample(received, True, event, received, received)


def regular_bounds(session):
    day = session.isoformat()
    calendar = schedule(day, day)
    if len(calendar) != 1:
        raise ValueError("Quote probe requires an exchange session")
    opening = calendar.open.iloc[0].to_pydatetime()
    return opening + timedelta(minutes=6), opening + timedelta(minutes=10)


def scoped_archive(root, session):
    return root / ARCHIVE / "regular-session" / session.isoformat()


def fetch(root: Path, max_data_age: timedelta, max_heartbeat_age: timedelta, *, session=None):
    start, end = regular_bounds(session) if session is not None else (None, None)
    if session is not None and not start <= datetime.now(UTC) < end:
        raise ValueError("The regular-session freshness probe is outside its opening window")
    credentials = Credentials.from_environment()
    response = requests.get(
        URL,
        params=PARAMS,
        headers={
            "APCA-API-KEY-ID": credentials.key,
            "APCA-API-SECRET-KEY": credentials.secret,
            "Accept-Encoding": "identity",
        },
        allow_redirects=False,
        timeout=(5, 10),
    )
    received = datetime.now(UTC)
    if response.status_code != 200:
        raise ValueError(f"Alpaca latest IEX quote request returned HTTP {response.status_code}")
    if session is not None and not start <= received < end:
        raise ValueError("The quote response arrived outside the regular-session opening window")
    parent = scoped_archive(root, session) if session is not None else root / ARCHIVE
    if _check(parent, collection=True) != parent:
        raise ValueError("The freshness archive path contains a symlink")
    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = parent / f"iex-{uuid4().hex}"
    folder.mkdir(mode=0o700)
    original = folder / "quotes.json"
    original.write_bytes(response.content)
    raw_digest = sha256(original)
    write_json(
        folder / "manifest.json",
        {
            "provider": "alpaca",
            "endpoint": URL,
            "request_parameters": PARAMS,
            "retrieved_at_utc": received.isoformat(),
            "retrieval_date_et": received.astimezone(EASTERN).date().isoformat(),
            "transport": "requests_original_response_bytes",
            "transport_version": version("requests"),
            "checksum": raw_digest,
        },
    )
    stamps = quote_times(response.content)
    limits = {"max_data_age": max_data_age, "max_heartbeat_age": max_heartbeat_age}
    journal_path = folder / "halt.sqlite"
    journal = HaltJournal.initialize(journal_path, folder.name)
    result = journal.check("iex-quote-response", quote_sample(stamps, received), **limits)
    if result.reasons == ("journal_unavailable",):
        raise ValueError("Could not persist the first freshness check")
    recovery = None
    if not result.allowed:
        later = received + timedelta(microseconds=1)
        synthetic = HealthSample(later, True, later, later, later)
        reopened = HaltJournal(journal_path, folder.name)
        recovery = reopened.check("synthetic-fresh-quote", synthetic, **limits)
        if recovery.allowed or recovery.reasons != ("halt_latched",):
            raise ValueError("The recovered journal did not retain the halt")
    report = {
        "feed": "iex",
        "quotes_sha256": raw_digest,
        "request_received_at_utc": received.isoformat(),
        "synthetic_heartbeat_at_utc": received.isoformat(),
        "quotes": {
            symbol: {
                "event_at_utc": stamp.isoformat(),
                "event_date_et": stamp.astimezone(EASTERN).date().isoformat(),
                "age_ms_at_receipt": round((received - stamp).total_seconds() * 1000, 3),
            }
            for symbol, stamp in stamps.items()
        },
        "fixture_max_data_age_ms": max_data_age // timedelta(milliseconds=1),
        "fixture_max_heartbeat_age_ms": max_heartbeat_age // timedelta(milliseconds=1),
        "first_check": asdict(result),
        "synthetic_follow_up": asdict(recovery) if recovery is not None else None,
    }
    destination = folder / "freshness.json"
    write_json(destination, report)
    print(json.dumps(report, sort_keys=True))
    print(f"Freshness rehearsal receipt: {destination}")


def regular_status(root, session, now):
    start, end = regular_bounds(session)
    if now < end:
        return {"status": "pending", "due_at_utc": end.isoformat()}
    parent = scoped_archive(root, session)
    try:
        if _check(parent, collection=True) != parent:
            raise ValueError("Quote rehearsal archive contains a symlink")
        attempts = sorted(parent.glob("iex-*"))
        if len(attempts) != 1:
            raise ValueError(f"Expected one regular-session quote attempt, found {len(attempts)}")
        (folder,) = attempts
        originals = [folder / name for name in ("manifest.json", "quotes.json", "freshness.json")]
        if any(_check(path, collection=True) != path for path in originals):
            raise ValueError("Quote rehearsal evidence contains a symlink")
        manifest, raw, saved = (path.read_bytes() for path in originals)
        metadata, receipt = json.loads(manifest), json.loads(saved)
        received = utc(datetime.fromisoformat(metadata["retrieved_at_utc"]))
        checksum = hash_bytes(raw).hexdigest()
        if (
            metadata["provider"] != "alpaca"
            or metadata["endpoint"] != URL
            or metadata["request_parameters"] != PARAMS
            or not start <= received < end
            or metadata["checksum"] != checksum
            or receipt["feed"] != "iex"
            or receipt["quotes_sha256"] != checksum
            or receipt["request_received_at_utc"] != received.isoformat()
            or receipt["synthetic_heartbeat_at_utc"] != received.isoformat()
            or receipt["fixture_max_data_age_ms"] != DRILL_DATA_AGE_MS
            or receipt["fixture_max_heartbeat_age_ms"] != DRILL_HEARTBEAT_AGE_MS
        ):
            raise ValueError("Regular-session quote receipt provenance mismatch")
        stamps = quote_times(raw)
        failures = health_failures(
            quote_sample(stamps, received),
            max_data_age=timedelta(milliseconds=DRILL_DATA_AGE_MS),
            max_heartbeat_age=timedelta(milliseconds=DRILL_HEARTBEAT_AGE_MS),
        )
        if receipt["first_check"] != {"allowed": not failures, "reasons": list(failures)}:
            raise ValueError("Recorded quote gate disagrees with the raw response")
        return {
            "status": "verified",
            "result": "blocked" if failures else "fresh_under_drill_limit",
            "reasons": list(failures),
            "received_at_utc": received.isoformat(),
            "quote_event_times_utc": {
                symbol: stamp.isoformat() for symbol, stamp in stamps.items()
            },
            "receipt": str(originals[2].relative_to(root)),
        }
    except (OSError, ValueError, KeyError, TypeError) as error:
        return {"status": "unverified", "reason": str(error)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--max-data-age-ms", type=int, required=True)
    parser.add_argument("--max-heartbeat-age-ms", type=int, required=True)
    parser.add_argument(
        "--session", type=date.fromisoformat, help="Scope to the regular opening drill"
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    if min(args.max_data_age_ms, args.max_heartbeat_age_ms) <= 0:
        parser.error("Age limits must be positive")
    if args.session is not None and (args.max_data_age_ms, args.max_heartbeat_age_ms) != (
        DRILL_DATA_AGE_MS,
        DRILL_HEARTBEAT_AGE_MS,
    ):
        parser.error("The regular-session rehearsal uses the previously declared drill limits")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        fetch(
            root,
            timedelta(milliseconds=args.max_data_age_ms),
            timedelta(milliseconds=args.max_heartbeat_age_ms),
            session=args.session,
        )
    except requests.RequestException as error:
        parser.error(f"Alpaca data request failed: {type(error).__name__}")
    except (OSError, ValueError, MissingCredentials, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
