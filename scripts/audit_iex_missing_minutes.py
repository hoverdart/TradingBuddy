"""Check IEX trade history for the first missing XLF minute per validation date."""

import argparse
import json
import time
from datetime import UTC, datetime
from importlib.metadata import version
from uuid import uuid4

import pandas as pd
import requests
from evaluate_iex_huber_quote import ARCHIVE as VALIDATION_ARCHIVE
from evaluate_iex_huber_quote import FIRST, LAST
from fit_iex_huber_quote import registered_frame
from rebuild_huber_fit import REPO, bound_json, training_path

from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256, write_json
from tradingbuddy.research.registration import publish

ARCHIVE = VALIDATION_ARCHIVE / "missing-minute-trades"
PERIOD_SHA256 = "69d0fa69888fb3ad38da2dd51fa28600b54b7d1d262f4d6b96ae95363aad97ad"
URL = "https://data.alpaca.markets/v2/stocks/trades"
MINUTE = pd.Timedelta(minutes=1)


def gaps(frame, calendar):
    observed = set(frame.loc[frame.regular_session, "event_time"])
    windows = []
    missing_total = 0
    for day, timing in calendar.iterrows():
        expected = pd.date_range(timing.open, timing.close, freq="min", inclusive="left")
        missing = expected.difference(observed)
        missing_total += len(missing)
        if len(missing):
            windows.append((day.date().isoformat(), missing[0]))
    return windows, missing_total


def records(raw: bytes, request):
    response = json.loads(raw)
    trades = response["trades"]
    if trades is None:
        trades = {}
    if not isinstance(trades, dict) or set(trades) - {"XLF"}:
        raise ValueError("Unexpected symbol in IEX trade response")
    rows = trades.get("XLF", [])
    start, end = (pd.Timestamp(request[key]) for key in ("start", "end"))
    if not isinstance(rows, list) or any(
        row["x"] != "V" or not start <= pd.Timestamp(row["t"]) <= end for row in rows
    ):
        raise ValueError("Trade response contained an unexpected venue or timestamp")
    token = response["next_page_token"]
    if token is not None and (not isinstance(token, str) or not token):
        raise ValueError("Invalid Alpaca trade pagination token")
    return len(rows), token


def fetch_attempt(folder, request, credentials, client):
    attempt = folder / f"iex-{uuid4().hex}"
    attempt.mkdir(mode=0o700, parents=True)
    manifest = {
        "status": "incomplete",
        "endpoint": URL,
        "request": request,
        "retrieved_at_utc": datetime.now(UTC).isoformat(),
        "transport_version": version("requests"),
        "pages": [],
    }
    params = request.copy()
    seen = set()
    try:
        while True:
            time.sleep(0.35)
            response = client.get(
                URL,
                params=params,
                headers={
                    "APCA-API-KEY-ID": credentials.key,
                    "APCA-API-SECRET-KEY": credentials.secret,
                },
                allow_redirects=False,
                timeout=(5, 10),
            )
            if response.status_code != 200:
                raise ValueError(f"Alpaca IEX trades returned HTTP {response.status_code}")
            name = f"{len(manifest['pages']):04}.json"
            path = attempt / name
            path.write_bytes(response.content)
            manifest["pages"].append({"file": name, "sha256": sha256(path)})
            _, token = records(response.content, request)
            if token is None:
                break
            if token in seen:
                raise ValueError("Repeated Alpaca trade pagination token")
            seen.add(token)
            params["page_token"] = token
        manifest["status"] = "complete"
    finally:
        write_json(attempt / "manifest.json", manifest)
    return attempt


def verify_attempt(path, request):
    manifest = json.loads(training_path(path / "manifest.json").read_bytes())
    if (
        manifest["status"] != "complete"
        or manifest["request"] != request
        or manifest["endpoint"] != URL
    ):
        raise ValueError("Trade request provenance mismatch")
    pages = manifest["pages"]
    count = 0
    seen = set()
    for i, page in enumerate(pages):
        if page["file"] != f"{i:04}.json":
            raise ValueError("Unexpected archived trade page")
        raw_path = training_path(path / page["file"])
        if sha256(raw_path) != page["sha256"]:
            raise ValueError("Trade page checksum mismatch")
        subtotal, token = records(raw_path.read_bytes(), request)
        if (token is None) != (i == len(pages) - 1) or token in seen:
            raise ValueError("Incomplete trade pagination archive")
        seen.add(token)
        count += subtotal
    if not pages:
        raise ValueError("Trade archive has no verified response")
    return count


def audit(fetch):
    source = bound_json(REPO / VALIDATION_ARCHIVE / "coverage.json", PERIOD_SHA256)
    frame = registered_frame(
        REPO / VALIDATION_ARCHIVE, source["bars"]["XLF"], symbol="XLF", kind="bars"
    )
    windows, missing = gaps(frame, schedule(FIRST, LAST))
    root = training_path(REPO / ARCHIVE)
    rows = []
    credentials = Credentials.from_environment() if fetch else None
    with requests.Session() as client:
        for day, start in windows:
            folder = training_path(root / day)
            request = {
                "symbols": "XLF",
                "feed": "iex",
                "start": start.isoformat(),
                "end": (start + MINUTE - pd.Timedelta(nanoseconds=1)).isoformat(),
                "sort": "asc",
                "limit": 10000,
            }
            completed = [
                path.parent
                for path in folder.glob("iex-*/manifest.json")
                if json.loads(training_path(path).read_bytes())["status"] == "complete"
            ]
            if not completed:
                if credentials is None:
                    raise ValueError(f"{day} missing trade archive. Use --fetch")
                completed = [fetch_attempt(folder, request, credentials, client)]
            (attempt,) = completed
            count = verify_attempt(attempt, request)
            rows.append(
                {
                    "date_et": day,
                    "minute_utc": start.isoformat(),
                    "trade_records": count,
                    "manifest": str((attempt / "manifest.json").relative_to(REPO)),
                    "manifest_sha256": sha256(attempt / "manifest.json"),
                }
            )
    summary = {
        "feed": "iex",
        "symbol": "XLF",
        "validation_coverage_sha256": PERIOD_SHA256,
        "sample_rule": "first missing regular minute from each incomplete date",
        "total_missing_minutes": missing,
        "windows_without_trades": sum(row["trade_records"] == 0 for row in rows),
        "sample": rows,
    }
    publish(root / "audit.json", summary)
    return summary


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect missing trade windows")
    args = parser.parse_args()
    try:
        report = audit(args.fetch)
    except requests.RequestException as error:
        parser.error(f"Alpaca IEX trade request failed: {type(error).__name__}")
    except (MissingCredentials, OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(
        f"{report['windows_without_trades']}/{len(report['sample'])} sampled missing minutes "
        "had no reported IEX trades."
    )
    print(f"Coverage audit: {ARCHIVE / 'audit.json'}")


if __name__ == "__main__":
    main()
