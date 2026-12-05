"""Observe the December 7 FINRA file at fixed checkpoints before the next core open."""

import argparse
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zoneinfo import ZoneInfo

from audit_finra_short_sale_volume import BASE_URL, FIELDS, SYMBOLS, file_name, inspect_receipt
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule

ARCHIVE = Path("data/quarantine/finra-short-sale-volume-observation-v1")
CATALOG_URL = "https://www.finra.org/finra-data/browse-catalog/short-sale-volume-data/daily-short-sale-volume-files"
TRADE_DATE = date(2026, 12, 7)
NEXT_SESSION = date(2026, 12, 8)
EASTERN = ZoneInfo("America/New_York")
MINUTE = timedelta(minutes=1)
HEADERS = {"Accept-Encoding": "identity"}
CANONICAL = BASE_URL + file_name(TRADE_DATE, "CNMS")
UNREADABLE = (KeyError, OSError, TypeError, ValueError)
LINKED_FILENAME = re.compile(
    rf"CNMSshvol{TRADE_DATE:%Y%m%d}(?:[A-Za-z_ .-][A-Za-z0-9_ .-]*)?\.txt", re.IGNORECASE
)


class Catalog(HTMLParser):
    def __init__(self):
        super().__init__()
        self.urls = set()

    def handle_starttag(self, tag, attrs):
        link = dict(attrs).get("href") or ""
        if tag != "a" or not link.startswith(BASE_URL):
            return
        url = urlsplit(link)
        name = unquote(link.removeprefix(BASE_URL))
        if not url.query and not url.fragment and LINKED_FILENAME.fullmatch(name):
            self.urls.add(link)


def eastern_at(day, hour, minute):
    return datetime.combine(day, time(hour, minute), EASTERN).astimezone(UTC)


def schedule_observation():
    calendar = schedule(TRADE_DATE.isoformat(), NEXT_SESSION.isoformat())
    if list(calendar.index.date) != [TRADE_DATE, NEXT_SESSION]:
        raise ValueError("Expected back-to-back FINRA trade and comparison sessions")
    if calendar.iloc[0]["close"] != eastern_at(TRADE_DATE, 16, 0):
        raise ValueError("Expected the scheduled regular close for the source date")
    reference = calendar.iloc[1]["open"].to_pydatetime()
    slots = {
        "before_finra_deadline": eastern_at(TRADE_DATE, 17, 55),
        "after_finra_deadline": eastern_at(TRADE_DATE, 18, 5),
        "before_next_open": reference - 5 * MINUTE,
    }
    return slots, reference


def due_slot(slots, now):
    return next((name for name, start in slots.items() if start <= now < start + MINUTE), None)


def slot_path(root, slot):
    path = root / ARCHIVE / f"{slot}.json"
    if _check(path, collection=True) != path:
        raise ValueError("FINRA publication path contains a symlink")
    return path


def catalog_evidence(page, cutoff):
    raw, received = verify_response(page, CATALOG_URL, cutoff)
    if raw is None:
        raise ValueError("FINRA catalog response postdates its publication")
    result = {
        "status": "http_unavailable",
        "http_status": page["http_status"],
        "http_received_at_utc": received.isoformat(),
        "body_sha256": page["body_sha256"],
    }
    if page["http_status"] != 200 or page["error"] is not None:
        return result
    parser = Catalog()
    parser.feed(raw.decode("utf-8"))
    return {
        **result,
        "status": "catalog_observed",
        "canonical_listed": CANONICAL in parser.urls,
        "additional_file_links": sorted(parser.urls - {CANONICAL}),
    }


def linked_path(root, slot, url):
    return slot_path(root, f"{slot}-linked-{sha256(url.encode()).hexdigest()}")


def describe_linked_files(root, slot, catalog, catalog_published, cutoff):
    result = {}
    for url in catalog.get("additional_file_links", ()):
        try:
            saved = read_timed_report(linked_path(root, slot, url), cutoff)
            if saved is None:
                result[url] = {"status": "not_captured"}
                continue
            raw, published = saved
            payload = json.loads(raw)
            source = payload["file"]
            if (
                payload["catalog_body_sha256"] != catalog["body_sha256"]
                or stamp(source["requested_at_utc"]) < catalog_published
            ):
                raise ValueError("FINRA linked file does not follow its captured catalog response")
            coverage, rows = inspect_receipt(
                source, TRADE_DATE, "CNMS", published, expected_url=url
            )
            if coverage["status"] == "not_yet_received":
                raise ValueError("FINRA linked file response postdates its publication")
        except UNREADABLE as error:
            result[url] = {"status": "unverifiable", "reason": str(error)}
        else:
            result[url] = {
                **coverage,
                "reported_rows": reported_rows(rows),
                "available_at_utc": published.isoformat(),
                "capture_sha256": sha256(raw).hexdigest(),
            }
    return result


def reported_rows(rows):
    return {
        symbol: {
            **{name: str(value) for name, value in zip(FIELDS, row.shares, strict=True)},
            "reporting_facilities": sorted(row.markets),
        }
        for symbol, row in sorted(rows.items())
    }


