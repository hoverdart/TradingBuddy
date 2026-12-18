"""Public metadata and publisher receipts. Outbound requests never follow discovered links."""

import json
import re
import time
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from io import BytesIO
from urllib.parse import urljoin, urlsplit

import requests
from bs4 import BeautifulSoup
from defusedxml import ElementTree
from pypdf import PdfReader

from .evidence import TOPICS
from .journal import ET, blob, digest, latest, put, rows, stamp, transaction, utc

CPI = {
    "BLS": ("Core CPI", "CUSR0000SA0L1E"),
    "BLS goods": ("Core goods", "CUSR0000SACL1E"),
    "BLS services": ("Core services", "CUSR0000SASLE"),
}
FEEDS = {
    "Fed papers": "https://www.federalreserve.gov/feeds/working_papers.xml",
    "Fed news": "https://www.federalreserve.gov/feeds/press_all.xml",
    "FDIC": "https://www.fdic.gov/quarterly-banking-profile",
    **{k: "https://api.bls.gov/publicAPI/v2/timeseries/data/" + v for k, (_, v) in CPI.items()},
    "DOL": "https://www.dol.gov/ui/data.pdf",
    "Crossref": "https://api.crossref.org/works",
    "OpenAlex": "https://api.openalex.org/works",
}
SEC = "https://data.sec.gov/submissions/"
MAX_BYTES = 8_000_000


def safe(url):
    u = urlsplit(url)
    if (
        u.scheme != "https"
        or not u.hostname
        or u.username
        or u.password
        or "\\" in url
        or any(i.isspace() for i in url)
    ):
        return ""
    return url


def request(url, params, contact):
    headers = {"User-Agent": "TradingBuddy/1.0 public research"}
    if re.fullmatch(re.escape(SEC) + r"CIK\d{10}\.json", url):
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", contact):
            raise ValueError("SEC identity required")
        headers["User-Agent"] = "TradingBuddy " + contact
        time.sleep(0.5)
    elif url not in FEEDS.values():
        raise ValueError("Unknown endpoint")
    with requests.Session() as s:
        s.trust_env = False
        with s.get(
            url, params=params, headers=headers, timeout=(4, 12), allow_redirects=False, stream=True
        ) as r:
            if r.status_code != 200:
                raise ValueError(f"HTTP {r.status_code}")
            data = bytearray()
            for part in r.iter_content(65536):
                if len(data) + len(part) > MAX_BYTES:
                    raise ValueError("Response too large")
                data.extend(part)
            return bytes(data)


def academic(name, body):
    data = json.loads(body)
    if name == "Crossref":
        items = data["message"]["items"]
        total = data["message"]["total-results"]
    else:
        items = data["results"]
        total = data["meta"]["count"]
    result = []
    for item in items:
        title = item.get("title")
        if not title:
            continue
        doi = item.get("DOI") or item.get("doi") or ""
        link = "https://doi.org/" + doi if doi.startswith("10.") else doi or item.get("id")
        if link:
            result.append((title[0] if isinstance(title, list) else title, link))
    return result, f"First {len(items)} of {total} search results"


def parse(name, body, url):
    if name in ("Crossref", "OpenAlex"):
        return academic(name, body)
    if name.startswith("Fed "):
        result = [
            (r.findtext("title"), r.findtext("link"))
            for r in ElementTree.fromstring(body).findall("./channel/item")
        ]
        return result, "Current RSS feed"
    if name == "FDIC":
        soup = BeautifulSoup(body, "html.parser")
        links = sorted(
            set(
                re.findall(
                    r"/quarterly-banking-profile/quarterly-banking-profile-q[1-4]-20\d{2}",
                    str(soup),
                )
            )
        )
        return [
            ("Quarterly Banking Profile · " + x[-7:].upper(), urljoin(url, x)) for x in links
        ], "Linked editions"
    if name.startswith("SEC "):
        data = json.loads(body)
        if int(data["cik"]) != int(name[4:]):
            raise ValueError("Wrong issuer")
        recent = data["filings"]["recent"]
        items = []
        for accession, form, doc, day in zip(
            *(recent[k] for k in ("accessionNumber", "form", "primaryDocument", "filingDate")),
            strict=True,
        ):
            if not re.fullmatch(r"\d{10}-\d{2}-\d{6}", accession) or not re.fullmatch(
                r"[\w.-]+", doc
            ):
                continue
            items.append(
                (
                    f"{data['name']} · {form} · {day}",
                    f"https://www.sec.gov/Archives/edgar/data/"
                    f"{int(data['cik'])}/{accession.replace('-', '')}/{doc}",
                )
            )
            if len(items) >= 20:
                break
        return items, "Latest 20 filing links per issuer"
    raise ValueError("Unsupported publisher")


