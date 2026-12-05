"""Observe the two dated H.4.1 releases for the December 11 XLF opening."""

import argparse
import json
from datetime import UTC, date, datetime, time
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

from check_forward_coverage import DEFAULT_ROOT
from h41_source import board_week, release_url
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

EASTERN = ZoneInfo("America/New_York")
OPENING = date(2026, 12, 11)
LATEST_RELEASE = date(2026, 12, 10)
RELEASES = {"previous": date(2026, 12, 3), "latest": LATEST_RELEASE}
REFERENCE_WEEKS = {"previous": date(2026, 12, 2), "latest": date(2026, 12, 9)}
CUTOFF = datetime.combine(OPENING, time(10), EASTERN).astimezone(UTC)
ARCHIVE = Path("data/quarantine/opening-h41-liquidity-pilot-v1") / OPENING.isoformat()
SLOTS = {
    "before_release": (LATEST_RELEASE, time(16, 26), time(16, 30)),
    "after_release": (LATEST_RELEASE, time(16, 35), time(16, 50)),
    "evening_retry": (LATEST_RELEASE, time(18, 5), time(18, 15)),
    "morning_retry": (OPENING, time(9, 55), time(10)),
    "review": (OPENING, time(10, 8), time(10, 18)),
}
RETRY_SLOTS = {"evening_retry", "morning_retry", "review"}


def due_slot(now):
    eastern = now.astimezone(EASTERN)
    return next(
        (
            slot
            for slot, (day, start, end) in SLOTS.items()
            if eastern.date() == day and start <= eastern.time() < end
        ),
        None,
    )


def preflight_ready(now):
    local = now.astimezone(EASTERN)
    return RELEASES["previous"] < local.date() <= LATEST_RELEASE and local < datetime.combine(
        LATEST_RELEASE, SLOTS["before_release"][1], EASTERN
    )


def slot_roles(slot):
    return ("previous",) if slot == "preflight" else tuple(RELEASES)


def inspect_attempt(raw, slot, available):
    archive = json.loads(raw)
    responses = archive["responses"]
    if (
        archive["slot"] != slot
        or archive["opening_session_et"] != OPENING.isoformat()
        or responses.keys() != set(slot_roles(slot))
    ):
        raise ValueError("H.4.1 archived attempt disagrees with its pilot scope")
    requested = min(stamp(response["requested_at_utc"]) for response in responses.values())
    scheduled = preflight_ready(requested) if slot == "preflight" else due_slot(requested) == slot
    if not scheduled:
        raise ValueError(f"H.4.1 {slot} request starts outside its assigned window")

    documents = {}
    for role, response in responses.items():
        released = RELEASES[role]
        body, received = verify_response(response, release_url(released), available)
        if body is None:
            raise ValueError(f"H.4.1 {role} response arrived after the archive clock")
        base = {
            "release_date_et": released.isoformat(),
            "http_received_at_utc": received.isoformat(),
            "http_status": response["http_status"],
            "body_sha256": response["body_sha256"],
        }
        if response["http_status"] != 200 or response["error"] is not None:
            documents[role] = {**base, "status": "http_unavailable", "error": response["error"]}
            continue
        try:
            reference, values = board_week(body, released)
            if reference != REFERENCE_WEEKS[role]:
                raise ValueError(f"Unexpected H.4.1 reference week {reference}")
        except ValueError as error:
            documents[role] = {**base, "status": "unverified_document", "error": str(error)}
        else:
            documents[role] = {
                **base,
                "status": "verified_document",
                "reference_wednesday": reference.isoformat(),
                "week_average_usd_millions": values,
            }
    return documents


def capture(folder, slot):
    result_path = checked_path(folder / f"{slot}.responses.json")
    marker = checked_path(folder / f"{slot}.committed.json")
    if marker.exists():
        return
    if not result_path.exists():
        publish(
            result_path,
            {
                "opening_session_et": OPENING.isoformat(),
                "slot": slot,
                "responses": {
                    role: request(release_url(RELEASES[role])) for role in slot_roles(slot)
                },
            },
        )
    raw = result_path.read_bytes()
    inspect_attempt(raw, slot, now_utc())
    available = now_utc()
    publish(
        marker,
        {"available_at_utc": available.isoformat(), "responses_sha256": sha256(raw).hexdigest()},
    )


def audit(folder, as_of):
    attempts = []
    for slot in ("preflight", *SLOTS):
        path = checked_path(folder / f"{slot}.committed.json")
        if not path.is_file():
            continue
        marker = json.loads(path.read_bytes())
        available = stamp(marker["available_at_utc"])
        if available > as_of:
            continue
        raw = checked_path(folder / f"{slot}.responses.json").read_bytes()
        if sha256(raw).hexdigest() != marker["responses_sha256"]:
            raise ValueError(f"H.4.1 {slot} archive checksum mismatch")
        attempts.append((available, slot, marker, inspect_attempt(raw, slot, available)))

    selected, visible_attempts = {}, {}
    for available, slot, marker, documents in sorted(attempts):
        evidence = {
            "available_at_utc": available.isoformat(),
            "responses_sha256": marker["responses_sha256"],
        }
        visible_attempts[slot] = {**evidence, "documents": documents}
        for role, document in documents.items():
            if document["status"] == "verified_document":
                selected.setdefault(role, {**evidence, **document, "slot": slot})
    pair_at = (
        max(stamp(row["available_at_utc"]) for row in selected.values())
        if selected.keys() == RELEASES.keys()
        else None
    )
    return {
        "opening_session_et": OPENING.isoformat(),
        "opening_cutoff_utc": CUTOFF.isoformat(),
        "expected_reference_wednesdays": {
            role: day.isoformat() for role, day in REFERENCE_WEEKS.items()
        },
        "first_verified_documents": selected,
        "first_verified_pair_at_utc": pair_at.isoformat() if pair_at else None,
        "expected_pair_visible_by_cutoff": pair_at is not None and pair_at <= CUTOFF,
        "attempts": visible_attempts,
    }


def observe(folder, mode, now):
    slot = ("preflight" if preflight_ready(now) else None) if mode == "preflight" else due_slot(now)
    if slot is None:
        return {"status": "outside_pilot_window", "as_of_utc": now.isoformat()}
    before = audit(folder, now)
    skip = slot in before["attempts"] or (
        slot in RETRY_SLOTS and before["expected_pair_visible_by_cutoff"]
    )
    if not skip:
        started = now_utc()
        in_window = preflight_ready(started) if slot == "preflight" else due_slot(started) == slot
        if not in_window:
            return {"status": "outside_pilot_window", "as_of_utc": started.isoformat()}
        capture(folder, slot)
    return {"slot": slot, "capture_attempted": not skip, "opening": audit(folder, now_utc())}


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
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
