"""Collect bounded, signal-independent historical quote pages for the active interval."""

import gzip
import hashlib
import json
import os
import struct
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd
from check_forward_coverage import DEFAULT_ROOT

from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

LIMIT = 32 * 1024**2
ARCHIVE = Path("data/quarantine/huber-account-active-v1")


def tape_evidence(root, day, start, end, cap, *, filled_at=None):
    folder = root / ARCHIVE / day
    marker = folder / "manifest.json"
    if not marker.exists():
        return {"status": "unavailable"}
    record = json.loads(marker.read_bytes())
    if record.get("status") == "exceeds_limit":
        return {"status": "exceeds_limit"}
    active_end = end if filled_at is None else min(end, filled_at)
    path = folder / "pages.gz"
    if hashlib.sha256(path.read_bytes()).hexdigest() != record["sha256"]:
        raise ValueError("Changed archived quote pages")
    params = record["params"]
    if (
        pd.Timestamp(params["start"]) != start
        or pd.Timestamp(params["end"]) != end
        or params["symbols"] != "XLF"
        or params["feed"] != "sip"
    ):
        raise ValueError("Quote interval mismatch")
    ticks = set()
    with gzip.open(path, "rb") as stream:
        for _ in range(record["pages"]):
            (size,) = struct.unpack(">I", stream.read(4))
            page = json.loads(stream.read(size))
            for q in (page["quotes"] or {}).get("XLF", []):
                stamp = pd.Timestamp(q["t"])
                if start <= stamp < active_end:
                    ticks.add(
                        (stamp, Decimal(str(q["bp"])), Decimal(str(q["ap"])), q["bs"], q["as"])
                    )
        if stream.read(1):
            raise ValueError("Extra quote page")
    counts = {}
    for stamp, *_ in ticks:
        counts[stamp] = counts.get(stamp, 0) + 1
    touches = sorted(
        stamp
        for stamp, bid, ask, bs, az in ticks
        if counts[stamp] == 1 and 0 < bid <= ask <= cap and min(bs, az) > 0
    )
    return {
        "status": "observed",
        "sha256": record["sha256"],
        "active_end_exclusive": active_end.isoformat(),
        "distinct_ticks": len(ticks),
        "ask_at_cap_count": len(touches),
        "first_ask_at_cap": str(touches[0]) if touches else None,
    }


def collect(root, now, client_factory=lambda: HistoricalClient(Credentials.from_environment())):
    cal = schedule("2026-11-30", "2027-06-01").iloc[1:]
    due = cal[
        (cal.close <= now - timedelta(minutes=20))
        & (cal.close - cal.open == timedelta(minutes=390))
    ]
    client = None
    capped = []
    for session, timing in due.iterrows():
        folder = root / ARCHIVE / str(session.date())
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / "pages.gz"
        params = {
            "symbols": "XLF",
            "feed": "sip",
            "sort": "asc",
            "limit": 10000,
            "start": (timing.open + timedelta(minutes=31)).isoformat(),
            "end": (timing.open + timedelta(minutes=60)).isoformat(),
        }
        marker = folder / "manifest.json"
        if marker.exists():
            saved = json.loads(marker.read_bytes())
            if saved.get("status") == "exceeds_limit" and saved["params"] == params:
                capped.append(str(session.date()))
                continue
            if (
                saved["params"] != params
                or saved["sha256"] != hashlib.sha256(target.read_bytes()).hexdigest()
            ):
                raise ValueError("Changed active-interval archive")
            continue
        if client is None:
            client = client_factory()
        total = 0
        pages = 0
        with NamedTemporaryFile(dir=folder) as temp:
            with gzip.GzipFile(fileobj=temp, mode="wb", filename="", mtime=0) as compressed:
                for page in client.pages("quotes", params):
                    total += len(page.body) + 4
                    if total > LIMIT:
                        break
                    compressed.write(struct.pack(">I", len(page.body)) + page.body)
                    pages += 1
            if total > LIMIT:
                publish(marker, {"params": params, "status": "exceeds_limit", "limit": LIMIT})
                capped.append(str(session.date()))
                continue
            temp.flush()
            os.fsync(temp.fileno())
            digest = hashlib.sha256(Path(temp.name).read_bytes()).hexdigest()
            try:
                os.link(temp.name, target)
            except FileExistsError:
                if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                    raise ValueError("Recovery response differs from retained archive") from None
            publish(marker, {"params": params, "pages": pages, "bytes": total, "sha256": digest})
    print(f"{len(due) - len(capped)}/{len(due)} due active intervals verified")
    if capped:
        print("Byte cap excluded:", ", ".join(capped))


if __name__ == "__main__":
    collect(DEFAULT_ROOT, datetime.now(UTC))