def publisher(name, body):
    if name in CPI:
        title, code = CPI[name]
        raw = json.loads(body)
        (series,) = raw["Results"]["series"]
        if raw["status"] != "REQUEST_SUCCEEDED" or series["seriesID"] != code:
            raise ValueError("Wrong CPI series")
        levels = {}
        for index, item in enumerate(series["data"]):
            if not re.fullmatch(r"M(0[1-9]|1[0-2])", item["period"]):
                raise ValueError("Invalid CPI month")
            period = item["year"] + "-" + item["period"][1:]
            if (
                period in levels
                or not re.fullmatch(r"\d{4}-\d{2}", period)
                or period > utc().astimezone(ET).strftime("%Y-%m")
            ):
                raise ValueError("Invalid CPI observation")
            levels[period] = (item["value"], index)
        period = max(levels)
        previous = (datetime.fromisoformat(period + "-01") - timedelta(days=1)).strftime("%Y-%m")
        start, i = levels[previous]
        end, j = levels[period]
        for level in (start, end):
            if not re.fullmatch(r"\d+\.\d{3}", level) or Decimal(level) <= 0:
                raise ValueError("Missing adjacent CPI observation")
        if name == "BLS":
            yield (
                "C29",
                period,
                "Core CPI index level",
                end,
                f"Results.series[0].data[{j}].value",
                {},
            )
        change = ((Decimal(end) / Decimal(start) - 1) * 100).quantize(
            Decimal("0.1"), rounding=ROUND_HALF_UP
        )
        inputs = dict(beginning_month=previous, beginning_index=start, ending_index=end)
        yield (
            "C29",
            period,
            title + " monthly change (%)",
            str(change),
            f"Results.series[0].data[{i},{j}].value",
            dict(inputs=inputs),
        )
    elif name == "DOL":
        import audit_ui_claims_vintages as jobless

        page = " ".join(PdfReader(BytesIO(body)).pages[0].extract_text().split())
        day = datetime.strptime(
            re.search(r"\(Eastern\) (\w+, \w+ \d+, \d{4})", page)[1], "%A, %B %d, %Y"
        ).date()
        if datetime(day.year, day.month, day.day, 8, 30, tzinfo=ET) > utc():
            raise ValueError("Future release")
        values = jobless.parse_edition(body, day)
        for series in ("initial_claims", "continuing_claims"):
            field = values[series]
            for key in ("advance", "published_weekly_change", "previous_revised"):
                if field[key] is None:
                    continue
                week = field["week_ending"]
                if key == "previous_revised":
                    week = datetime.fromisoformat(str(week)).date() - jobless.WEEK
                label = f"{series} {key} (week ending {week})"
                label = label.replace("_", " ").capitalize()
                yield "C26", str(day), label, field[key], f"page 1/{series}/{key}", {}


def observe(c, name, body, url, sha, received):
    for lead, edition, label, value, locator, facts in publisher(name, body):
        key = f"{lead}/{edition}/{label}"
        old = latest(c, "fact", key)
        src = dict(
            receipt_sha256=sha,
            source_urls={name: url},
            available_at_utc=received,
            citation_id=locator,
            **facts,
            value=value,
        )
        prior = old["citations"] if old else []
        if any(
            x["receipt_sha256"] == sha
            or (x["source_urls"] == src["source_urls"] and x["value"] == value)
            for x in prior
        ):
            continue
        refs = [*prior, src]
        conflict = len({str(x["value"]) for x in refs}) > 1
        text = label + " · " + ("Sources disagree" if conflict else str(value))
        status = "conflict" if conflict else "verified"
        put(
            c,
            "fact",
            key,
            TOPICS[lead] + " · " + edition,
            text,
            status,
            lead=lead,
            edition=edition,
            label=label,
            citations=refs,
            semantic=digest([status, text]),
        )


def discover(c, home, alive, fetch=request):
    topics = ["unemployment insurance claims", "bank net interest margins", "core inflation"]
    watch = rows(c, ["watch"])
    topics.extend(w["title"] for w in watch if w["status"] == "public")
    topic = topics[utc().astimezone(ET).date().toordinal() % len(topics)]
    params = {
        "OpenAlex": {"search": topic, "per_page": 10, "select": "id,title,doi"},
        "Crossref": {"query.title": topic, "rows": 10, "select": "title,DOI"},
    }
    contact_file = home / "sec-contact"
    if contact_file.is_symlink():
        raise ValueError("Unsafe contact path")
    contact = contact_file.read_text().strip() if contact_file.exists() else ""
    feeds = FEEDS.copy()
    if contact:
        put(c, "coverage", "SEC", "SEC EDGAR", "See individual issuer coverage", "configured")
        issuers = [
            "0001064641",
            "0001107414",
            *[w["title"] for w in watch if w["status"] == "issuer"],
        ]
        feeds.update({"SEC " + i: f"{SEC}CIK{i}.json" for i in issuers})
    else:
        put(
            c, "coverage", "SEC", "SEC EDGAR", "Waiting for local contact configuration", "disabled"
        )
    for r in rows(c, ["coverage"]):
        if r["name"].startswith("SEC ") and r["name"] not in feeds:
            put(c, "coverage", r["name"], r["title"], "Issuer no longer monitored", "inactive")
    for name, url in feeds.items():
        if not alive():
            break
        scope = params.get(name, {})
        try:
            body = fetch(url, scope, contact if name.startswith("SEC ") else "")
            received = stamp()
            sha = blob(home, body) if name in CPI or name == "DOL" else digest(body)
            with transaction(c):
                if name in CPI or name == "DOL":
                    observe(c, name, body, url, sha, received)
                    detail = "Latest publisher observation"
                else:
                    items, detail = parse(name, body, url)
                    if not items:
                        raise ValueError("Empty response")
                    for title, link in items:
                        if not title or not safe(link) or len(link) > 1500:
                            continue
                        link = link.strip()
                        key = digest([name, link])
                        put(
                            c,
                            "source",
                            key,
                            " ".join(title.split())[:400],
                            name,
                            "unverified",
                            url=link,
                            rights="Metadata only",
                            publisher=name,
                        )
                put(
                    c,
                    "coverage",
                    name,
                    name,
                    detail,
                    "checked",
                    sha=sha,
                    checked=received,
                    query=scope,
                    url=url,
                )
        except Exception as exc:
            msg = (
                str(exc)
                if isinstance(exc, ValueError) and str(exc).startswith("HTTP ")
                else type(exc).__name__
            )
            put(
                c,
                "coverage",
                name,
                name,
                "Source unavailable · " + msg,
                "blocked",
                checked=stamp(),
                query=scope,
            )