def describe(raw, published, slot, start):
    data = json.loads(raw)
    if data["slot"] != slot or data["trade_date_et"] != TRADE_DATE.isoformat():
        raise ValueError("FINRA publication carries the wrong slot or trade date")
    file, catalog = data["file"], data["catalog"]
    if not start <= stamp(file["requested_at_utc"]) < start + MINUTE:
        raise ValueError("FINRA file request started outside the fixed checkpoint")
    try:
        coverage, rows = inspect_receipt(file, TRADE_DATE, "CNMS", published)
        if coverage["status"] == "not_yet_received":
            raise ValueError("FINRA file response postdates its publication")
    except UNREADABLE as error:
        coverage, rows = {"status": "unverifiable", "reason": str(error)}, {}
    try:
        if stamp(file["received_at_utc"]) > stamp(catalog["requested_at_utc"]):
            raise ValueError("FINRA catalog request precedes the file response")
        catalog_summary = catalog_evidence(catalog, published)
    except UNREADABLE as error:
        catalog_summary = {"status": "unverifiable", "reason": str(error)}
    return {
        "status": coverage["status"],
        "file": {**coverage, "reported_rows": reported_rows(rows)},
        "catalog": catalog_summary,
        "available_at_utc": published.isoformat(),
        "capture_sha256": sha256(raw).hexdigest(),
    }


def audit(root, as_of):
    slots, reference = schedule_observation()
    attempts, eligible = {}, []
    linked_versions = {}
    for name, start in slots.items():
        try:
            result = read_timed_report(slot_path(root, name), as_of)
            if result is None:
                attempt = {
                    "status": "pending" if as_of < start + 2 * MINUTE else "missing_publication"
                }
            else:
                raw, published = result
                attempt = describe(raw, published, name, start)
                if published < reference and attempt["status"] == "verified_file":
                    eligible.append((published, name, attempt))
                linked = describe_linked_files(root, name, attempt["catalog"], published, as_of)
                attempt["linked_files"] = linked
                for url, row in linked.items():
                    if (
                        row["status"] != "verified_file"
                        or stamp(row["available_at_utc"]) >= reference
                    ):
                        continue
                    key = (url, row["body_sha256"])
                    version = {"url": url, "slot": name, **row}
                    if (
                        key not in linked_versions
                        or version["available_at_utc"] < linked_versions[key]["available_at_utc"]
                    ):
                        linked_versions[key] = version
        except UNREADABLE as error:
            attempt = {"status": "unverifiable", "reason": str(error)}
        attempts[name] = {"launch_at_utc": start.isoformat(), **attempt}
    selected = max(eligible, default=None, key=lambda row: row[0])
    return {
        "scope": "finra_canonical_file_observation",
        "trade_date_et": TRADE_DATE.isoformat(),
        "comparison_session_et": NEXT_SESSION.isoformat(),
        "reference_open_utc": reference.isoformat(),
        "as_of_utc": as_of.isoformat(),
        "attempts": attempts,
        "verified_file_versions_before_open": len(
            {row[2]["file"]["body_sha256"] for row in eligible}
        ),
        "latest_verified_file_before_open": selected[1] if selected else None,
        "verified_linked_versions_before_open": sorted(
            linked_versions.values(), key=lambda row: (row["available_at_utc"], row["url"])
        ),
        "both_symbols_covered_in_latest_before_open": bool(
            selected and set(selected[2]["file"]["covered_symbols"]) == set(SYMBOLS)
        ),
    }


def capture(root):
    slots, _ = schedule_observation()
    now = now_utc()
    slot = due_slot(slots, now)
    if slot is None:
        return {"status": "outside_capture_window"}
    path = slot_path(root, slot)
    if read_timed_report(path, now) is None:
        if path.exists():
            payload = json.loads(path.read_bytes())
        else:
            file = request(CANONICAL, headers=HEADERS)
            if due_slot(slots, stamp(file["requested_at_utc"])) != slot:
                return {"status": "request_started_outside_capture_window"}
            payload = {
                "slot": slot,
                "trade_date_et": TRADE_DATE.isoformat(),
                "file": file,
                "catalog": request(CATALOG_URL, headers=HEADERS),
            }
        publish_timed_report(path, payload)
    raw, published = read_timed_report(path, now_utc())
    catalog = describe(raw, published, slot, slots[slot])["catalog"]
    for url in catalog.get("additional_file_links", ()):
        linked = linked_path(root, slot, url)
        if read_timed_report(linked, now_utc()) is None:
            if linked.exists():
                payload = json.loads(linked.read_bytes())
            else:
                payload = {
                    "catalog_body_sha256": catalog["body_sha256"],
                    "file": request(url, headers=HEADERS),
                }
            publish_timed_report(linked, payload)
    return audit(root, now_utc())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("--as-of requires status and a current or earlier clock")
    try:
        root = _check(args.root, collection=True)
        result = capture(root) if args.mode == "run-due" else audit(root, args.as_of or now)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
