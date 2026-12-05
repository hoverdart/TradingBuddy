"""Verify the latest and dated New York Fed settlement-fails exports at the opening."""

import argparse
import json
from datetime import UTC, date, datetime, time
from hashlib import sha256
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from dealer_fails_source import API, EASTERN, SERIES, SERIES_BREAK, nominal_release
from opening_receipt_publication import publish_timed_report, read_timed_report
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check

BASELINE = date(2026, 12, 7)
OPENING = date(2026, 12, 11)
REFERENCES = {BASELINE: date(2026, 11, 25), OPENING: date(2026, 12, 2)}
ARCHIVE = Path("data/quarantine/opening-dealer-fails-v1/prospective")
BASELINE_AT = datetime(2026, 12, 5, 13, 12, 56, 534202, tzinfo=UTC)
BASELINE_SHA256 = "4471ecfae7f0a13ad6ffbf441ebfacad915a0d7cc1aad0d8c9b68e952a24812f"
STAMP = "%Y%m%dT%H%M%S%fZ"
RELEASE_DAY = nominal_release(REFERENCES[OPENING]).astimezone(EASTERN).date()
SLOTS = {
    "before_release": (RELEASE_DAY, time(16, 10), time(16, 15)),
    "after_release": (RELEASE_DAY, time(16, 20), time(16, 30)),
    "evening": (RELEASE_DAY, time(18, 5), time(18, 15)),
    "before_cutoff": (OPENING, time(9, 55), time(10)),
    "after_cutoff": (OPENING, time(10, 5), time(10, 15)),
}
UNREADABLE = (OSError, KeyError, TypeError, ValueError, OverflowError)


def urls(reference):
    return {
        "latest_export": f"{API}/latest/{SERIES_BREAK}.json",
        "dated_export": f"{API}/get/asof/{reference}.json",
    }


def cutoff_for(session):
    return datetime.combine(session, time(10), EASTERN).astimezone(UTC)


def due_slot(now):
    local = now.astimezone(EASTERN)
    return next(
        (
            slot
            for slot, (day, start, end) in SLOTS.items()
            if local.date() == day and start <= local.time() < end
        ),
        None,
    )


def export_fields(body, reference):
    labels = {series: label for label, series in SERIES.items()}
    fields = {}
    weeks = set()
    for row in json.loads(body)["pd"]["timeseries"]:
        if row["keyid"] not in labels:
            continue
        day = date.fromisoformat(row["asofdate"])
        if day.weekday() != 2:
            raise ValueError("Expected a Wednesday settlement-fails reference")
        weeks.add(day)
        if day != reference:
            continue
        label = labels[row["keyid"]]
        value = row["value"]
        if (
            label in fields
            or (type(value) not in (str, int))
            or not str(value).lstrip("-").isdigit()
        ):
            raise ValueError(f"Invalid or duplicate settlement-fails field {label}")
        fields[label] = int(value)
        if label.endswith("_level") and fields[label] < 0:
            raise ValueError(f"Negative settlement-fails field {label}")
    return fields, weeks


def inspect_exports(responses, reference, available):
    endpoints = urls(reference)
    if responses.keys() != endpoints.keys():
        raise ValueError("Settlement-fails attempt must contain both publisher exports")
    exports = {}
    for role, url in endpoints.items():
        response = responses[role]
        body, received = verify_response(response, url, available)
        if body is None:
            raise ValueError("Settlement-fails response arrived after its publication")
        evidence = {
            "http_received_at_utc": received.isoformat(),
            "http_status": response["http_status"],
            "body_sha256": response["body_sha256"],
        }
        if response["http_status"] != 200 or response["error"] is not None:
            exports[role] = {**evidence, "status": "http_unavailable", "error": response["error"]}
            continue
        try:
            fields, weeks = export_fields(body, reference)
        except UNREADABLE as error:
            exports[role] = {**evidence, "status": "unverified_export", "reason": str(error)}
            continue
        evidence["target_series_reference_weeks"] = [day.isoformat() for day in sorted(weeks)]
        if weeks != {reference} or fields.keys() != SERIES.keys():
            exports[role] = {**evidence, "status": "expected_week_unverified"}
        else:
            exports[role] = {**evidence, "status": "verified", "fields": fields}
    agreed = all(row["status"] == "verified" for row in exports.values()) and (
        exports["latest_export"]["fields"] == exports["dated_export"]["fields"]
    )
    return {"exports": exports, "publisher_export_values_agree": agreed}


