"""Recheck the three missing DBC marks and compare development distributions with issuers."""

import json

import pandas as pd
import requests
from bs4 import BeautifulSoup
from collect_monthly_trend import BASE, load, requests_for, save

from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

SOURCES = {
    "IEF": "https://www.ishares.com/us/products/239456/ishares-710-year-treasury-bond-etf",
    "SPY": "https://www.ssga.com/bin/v1/ssmp/fund/dividend-distribution?"
    "country=us&language=en&role=intermediary&product=etfs&ticker=SPY",
}


def verify_marks():
    client = HistoricalClient(Credentials.from_environment())
    summary = []
    for day in ("2018-04-02", "2018-08-01", "2019-02-01"):
        opened = schedule(day, day).open.iloc[0]
        params = {
            "symbols": "DBC",
            "start": opened.isoformat(),
            "end": (opened + pd.Timedelta(minutes=6)).isoformat(),
            "adjustment": "raw",
            "timeframe": "1Min",
            "limit": 10000,
            "asof": "-",
            "feed": "sip",
        }
        key = "recovery/" + day
        save(key, params, "bars", lambda p=params: (page.body for page in client.pages("bars", p)))
        stamps = [r["t"] for page in load(key, params, "bars") for r in page["bars"].get("DBC", [])]
        summary.append(
            {"session": day, "returned": stamps, "sha256": sha256(BASE / (key + ".json"))}
        )
    publish(BASE.parent / "dbc-recovery.json", summary)


def distributions(symbol, source):
    if symbol == "SPY":
        return json.loads(source.read_bytes())
    soup = BeautifulSoup(source.read_bytes(), "html.parser")
    components = (
        json.loads(n["componentprops"])
        for n in soup.find_all("walrus-render-on-client", componentprops=True)
    )
    table = next(
        props["distributionTableData"] for props in components if props.get("distributionTableData")
    )
    cols = {c["name"]: c["formattedValue"] for c in table}
    return [
        dict(zip(("exDate", "payableDate", "dividend"), row, strict=True))
        for row in zip(cols["exDate"], cols["payableDate"], cols["totalDistribution"], strict=True)
    ]


def verify_distributions():
    audit = {}
    requests_by_name = {name: params for name, _, params in requests_for("development")}
    for symbol, url in SOURCES.items():
        folder = BASE / "issuer-audit"
        folder.mkdir(exist_ok=True)
        source = folder / symbol
        if not source.exists():
            response = requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
            response.raise_for_status()
            with source.open("xb") as stream:
                stream.write(response.content)
        issuer = {}
        for row in distributions(symbol, source):
            day = str(pd.Timestamp(row["exDate"]).date())
            if "2016-06-01" <= day <= "2021-12-31":
                issuer[day] = row
        name = symbol + "-actions"
        rows = load("development/" + name, requests_by_name[name], "corporate_actions")
        vendor = {
            r["ex_date"] for page in rows for r in page["corporate_actions"]["cash_dividends"]
        }
        audit[symbol] = {
            "source": url,
            "issuer_response_sha256": sha256(source),
            "alpaca_sha256": sha256(BASE / "development" / (name + ".json")),
            "issuer_development": issuer,
            "missing_in_alpaca": sorted(issuer.keys() - vendor),
            "extra_in_alpaca": sorted(vendor - issuer.keys()),
        }
    publish(BASE.parent / "issuer-distribution-audit.json", audit)


if __name__ == "__main__":
    verify_marks()
    verify_distributions()
    print("DBC recovery and issuer evidence verified")
