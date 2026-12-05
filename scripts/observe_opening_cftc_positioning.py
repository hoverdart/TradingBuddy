"""Observe both CFTC formats of the December 1 E-mini positioning report."""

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
EASTERN = ZoneInfo("America/New_York")
CUTOFF = datetime.combine(OPENING, time(10), EASTERN).astimezone(UTC)
SLOTS = {"before_cutoff": (time(9, 55), time(10)), "after_cutoff": (time(10, 5), time(10, 15))}
SCOPE = "cftc_eminisp_futures_only_opening_check"
UNREADABLE = (KeyError, OSError, TypeError, ValueError, OverflowError)


def due_slot(now):
    local = now.astimezone(EASTERN)
    if local.date() != OPENING:
        return None
    return next((slot for slot, (start, end) in SLOTS.items() if start <= local.time() < end), None)


def baseline_path(root):
    return checked_path(root / ARCHIVE / "prospective" / OPENING.isoformat() / "exports.json")


def urls():
    return {
        "platform": f"{API}?{urlencode(report_query(REFERENCE, REFERENCE))}",
        "dated_report": dated_url(REFERENCE),
    }


def inspect(raw, available, slot=None):
    envelope = json.loads(raw)
    responses = envelope["responses"]
    endpoints = urls()
    if (
        envelope["scope"] != SCOPE
        or responses.keys() != endpoints.keys()
        or envelope.get("slot") != slot
    ):
        raise ValueError("CFTC receipt does not match the prospective report scope")
    if slot is not None:
        started = min(stamp(response["requested_at_utc"]) for response in responses.values())
        if due_slot(started) != slot:
            raise ValueError("CFTC comparison started outside its opening observation window")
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
    attempts = []
    paths = {"baseline": path, **{slot: path.with_name(f"{slot}.json") for slot in SLOTS}}
    for label, receipt in paths.items():
        publication = read_timed_report(receipt, as_of)
        if publication is not None:
            raw, available = publication
            evidence = inspect(raw, available, None if label == "baseline" else label)
            attempts.append(
                (
                    available,
                    label,
                    {
                        "available_at_utc": available.isoformat(),
                        "response_archive_sha256": sha256(raw).hexdigest(),
                        **evidence,
                    },
                )
            )
    attempts.sort()
    selected, conflict, late = select_comparison(attempts)
    if selected is not None:
        status, chosen = "verified_by_cutoff", selected
    elif conflict is not None:
        status, chosen = "unverified", conflict
    elif late is not None:
        status, chosen = "observed_late", late
    elif attempts:
        status, chosen = "unverified", attempts[-1][1:]
    else:
        status, chosen = ("pending" if as_of < CUTOFF else "missing_at_cutoff"), None
    return {
        **result,
        "status": status,
        **(chosen[1] if chosen is not None else {}),
        "comparison": chosen[0] if chosen is not None else None,
        "attempts": {label: evidence for _, label, evidence in attempts},
    }


def select_comparison(attempts):
    selected = last_conflict = late = last_values = None
    for available, label, evidence in attempts:
        values = [
            row["values"]
            for row in evidence["sources"].values()
            if row["status"] == "verified_report"
        ]
        if available > CUTOFF:
            if evidence["publisher_exports_agree"] and late is None:
                late = (label, evidence)
        elif evidence["publisher_exports_agree"]:
            selected, last_values = (label, evidence), values[0]
            last_conflict = None
        elif len(values) == 2 or (values and last_values is not None and values[0] != last_values):
            selected = None
            last_conflict = (label, evidence)
    return selected, last_conflict, late


def capture(path, now, slot=None):
    if read_timed_report(path, now) is not None:
        return
    if path.exists():
        result = json.loads(path.read_bytes())
    else:
        result = {
            "scope": SCOPE,
            **({"slot": slot} if slot is not None else {}),
            "responses": {name: request(url) for name, url in urls().items()},
        }
    inspect(json.dumps(result), now_utc(), slot)
    publish_timed_report(path, result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "status", "run-due"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("Only status accepts a past --as-of clock")
    try:
        root = _check(args.root, collection=True)
        path = baseline_path(root)
        if args.mode == "run-due":
            slot = due_slot(now)
            if slot is None or due_slot(now_utc()) != slot:
                print(json.dumps({"status": "outside_pilot_window"}))
                return
            capture(checked_path(path.with_name(f"{slot}.json")), now, slot)
        elif args.mode == "capture":
            capture(path, now)
        print(json.dumps(audit(path, args.as_of or now_utc()), sort_keys=True))
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