def baseline_attempt(folder, as_of):
    if as_of < BASELINE_AT:
        return None
    path = checked_path(folder / f"check-{BASELINE_AT:{STAMP}}.json")
    if not path.exists():
        return None
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != BASELINE_SHA256:
        raise ValueError("Settlement-fails baseline checksum mismatch")
    report = json.loads(raw)
    reference = REFERENCES[BASELINE]
    if (
        report["scope"] != "nominal_treasury_dealer_settlement_fails_prospective"
        or report["opening_session_et"] != BASELINE.isoformat()
        or stamp(report["opening_cutoff_utc"]) != cutoff_for(BASELINE)
        or stamp(report["verified_available_at_utc"]) != BASELINE_AT
        or report["reference_wednesday"] != reference.isoformat()
    ):
        raise ValueError("Settlement-fails baseline disagrees with its observation scope")
    responses = {}
    for role in urls(reference):
        receipt = report["response_receipts"][role]
        received = stamp(receipt["received_at_utc"])
        name = f"{role}-{received:{STAMP}}.json"
        if receipt["archived_response"] != name:
            raise ValueError("Settlement-fails baseline names the wrong HTTP receipt")
        archived = checked_path(folder / name).read_bytes()
        if sha256(archived).hexdigest() != receipt["sha256"]:
            raise ValueError("Settlement-fails baseline HTTP receipt checksum mismatch")
        responses[role] = json.loads(archived)
        if stamp(responses[role]["received_at_utc"]) != received:
            raise ValueError("Settlement-fails baseline HTTP receipt clock mismatch")
    replay = inspect_exports(responses, reference, BASELINE_AT)
    if not (replay["publisher_export_values_agree"] and report["publisher_export_values_agree"]):
        raise ValueError("Settlement-fails baseline exports do not reproduce")
    return {
        "available_at_utc": BASELINE_AT.isoformat(),
        "archive_sha256": BASELINE_SHA256,
        **replay,
    }


def inspect_attempt(raw, slot, available):
    attempt = json.loads(raw)
    responses = attempt["responses"]
    if attempt["slot"] != slot or attempt["opening_session_et"] != OPENING.isoformat():
        raise ValueError("Settlement-fails archive disagrees with its observation scope")
    started = min(stamp(row["requested_at_utc"]) for row in responses.values())
    if due_slot(started) != slot:
        raise ValueError("Settlement-fails request started outside its assigned window")
    return inspect_exports(responses, REFERENCES[OPENING], available)


def audit(root, session, as_of):
    folder = checked_path(root / ARCHIVE / session.isoformat())
    cutoff = cutoff_for(session)
    reference = REFERENCES[session]
    attempts = {}
    if session == BASELINE:
        if baseline := baseline_attempt(folder, as_of):
            attempts["baseline"] = baseline
    else:
        for slot in SLOTS:
            publication = read_timed_report(checked_path(folder / f"{slot}.json"), as_of)
            if publication is not None:
                raw, available = publication
                attempts[slot] = {
                    "available_at_utc": available.isoformat(),
                    "archive_sha256": sha256(raw).hexdigest(),
                    **inspect_attempt(raw, slot, available),
                }
    first = min(
        (
            stamp(row["available_at_utc"])
            for row in attempts.values()
            if row["publisher_export_values_agree"]
        ),
        default=None,
    )
    return {
        "opening_session_et": session.isoformat(),
        "opening_cutoff_utc": cutoff.isoformat(),
        "expected_reference_wednesday": reference.isoformat(),
        "nominal_release_at_utc": nominal_release(reference).isoformat(),
        "first_verified_pair_at_utc": first.isoformat() if first is not None else None,
        "pair_available_by_cutoff": first is not None and first <= cutoff,
        "attempts": attempts,
    }


def run_due(root, now):
    slot = due_slot(now)
    if slot is None:
        return {"status": "outside_pilot_window"}
    folder = checked_path(root / ARCHIVE / OPENING.isoformat())
    path = checked_path(folder / f"{slot}.json")
    if read_timed_report(path, now) is None:
        if path.exists():
            result = json.loads(path.read_bytes())
        else:
            if due_slot(now_utc()) != slot:
                return {"status": "outside_pilot_window"}
            result = {
                "opening_session_et": OPENING.isoformat(),
                "slot": slot,
                "responses": {
                    role: request(url) for role, url in urls(REFERENCES[OPENING]).items()
                },
            }
        inspect_attempt(json.dumps(result), slot, now_utc())
        publish_timed_report(path, result)
    return audit(root, OPENING, now_utc())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("status", "run-due"))
    parser.add_argument("--session", type=date.fromisoformat, choices=REFERENCES)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    if args.mode == "run-due" and (args.session is not None or args.as_of is not None):
        parser.error("Scheduled collection uses the pilot session and current clock")
    now = now_utc()
    if args.as_of is not None and args.as_of > now:
        parser.error("The read clock cannot be in the future")
    try:
        root = _check(args.root, collection=True)
        result = (
            run_due(root, now)
            if args.mode == "run-due"
            else audit(root, args.session or OPENING, args.as_of or now)
        )
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
