"""Compare delayed SIP trade receipts with a later historical SIP response."""

import argparse
import json
import time
from collections import Counter
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256 as hash_bytes
from pathlib import Path

import pandas as pd
import requests
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import archived_pages, market_rows
from probe_delayed_sip_trades import ARCHIVE, FEED, SYMBOLS, safe_read, verify
from requests.adapters import HTTPAdapter
from urllib3.util import Retry

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, Page
from tradingbuddy.research.alpaca_trade_window import (
    TradeReceipt,
    project_trade_window,
    trade_id,
    trade_terms,
    utc_timestamp,
)
from tradingbuddy.research.registration import publish

HISTORY_URL = "https://data.alpaca.markets/v2/stocks/trades"


class StockTradeHistory:
    feed: str

    def __init__(self, credentials: Credentials):
        self.headers = {
            "APCA-API-KEY-ID": credentials.key,
            "APCA-API-SECRET-KEY": credentials.secret,
            "Accept-Encoding": "identity",
        }

    def pages(self, kind, parameters):
        if kind != "trades" or parameters.get("feed") != self.feed:
            raise ValueError(f"Expected a historical {self.feed.upper()} trades request")
        request, seen = dict(parameters), set()
        with requests.Session() as session:
            retries = Retry(total=3, status_forcelist=(429, 500, 502, 503, 504), backoff_factor=0.5)
            session.mount("https://data.alpaca.markets/", HTTPAdapter(max_retries=retries))
            while True:
                time.sleep(0.35)
                response = session.get(
                    HISTORY_URL,
                    params=request,
                    headers=self.headers,
                    allow_redirects=False,
                    timeout=(5, 30),
                )
                received = datetime.now(UTC).isoformat()
                if response.status_code != 200:
                    raise ValueError(
                        f"{self.feed.upper()} trade history returned HTTP {response.status_code}"
                    )
                payload = response.json()
                if not isinstance(payload, dict) or "trades" not in payload:
                    raise ValueError(f"Unexpected historical {self.feed.upper()} trades response")
                yield Page(response.content, payload, request, received)
                token = payload["next_page_token"]
                if token is None or token == "":
                    break
                if not isinstance(token, str) or token in seen:
                    raise ValueError(f"Invalid historical {self.feed.upper()} pagination token")
                seen.add(token)
                request = {**parameters, "page_token": token}


class SipTradeHistory(StockTradeHistory):
    feed = "sip"


def history_request(start, end):
    return {
        "symbols": ",".join(SYMBOLS),
        "feed": "sip",
        "sort": "asc",
        "asof": "-",
        "limit": 10000,
        "start": start.isoformat(),
        "end": (end - pd.Timedelta(nanoseconds=1)).isoformat(),
    }


def history_index(rows, start, end):
    indexed = {}
    for stamp, row in rows:
        key = (row["x"], trade_id(row, "i"))
        if key in indexed or not start <= stamp < end:
            raise ValueError("Duplicate trade identity or off-window historical SIP record")
        indexed[key] = (stamp, trade_terms(row))
    return indexed


def compare_window(receipts, history, symbol, start, end, cutoff):
    if not history:
        return {"status": "historical_window_empty"}
    try:
        stream = project_trade_window(
            receipts, feed=FEED, symbol=symbol, start=start, end=end, as_of=cutoff
        )
    except (KeyError, TypeError, ValueError) as error:
        return {"status": "stream_projection_unresolved", "reason": str(error)}
    observed = {(item.venue, item.trade_id): (item.event_at, item.terms) for item in stream.trades}
    common = observed.keys() & history.keys()
    changed = Counter()
    exact = 0
    for key in common:
        stream_at, stream_terms = observed[key]
        history_at, history_terms = history[key]
        fields = {
            "event_time": (stream_at, history_at),
            "price": (stream_terms.price, history_terms.price),
            "size": (stream_terms.shares, history_terms.shares),
            "conditions": (stream_terms.conditions, history_terms.conditions),
        }
        differences = [field for field, (first, second) in fields.items() if first != second]
        changed.update(differences)
        exact += not differences
    return {
        "status": "compared",
        "stream_records": len(observed),
        "historical_records": len(history),
        "exact_matches": exact,
        "stream_only": len(observed.keys() - history.keys()),
        "historical_only": len(history.keys() - observed.keys()),
        "shared_id_with_changed_fields": len(common) - exact,
        "differences_by_field": dict(sorted(changed.items())),
    }


