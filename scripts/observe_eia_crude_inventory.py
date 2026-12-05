"""Collect and replay prospective EIA commercial crude inventory receipts."""

import argparse
import base64
import csv
import json
import re
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import StringIO
from pathlib import Path
from time import sleep
from urllib.parse import urlsplit
from uuid import uuid4

import requests
from audit_eia_crude_inventory import EASTERN
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp, verify_response

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/eia-crude-release-observer-v1")
SCOPE = "eia_crude_release_observation_v1"
ORIGIN = "https://ir.eia.gov"
CONTROL = date(2026, 12, 2)
START, END = date(2026, 12, 9), date(2027, 1, 13)
SLOTS_MINUTES = (1, 6)
CAPTURE_MINUTES = 10
FILES = {"inventory": "wpsr_html.json", "edition": "psw00.csv"}
TITLE = "Commercial Crude Oil Stocks (Excluding SPR) (thousand barrels)"
REDIRECTS = {301, 302, 303, 307, 308}
MARKER_SUFFIX = ".publication.json"


def pilot_releases():
    return tuple(START + timedelta(days=offset) for offset in range(0, (END - START).days + 1, 7))


def scheduled_at(day):
    return datetime.combine(day, time(10, 30), EASTERN).astimezone(UTC)


def inside_capture(day, clock):
    return day in pilot_releases() and scheduled_at(day) <= clock < (
        scheduled_at(day) + timedelta(minutes=CAPTURE_MINUTES)
    )


def endpoint(filename, *, product="wpsr"):
    return f"{ORIGIN}/{product}/{filename}"


def redirect_endpoint(filename, *, product="wpsr"):
    return f"{ORIGIN}/secure/{product}/{filename}"


def request_file(filename, *, product="wpsr"):
    """Follow a normal public release redirect and omit its signed query from the receipt."""
    url = endpoint(filename, product=product)
    kwargs = {
        "timeout": (4, 8),
        "allow_redirects": False,
        "headers": {"User-Agent": "TradingBuddy-source-audit/1.0"},
    }
    started = now_utc()
    response, error, redirected = None, None, None
    try:
        response = requests.get(url, **kwargs)
        if response.status_code in REDIRECTS:
            target = urlsplit(response.headers.get("Location", ""))
            expected = redirect_endpoint(filename, product=product)
            if target._replace(query="", fragment="").geturl() != expected:
                error = "unexpected_redirect"
            else:
                redirected = expected
                response = requests.get(target.geturl(), **kwargs)
    except (requests.RequestException, ValueError) as exc:
        error = type(exc).__name__
    received = now_utc()
    body = response.content if response is not None else b""
    headers = response.headers if response is not None else {}
    return {
        "url": url,
        "redirect_endpoint": redirected,
        "requested_at_utc": started.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": response.status_code if response is not None else None,
        "error": error,
        "headers": {
            key: headers[key] for key in ("Date", "ETag", "Last-Modified") if key in headers
        },
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode("ascii"),
    }


def inventory_table(body, week_end):
    ((title, rows),) = json.loads(body).items()
    if re.sub(r"<sup>\d+</sup>", "", title) != TITLE:
        raise ValueError("EIA inventory table has unexpected scope or units")
    (points,) = [row["data_points"] for row in rows if row["label"] == "United States"]
    dated = {
        datetime.strptime(key, "%m/%d/%y").date(): value
        for key, value in points.items()
        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{2}", key)
    }
    prior = week_end - timedelta(days=7)
    if not dated or max(dated) != week_end or prior not in dated:
        raise ValueError("EIA inventory table does not cover the expected week and prior week")
    return tuple(
        int(points_value.replace(",", ""))
        for points_value in (dated[week_end], dated[prior], points["week-on-week change"])
    )


def edition_levels(body, release_day, week_end):
    reader = csv.DictReader(StringIO(body.decode("utf-8-sig")))
    national = [row for row in reader if row["Region"] == "U.S." and row["Sourcekey"] == "WCESTUS1"]
    if {row["Release_Date"] for row in national} != {release_day.isoformat()}:
        raise ValueError("EIA time-series file is for a different release date")
    by_date = {date.fromisoformat(row["Date"]): row for row in national}
    if len(by_date) != len(national) or max(by_date) != week_end:
        raise ValueError("EIA time-series file repeats dates or is for a different week")
    levels = []
    for day in (week_end, week_end - timedelta(days=7)):
        row = by_date[day]
        level = Decimal(row["Value"])
        if row["Suppression_Flag"].strip() or not level.is_finite() or level != level.to_integral():
            raise ValueError("EIA time-series inventory is suppressed or has invalid units")
        levels.append(int(level))
    return tuple(levels)


def source_inventory(inventory_bytes, edition_bytes, release_day):
    week_end = release_day - timedelta(days=5)
    current, previous, change = inventory_table(inventory_bytes, week_end)
    if edition_levels(edition_bytes, release_day, week_end) != (current, previous):
        raise ValueError("EIA inventory and time-series stock levels disagree")
    if min(current, previous) <= 0 or abs(current - previous - change) > 1:
        raise ValueError("EIA published change exceeds the stock-level rounding allowance")
    return {
        "week_ending": week_end.isoformat(),
        "current_thousand_barrels": current,
        "prior_thousand_barrels": previous,
        "published_change_thousand_barrels": change,
    }


