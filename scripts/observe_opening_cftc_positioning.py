"""Save and compare the two CFTC exports of the December 1 E-mini positioning report."""

import argparse
import json
from datetime import UTC, date, datetime, time
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from cftc_equity_positioning_source import (
    API,
    ARCHIVE,
    dated_positions,
    dated_url,
    report_query,
    report_rows,
)
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import publish_timed_report, read_timed_report
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check

OPENING = date(2026, 12, 7)
REFERENCE = date(2026, 12, 1)
CUTOFF = datetime.combine(OPENING, time(10), ZoneInfo("America/New_York")).astimezone(UTC)
SCOPE = "cftc_eminisp_futures_only_opening_check"
UNREADABLE = (KeyError, OSError, TypeError, ValueError, OverflowError)


def urls():
    return {
        "platform": f"{API}?{urlencode(report_query(REFERENCE, REFERENCE))}",
        "dated_report": dated_url(REFERENCE),
    }


def inspect(raw, available):
    envelope = json.loads(raw)
    responses = envelope["responses"]
    endpoints = urls()
    if envelope["scope"] != SCOPE or responses.keys() != endpoints.keys():
        raise ValueError("CFTC receipt does not match the prospective report scope")
    sources = {}
    for name, url in endpoints.items():
        response = responses[name]
        body, received = verify_response(response, url, available)
        if body is None:
            raise ValueError("CFTC receipt follows its claimed availability time")
        source = {
            "http_received_at_utc": received.isoformat(),
            "body_sha256": response["body_sha256"],
        }
        if response["http_status"] != 200 or response["error"] is not None:
            sources[name] = {
                **source,
                "status": "http_unavailable",
                "http_status": response["http_status"],
                "error": response["error"],
            }
            continue
        try:
            if name == "platform":
                source.update(report_rows(body, REFERENCE, REFERENCE, received)[REFERENCE])
            else:
                source["values"] = dated_positions(body, REFERENCE)
        except UNREADABLE as error:
            sources[name] = {**source, "status": "unverified_report", "reason": str(error)}
        else:
            sources[name] = {**source, "status": "verified_report"}
    agree = all(row["status"] == "verified_report" for row in sources.values()) and (
        sources["platform"]["values"] == sources["dated_report"]["values"]
    )
    return {"publisher_exports_agree": agree, "sources": sources}


def audit(path, as_of):
    result = {
        "scope": SCOPE,
        "opening_session_et": OPENING.isoformat(),
        "opening_cutoff_utc": CUTOFF.isoformat(),
        "reference_report_date": REFERENCE.isoformat(),
    }
    publication = read_timed_report(path, as_of)
    if publication is None:
        return {**result, "status": "pending" if as_of < CUTOFF else "missing_at_cutoff"}
    raw, available = publication
    evidence = inspect(raw, available)
    if evidence["publisher_exports_agree"]:
        status = "verified_by_cutoff" if available <= CUTOFF else "observed_late"
    else:
        status = "unverified"
    return {
        **result,
        "status": status,
        "available_at_utc": available.isoformat(),
        "response_archive_sha256": sha256(raw).hexdigest(),
        **evidence,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("Only status accepts a past --as-of clock")
    try:
        root = _check(args.root, collection=True)
        path = checked_path(root / ARCHIVE / "prospective" / OPENING.isoformat() / "exports.json")
        if args.mode == "capture" and read_timed_report(path, now) is None:
            if path.exists():
                result = json.loads(path.read_bytes())
            else:
                result = {
                    "scope": SCOPE,
                    "responses": {name: request(url) for name, url in urls().items()},
                }
            inspect(json.dumps(result), now_utc())
            publish_timed_report(path, result)
        print(json.dumps(audit(path, args.as_of or now_utc()), sort_keys=True))
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