def verified_trade_receipts(attempt, capture):
    if capture["status"] != "verified_capture":
        raise ValueError("The delayed SIP capture is incomplete")
    frames = safe_read(attempt / "frames.jsonl")
    if hash_bytes(frames).hexdigest() != capture["frames_sha256"]:
        raise ValueError("Delayed SIP frames changed between verification and comparison")
    receipts = {symbol: [] for symbol in SYMBOLS}
    for line in frames.splitlines():
        frame = json.loads(line)
        received = utc_timestamp(frame["received_at"])
        for message in json.loads(frame["raw"], parse_float=Decimal):
            if message["T"] != "b":
                receipts[message["S"]].append(TradeReceipt(FEED, received, message))
    return receipts


def compare(attempt, client=None):
    capture = verify(attempt)
    receipts = verified_trade_receipts(attempt, capture)

    opened, ended, cutoff, deadline = (
        utc_timestamp(capture[name])
        for name in (
            "exchange_open_at",
            "event_window_end",
            "delayed_receipt_cutoff_at",
            "capture_deadline_at",
        )
    )
    path = attempt / "historical-sip.json"
    if _check(path, collection=True) != path:
        raise ValueError("Symlink in historical SIP archive path")
    pages = list(
        archived_pages(path, "trades", history_request(opened, ended), client, parse_float=Decimal)
    )
    archive = safe_read(path)
    retrieved = [utc_timestamp(page["retrieved_at_utc"]) for page in json.loads(archive)["pages"]]
    if retrieved != sorted(retrieved) or any(stamp <= deadline for stamp in retrieved):
        raise ValueError("Historical page receipts must be ordered and follow the capture deadline")
    history = market_rows(pages, "trades", symbols=SYMBOLS)
    historical = {symbol: history_index(history[symbol], opened, ended) for symbol in SYMBOLS}
    return {
        "session_date_et": capture["session_date_et"],
        "stream_feed": FEED,
        "historical_feed": "sip",
        "historical_endpoint": HISTORY_URL,
        "captured_message_counts": capture["captured_message_counts"],
        "history_archive_sha256": hash_bytes(archive).hexdigest(),
        "historical_page_receipts_utc": [stamp.isoformat() for stamp in retrieved],
        "stream_manifest_sha256": capture["manifest_sha256"],
        "stream_frames_sha256": capture["frames_sha256"],
        "checkpoints": {
            name: {
                "available_at_cutoff": mark.isoformat(),
                "symbols": {
                    symbol: compare_window(
                        receipts[symbol], historical[symbol], symbol, opened, ended, mark
                    )
                    for symbol in SYMBOLS
                },
            }
            for name, mark in (("delayed_cutoff", cutoff), ("capture_deadline", deadline))
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--session", type=date.fromisoformat)
    source.add_argument("--attempt", type=Path)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        if args.attempt:
            attempt = _check(args.attempt, collection=True)
        else:
            root = _check(args.root, collection=True)
            folder = root / ARCHIVE / args.session.isoformat()
            if _check(folder, collection=True) != folder:
                raise ValueError("Symlink in delayed SIP session archive")
            attempts = list(folder.glob("attempt-*"))
            if len(attempts) != 1 or _check(attempts[0], collection=True) != attempts[0]:
                raise ValueError("Expected one delayed SIP capture attempt for the session")
            attempt = attempts[0]
        client = SipTradeHistory(Credentials.from_environment()) if args.fetch else None
        report = compare(attempt, client)
        result = attempt / "comparison.json"
        if _check(result, collection=True) != result:
            raise ValueError("Symlink in delayed SIP comparison receipt path")
        publish(result, report)
        print(json.dumps(report, sort_keys=True))
        return int(
            any(
                item["status"] != "compared"
                for checkpoint in report["checkpoints"].values()
                for item in checkpoint["symbols"].values()
            )
        )
    except requests.RequestException as error:
        parser.error(f"Historical SIP request failed: {type(error).__name__}")
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