def capture(folder, release_day, *, preflight=False):
    started = now_utc()
    if preflight:
        if release_day != CONTROL or started < scheduled_at(release_day):
            raise ValueError("EIA preflight must use the already released control")
    elif not inside_capture(release_day, started):
        return None
    responses = {"inventory": request_file(FILES["inventory"])}
    sleep(1)
    responses["edition"] = request_file(FILES["edition"])
    path = folder / f"{started:%Y%m%dT%H%M%S%fZ}-{uuid4().hex[:12]}.json"
    publish_timed_report(
        path,
        {
            "scope": SCOPE,
            "release_date_et": release_day.isoformat(),
            "mode": "preflight" if preflight else "scheduled",
            "started_at_utc": started.isoformat(),
            "responses": responses,
        },
    )
    return path


def inspect_attempt(raw, available, release_day, *, preflight):
    attempt = json.loads(raw)
    started = stamp(attempt["started_at_utc"])
    if (
        attempt["scope"] != SCOPE
        or attempt["release_date_et"] != release_day.isoformat()
        or attempt["mode"] != ("preflight" if preflight else "scheduled")
        or started > available
        or (preflight and (release_day != CONTROL or started < scheduled_at(release_day)))
        or (not preflight and not inside_capture(release_day, started))
        or set(attempt["responses"]) != set(FILES)
    ):
        raise ValueError("EIA attempt disagrees with its capture clock, target edition or sources")
    latest = started
    sources, payloads = {}, {}
    for role, filename in FILES.items():
        record = attempt["responses"][role]
        body, received = verify_response(record, endpoint(filename), available)
        if (
            body is None
            or stamp(record["requested_at_utc"]) < latest
            or record["redirect_endpoint"] not in (None, redirect_endpoint(filename))
        ):
            raise ValueError("EIA response disagrees with its capture sequence or source")
        latest = received
        sources[role] = {
            "url": endpoint(filename),
            "http_status": record["http_status"],
            "http_received_at_utc": received.isoformat(),
            "body_sha256": record["body_sha256"],
            "error": record["error"],
        }
        if record["http_status"] == 200 and record["error"] is None:
            payloads[role] = body
    summary = {"sources": sources, "status": "http_unavailable"}
    if set(payloads) == set(FILES):
        try:
            facts = source_inventory(payloads["inventory"], payloads["edition"], release_day)
        except (AttributeError, InvalidOperation, KeyError, TypeError, ValueError) as error:
            summary.update(status="unverified_edition", reason=str(error))
        else:
            summary.update(status="verified", facts=facts)
    return summary


def recover(folder, release_day, clock):
    for path in sorted(checked(folder).glob("*.json")):
        if path.name.endswith(MARKER_SUFFIX) or path.with_suffix(MARKER_SUFFIX).exists():
            continue
        raw = checked(path).read_bytes()
        inspect_attempt(raw, clock, release_day, preflight=False)
        publish_timed_report(path, json.loads(raw))


def replay(folder, release_day, as_of, *, preflight=False):
    attempts = []
    for marker in sorted(checked(folder).glob(f"*{MARKER_SUFFIX}")):
        path = folder / (marker.name.removesuffix(MARKER_SUFFIX) + ".json")
        publication = read_timed_report(path, as_of)
        if publication is None:
            continue
        raw, available = publication
        observation = inspect_attempt(raw, available, release_day, preflight=preflight)
        attempts.append(
            {
                "archive": path.name,
                "archive_sha256": sha256(raw).hexdigest(),
                "available_at_utc": available.isoformat(),
                **observation,
            }
        )
    attempts.sort(key=lambda item: (stamp(item["available_at_utc"]), item["archive"]))
    verified = [row for row in attempts if row["status"] == "verified"]
    return {
        "scope": SCOPE,
        "mode": "preflight" if preflight else "scheduled",
        "release_date_et": release_day.isoformat(),
        "scheduled_release_utc": scheduled_at(release_day).isoformat(),
        "publisher_actual_publication_at_utc": None,
        "as_of_utc": as_of.isoformat(),
        "attempts": attempts,
        "first_verified": verified[0] if verified else None,
        "latest_verified": verified[-1] if verified else None,
        "changed_since_first": any(row["facts"] != verified[0]["facts"] for row in verified),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run-due", "preflight", "status", "recover"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--release-date", type=date.fromisoformat)
    parser.add_argument("--as-of", type=stamp, help="historical cutoff for read-only status")
    args = parser.parse_args()
    if args.as_of is not None and args.mode != "status":
        parser.error("--as-of only applies to status")
    if (args.release_date is not None) != (args.mode in ("status", "recover")):
        parser.error("A release date is required for status or recovery only")
    try:
        clock = now_utc()
        preflight = args.mode == "preflight"
        day = CONTROL if preflight else args.release_date or clock.astimezone(EASTERN).date()
        if args.mode == "run-due" and not inside_capture(day, clock):
            print(json.dumps({"status": "outside_capture_window"}))
            return
        if not preflight and day not in pilot_releases():
            raise ValueError("Release date is outside the EIA transition pilot")
        folder = checked(
            _check(args.root, collection=True)
            / ARCHIVE
            / ("preflight" if preflight else "scheduled")
            / str(day)
        )
        if args.mode in ("run-due", "recover"):
            recover(folder, day, clock)
        if args.mode in ("run-due", "preflight"):
            capture(folder, day, preflight=preflight)
        report = replay(folder, day, args.as_of or now_utc(), preflight=preflight)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    if preflight and (not report["attempts"] or report["attempts"][-1]["status"] != "verified"):
        raise SystemExit(2)


if __name__ == "__main__":
    main()
