"""Audit OCC series inventory available before the expiration quote study."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path
from urllib.parse import urlencode

from audit_expiration_close_quotes import SYMBOLS, checked, session_windows
from check_forward_coverage import DEFAULT_ROOT
from observe_expiration_close_quotes import DEFAULT_PAIR, PAIRS, SESSIONS
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

URL = "https://marketdata.theocc.com/series-search"
ARCHIVE = Path("data/quarantine/expiration-option-series-v1")
PREFLIGHT = date(2026, 12, 4)
OBSERVATIONS = (PREFLIGHT, *SESSIONS)
HEADER = "ProductSymbol\tyear\tMonth\tDay\tInteger\tDec\tC/P\tCall\tPut\tPosition Limit"
SIDES = {("C",), ("P",), ("C", "P")}


def request_url(symbol):
    return f"{URL}?{urlencode({'symbolType': 'U', 'symbol': symbol})}"


def study_bounds(observation):
    windows = session_windows(observation)
    reference, _ = windows["preceding_reference"]
    _, close = windows["final_regular_minute"]
    earliest = (
        close - timedelta(hours=6, minutes=30)
        if observation == PREFLIGHT
        else reference - timedelta(minutes=9)
    )
    return earliest.to_pydatetime(), reference.to_pydatetime()


def study_expiries(observation):
    if observation == PREFLIGHT:
        return tuple(PAIRS[DEFAULT_PAIR])
    (sessions,) = (pair for pair in PAIRS.values() if observation in pair)
    return tuple(day for day in sessions if day >= observation)


def series_counts(body, symbol, expirations):
    lines = body.decode("ascii").splitlines()
    if not lines or lines[0] != f"Series Search Results for {symbol}":
        raise ValueError("OCC series report underlying disagrees")
    header = next((index for index, line in enumerate(lines) if line.rstrip("\t") == HEADER), None)
    if header is None:
        raise ValueError("Unrecognized OCC series report header")
    summary = {
        str(expiry): {"root_rows": 0, "calls": 0, "puts": 0, "other_root_rows": 0}
        for expiry in expirations
    }
    identities = set()
    for line in lines[header + 1 :]:
        root, blank, year, month, day, whole, fraction, flags, calls, puts, _ = (
            field.strip() for field in line.split("\t")
        )
        expiry = str(date(int(year), int(month), int(day)))
        if expiry not in summary:
            continue
        sides = tuple(flags.split())
        if (
            not root
            or blank
            or not whole.isdecimal()
            or len(fraction) != 3
            or not fraction.isdecimal()
            or sides not in SIDES
            or not calls.isdecimal()
            or not puts.isdecimal()
            or ("C" not in sides and int(calls) != 0)
            or ("P" not in sides and int(puts) != 0)
        ):
            raise ValueError("Invalid OCC series row in an audited expiry")
        counts = summary[expiry]
        series = (root, expiry, 1000 * int(whole) + int(fraction))
        for side in sides:
            identity = (*series, side)
            if identity in identities:
                raise ValueError("Duplicate OCC option series")
            identities.add(identity)
        if root == symbol:
            counts["root_rows"] += 1
            counts["calls"] += "C" in sides
            counts["puts"] += "P" in sides
        else:
            counts["other_root_rows"] += 1
    return summary


def read_symbol(folder, symbol, observation, *, fetch):
    path = checked(folder / f"{symbol}.json")
    url = request_url(symbol)
    earliest, cutoff = study_bounds(observation)
    if fetch and not path.exists():
        if not earliest <= now_utc() < cutoff:
            raise ValueError("OCC collection is outside the scheduled observation window")
        record = request(url)
        if record["http_status"] == 200 and record["error"] is None:
            publish(path, record)
        else:
            return {"status": "request_failed", "http_status": record["http_status"]}
    if not path.exists():
        return {"status": "missing_receipt"}
    record = json.loads(path.read_bytes())
    if stamp(record["received_at_utc"]) >= cutoff:
        return {"status": "unavailable_at_cutoff"}
    body, received = verify_response(record, url, cutoff)
    if (
        stamp(record["requested_at_utc"]) < earliest
        or received > now_utc()
        or record["http_status"] != 200
        or record["error"] is not None
    ):
        raise ValueError("OCC receipt is outside the observation window or failed")
    return {
        "status": "observed",
        "available_at_utc": received.isoformat(),
        "body_sha256": record["body_sha256"],
        "expirations": series_counts(body, symbol, study_expiries(observation)),
        "open_interest_source_date": None,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--observation", type=date.fromisoformat, choices=OBSERVATIONS, default=PREFLIGHT
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        folder = checked(root / ARCHIVE / str(args.observation))
        _, cutoff = study_bounds(args.observation)
        results = {
            symbol: read_symbol(folder, symbol, args.observation, fetch=args.fetch)
            for symbol in SYMBOLS
        }
        report = {
            "scope": "occ_expiration_series_inventory",
            "observation_session_et": str(args.observation),
            "reference_window_start_utc": cutoff.isoformat(),
            "symbols": results,
        }
        complete = all(result["status"] == "observed" for result in results.values())
        if args.retain and complete:
            publish(checked(folder / "report.json"), report)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    if args.fetch and not complete:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
