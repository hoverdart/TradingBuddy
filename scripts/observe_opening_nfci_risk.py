"""Observe the Chicago Fed NFCI risk release and ALFRED receipt on December 9, 2026."""

import argparse
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from alfred_vintage_source import vintage_observations, vintage_request
from check_forward_coverage import DEFAULT_ROOT
from nfci_release_source import publisher_responses, publisher_rows
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

OPENING = date(2026, 12, 9)
EXPECTED = date(2026, 12, 4)
START = date(2026, 11, 20)
PREFLIGHT_START = date(2026, 12, 2)
EASTERN = ZoneInfo("America/New_York")
RELEASE = datetime.combine(OPENING, time(8, 30), EASTERN).astimezone(UTC)
CUTOFF = datetime.combine(OPENING, time(10), EASTERN).astimezone(UTC)
ALFRED = "https://alfred.stlouisfed.org/graph/alfredgraph.csv"
SERIES = "NFCIRISK"
ARCHIVE = Path("data/quarantine/opening-nfci-risk-observations-v1") / OPENING.isoformat()
SOURCES = ("chicago_fed", "alfred")
SLOTS = {
    "before_release": (time(8, 24), time(8, 30)),
    "after_release": (time(8, 38), time(9, 52)),
    "before_cutoff": (time(9, 52), time(10)),
    "review": (time(10, 14), time(10, 25)),
}


def alfred_url(day):
    return f"{ALFRED}?{urlencode(vintage_request(SERIES, (day,), START, EXPECTED))}"


def due_slot(now):
    local = now.astimezone(EASTERN)
    if local.date() == OPENING:
        return next(
            (slot for slot, (begin, end) in SLOTS.items() if begin <= local.time() < end), None
        )
    return None


def slot_matches(slot, now):
    if slot == "preflight":
        return PREFLIGHT_START <= now.astimezone(EASTERN).date() < OPENING
    return due_slot(now) == slot


def inspect(evidence, available, source):
    started = stamp(evidence["started_at_utc"])
    if started > available:
        raise ValueError("NFCI attempt started after its archive clock")
    if evidence["error"] is not None:
        return {"status": "unverified", "reason": evidence["error"]}, None
    payload = evidence["responses"]
    try:
        if source == "chicago_fed":
            values = publisher_rows(
                payload["prefix"], payload["suffix"], available, START, EXPECTED
            )
            metadata = {
                "publisher_last_modified_http": payload["suffix"]["headers"].get("Last-Modified")
            }
        else:
            day = started.astimezone(EASTERN).date()
            response = payload["csv"]
            body, received = verify_response(response, alfred_url(day), available)
            if body is None or response["http_status"] != 200 or response["error"] is not None:
                raise ValueError(
                    f"ALFRED response unavailable: {response['error'] or response['http_status']}"
                )
            values = vintage_observations(body, SERIES, (day,), START, EXPECTED)[day]
            if any(week.weekday() != 4 for week in values):
                raise ValueError("ALFRED NFCI risk observations must be dated Friday")
            metadata = {
                "vintage_date": day.isoformat(),
                "http_received_at_utc": received.isoformat(),
            }
    except (InvalidOperation, KeyError, TypeError, ValueError) as error:
        return {"status": "unverified", "reason": str(error)}, None
    latest = max(values, default=None)
    return {
        "status": "expected_week_present" if EXPECTED in values else "expected_week_missing",
        "latest_reference_friday": latest.isoformat() if latest else None,
        **metadata,
    }, values.get(EXPECTED)


