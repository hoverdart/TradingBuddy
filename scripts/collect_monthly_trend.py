"""Archive paginated original responses for the registered monthly experiment."""

import argparse
import base64
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import requests

from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

BASE = Path("data/monthly-trend-v1/inputs")
CFG = json.loads(Path("research/registrations/monthly-trend-v1/config.json").read_bytes())
SYMBOLS = CFG["symbols"]


def save(name, params, source, fetch):
    path = BASE / (name + ".json")
    if path.exists():
        list(load(name, params, source))
        return
    pages = []
    for body in fetch():
        pages.append(
            {"bytes": base64.b64encode(body).decode(), "sha256": hashlib.sha256(body).hexdigest()}
        )
    publish(
        path,
        {
            "params": params,
            "source": source,
            "retrieved": datetime.now(UTC).isoformat(),
            "pages": pages,
        },
    )


def load(name, params, source):
    record = json.loads((BASE / (name + ".json")).read_bytes())
    if record["params"] != params or record["source"] != source:
        raise ValueError(f"Wrong request {name}")
    for page in record["pages"]:
        data = base64.b64decode(page["bytes"], validate=True)
        if hashlib.sha256(data).hexdigest() != page["sha256"]:
            raise ValueError(f"Changed page {name}")
        yield_payload = json.loads(data)
        yield yield_payload


def requests_for(split):
    start, end = (
        (CFG["start"], CFG["development"][1]) if split == "development" else CFG["reserved"]
    )
    if split == "prospective":
        start, end = "2025-12-01", CFG["prospective"][1]
    for symbol in SYMBOLS:
        yield (
            symbol + "-bars",
            "bars",
            {
                "symbols": symbol,
                "start": start,
                "end": end + "T23:59:59Z",
                "feed": "sip",
                "timeframe": "1Day",
                "adjustment": "raw",
                "asof": "-",
                "limit": 10000,
            },
        )
        yield (
            symbol + "-actions",
            "corporate_actions",
            {"symbols": symbol, "start": start, "end": end, "limit": 1000},
        )
    cal = schedule(start, end)
    for _, g in cal.groupby(cal.index.strftime("%Y-%m")):
        opened = g.open.iloc[0]
        if str(opened.date()) < CFG["development"][0]:
            continue
        yield (
            str(opened.date()),
            "bars",
            {
                "symbols": ",".join(SYMBOLS),
                "start": opened.isoformat(),
                "end": (opened + pd.Timedelta(minutes=2)).isoformat(),
                "timeframe": "1Min",
                "feed": "sip",
                "adjustment": "raw",
                "asof": "-",
                "limit": 10000,
            },
        )
    yield (
        "rates",
        "effr",
        {
            "startDate": str((pd.Timestamp(start) - pd.Timedelta(days=10)).date()),
            "endDate": end,
            "type": "rate",
        },
    )


def collect(split):
    if split == "prospective" and datetime.now(UTC) < pd.Timestamp("2030-01-01", tz="UTC"):
        raise ValueError("Prospective window pending")
    if split != "development" and not (BASE.parent / "development-results.json").is_file():
        raise ValueError("Development incomplete; reserved inputs remain sealed")
    client = HistoricalClient(Credentials.from_environment())
    for name, source, params in requests_for(split):
        if source == "effr":

            def fetch(p=params):
                r = requests.get(
                    "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json",
                    params=p,
                    timeout=45,
                )
                r.raise_for_status()
                return [r.content]
        else:

            def fetch(s=source, p=params):
                return (page.body for page in client.pages(s, p))

        save(split + "/" + name, params, source, fetch)
    print(f"Archived {split} input requests")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("split", choices=["development", "reserved", "prospective"])
    collect(parser.parse_args().split)