def capture(folder, slot, source):
    raw_path = checked_path(folder / f"{slot}-{source}.responses.json")
    marker_path = checked_path(folder / f"{slot}-{source}.committed.json")
    if marker_path.exists():
        return
    if not raw_path.exists():
        started = now_utc()
        day = started.astimezone(EASTERN).date()
        if not slot_matches(slot, started):
            return
        responses, error = {}, None
        try:
            responses = (
                publisher_responses()
                if source == "chicago_fed"
                else {"csv": request(alfred_url(day))}
            )
        except (OSError, KeyError, TypeError, ValueError) as failure:
            error = str(failure)
        publish(
            raw_path,
            {
                "source": source,
                "slot": slot,
                "started_at_utc": started.isoformat(),
                "responses": responses,
                "error": error,
            },
        )
    raw = raw_path.read_bytes()
    evidence = json.loads(raw)
    result, _ = inspect(evidence, now_utc(), source)
    digest = sha256(raw).hexdigest()
    publish(
        marker_path,
        {"available_at_utc": now_utc().isoformat(), "responses_sha256": digest, "result": result},
    )


def source_audit(folder, source, as_of):
    attempts, observations = {}, []
    for slot in ("preflight", *SLOTS):
        marker_path = checked_path(folder / f"{slot}-{source}.committed.json")
        if not marker_path.exists():
            continue
        marker = json.loads(marker_path.read_bytes())
        available = stamp(marker["available_at_utc"])
        if available > as_of:
            continue
        raw = checked_path(folder / f"{slot}-{source}.responses.json").read_bytes()
        if sha256(raw).hexdigest() != marker["responses_sha256"]:
            raise ValueError(f"NFCI {slot} {source} archive checksum mismatch")
        evidence = json.loads(raw)
        started = stamp(evidence["started_at_utc"])
        if (
            evidence["source"] != source
            or evidence["slot"] != slot
            or not slot_matches(slot, started)
        ):
            raise ValueError("NFCI archived request does not belong to its source or slot")
        result, level = inspect(evidence, available, source)
        if marker["result"] != result:
            raise ValueError(f"NFCI {slot} {source} archived verification changed")
        attempts[slot] = {
            "available_at_utc": available.isoformat(),
            "responses_sha256": marker["responses_sha256"],
            **result,
        }
        if level is not None:
            observations.append((available, level))

    first = min(observations, default=None, key=lambda item: item[0])
    return {
        "expected_week_visible_by_cutoff": first is not None and first[0] <= CUTOFF,
        "first_expected_week_at_utc": first[0].isoformat() if first else None,
        "attempts": attempts,
    }, first


def audit(folder, as_of):
    chicago, first_chicago = source_audit(folder, "chicago_fed", as_of)
    alfred, first_alfred = source_audit(folder, "alfred", as_of)
    return {
        "opening_session_et": OPENING.isoformat(),
        "expected_reference_friday": EXPECTED.isoformat(),
        "nominal_release_at_utc": RELEASE.isoformat(),
        "opening_cutoff_utc": CUTOFF.isoformat(),
        "as_of_utc": as_of.isoformat(),
        "cutoff_elapsed": as_of >= CUTOFF,
        "sources": {"chicago_fed": chicago, "alfred": alfred},
        "first_observed_values_agree": first_chicago[1] == first_alfred[1]
        if first_chicago is not None and first_alfred is not None
        else None,
    }


def observe(folder, mode, now):
    slot = "preflight" if mode == "preflight" else due_slot(now)
    if slot is None or not slot_matches(slot, now):
        return {"status": "outside_pilot_window", "as_of_utc": now.isoformat()}
    before = audit(folder, now)
    names = [
        name
        for name in SOURCES
        if slot not in before["sources"][name]["attempts"]
        and not (slot == "review" and before["sources"][name]["expected_week_visible_by_cutoff"])
    ]
    with ThreadPoolExecutor(max_workers=len(SOURCES)) as executor:
        list(executor.map(lambda name: capture(folder, slot, name), names))
    return {"slot": slot, "opening": audit(folder, now_utc())}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("--as-of applies only to current or earlier status clocks")
    try:
        folder = checked_path(_check(args.root, collection=True) / ARCHIVE)
        result = (
            audit(folder, args.as_of or now)
            if args.mode == "status"
            else observe(folder, args.mode, now)
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return int(
        any(
            source["attempts"].get(result.get("slot"), {}).get("status") == "unverified"
            for source in result.get("opening", {}).get("sources", {}).values()
        )
    )


if __name__ == "__main__":
    raise SystemExit(main())
