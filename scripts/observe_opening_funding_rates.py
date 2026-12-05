"""Capture and audit NY Fed rate dates for scheduled XLF opening pilots."""

import argparse
import json
import re
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from uuid import uuid4
from zoneinfo import ZoneInfo

from check_forward_coverage import DEFAULT_ROOT
from effr_source import NY_FED, SOFR_NY_FED, current_rows
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

EASTERN = ZoneInfo("America/New_York")
SLOTS = {
    "early": (time(9, 40), time(9, 57)),
    "near_cutoff": (time(9, 57), time(10)),
    "review": (time(10, 8), time(10, 18)),
}


@dataclass(frozen=True)
class Pilot:
    session: date
    expected: date

    @property
    def archive(self):
        return Path("data/quarantine/opening-funding-rates-pilot-v1") / self.session.isoformat()

    @property
    def cutoff(self):
        return datetime.combine(self.session, time(10), EASTERN).astimezone(UTC)

    @property
    def start(self):
        return self.expected - timedelta(days=14)

    @property
    def urls(self):
        query = urlencode({"startDate": self.start, "endDate": self.expected, "type": "rate"})
        return {"SOFR": f"{SOFR_NY_FED}?{query}", "EFFR": f"{NY_FED}?{query}"}


DEFAULT = Pilot(date(2026, 12, 7), date(2026, 12, 4))
JOINT = Pilot(date(2026, 12, 9), date(2026, 12, 8))
PILOTS = {pilot.session: pilot for pilot in (DEFAULT, JOINT)}


def due_slot(now, pilot=DEFAULT):
    eastern = now.astimezone(EASTERN)
    if eastern.date() == pilot.session:
        return next(
            (slot for slot, (start, end) in SLOTS.items() if start <= eastern.time() < end), None
        )
    return None


def marker_path(folder, slot):
    return checked_path(folder / f"{slot}.committed.json")


def raw_path(folder, attempt_id):
    if not re.fullmatch(r"[0-9a-f]{32}", attempt_id):
        raise ValueError("Invalid funding-rate attempt identifier")
    return checked_path(folder / f"{attempt_id}.responses.json")


def capture(folder, slot, pilot=DEFAULT):
    responses = {name: request(url) for name, url in pilot.urls.items()}
    raw = {"opening_session_et": pilot.session.isoformat(), "slot": slot, "responses": responses}
    attempt_id = uuid4().hex
    path = raw_path(folder, attempt_id)
    publish(path, raw)
    digest = sha256(path.read_bytes()).hexdigest()
    publish(
        marker_path(folder, slot),
        {
            "available_at_utc": now_utc().isoformat(),
            "responses_sha256": digest,
            "attempt_id": attempt_id,
        },
    )


def read_attempt(folder, slot, marker, available, pilot):
    raw = raw_path(folder, marker["attempt_id"]).read_bytes()
    if sha256(raw).hexdigest() != marker["responses_sha256"]:
        raise ValueError("Funding-rate response archive checksum mismatch")
    attempt = json.loads(raw)
    responses = attempt["responses"]
    urls = pilot.urls
    if (
        attempt["opening_session_et"] != pilot.session.isoformat()
        or attempt["slot"] != slot
        or set(responses) != set(urls)
        or due_slot(
            min(stamp(response["requested_at_utc"]) for response in responses.values()), pilot
        )
        != slot
    ):
        raise ValueError(
            "Funding-rate response archive has the wrong session, request slot, or sources"
        )

    observed, errors = {}, {}
    for name, url in urls.items():
        response = responses[name]
        body, received = verify_response(response, url, available)
        if body is None:
            raise ValueError("Funding-rate HTTP receipt arrived after its archive clock")
        if response["http_status"] != 200 or response["error"] is not None:
            errors[name] = response["error"] or f"HTTP {response['http_status']}"
            continue
        try:
            rows = current_rows(body, pilot.start, pilot.expected, rate_type=name, allow_empty=True)
        except (InvalidOperation, KeyError, TypeError, ValueError) as error:
            errors[name] = str(error)
            continue
        effective = max(rows, default=None)
        observed[name] = {
            "effective_date": effective.isoformat() if effective else None,
            "revision_indicator": rows[effective][1] if effective else None,
            "received_at_utc": received.isoformat(),
            "available_at_utc": available.isoformat(),
            "body_sha256": response["body_sha256"],
            "responses_sha256": marker["responses_sha256"],
        }
    return observed, errors


def matching_date(sources):
    sofr = sources.get("SOFR", {}).get("effective_date")
    return sofr if sofr == sources.get("EFFR", {}).get("effective_date") else None


def audit(folder, as_of, pilot=DEFAULT):
    cutoff = pilot.cutoff
    expected = pilot.expected.isoformat()
    markers = []
    for slot in SLOTS:
        path = marker_path(folder, slot)
        if path.exists():
            marker = json.loads(path.read_bytes())
            available = stamp(marker["available_at_utc"])
            if available <= as_of:
                markers.append((available, slot, marker))

    markers.sort()
    latest, by_cutoff, errors = {}, {}, {}
    first_timely_pair, first_late_pair = None, None
    for available, slot, marker in markers:
        observed, failed = read_attempt(folder, slot, marker, available, pilot)
        latest.update(observed)
        if available <= cutoff:
            by_cutoff.update(observed)
            if first_timely_pair is None and matching_date(by_cutoff) == expected:
                first_timely_pair = available.isoformat()
        elif first_late_pair is None and matching_date(latest) == expected:
            first_late_pair = available.isoformat()
        if failed:
            errors[slot] = failed

    matched = matching_date(by_cutoff)
    ready = matched == expected
    return {
        "opening_session_et": pilot.session.isoformat(),
        "expected_effective_date": expected,
        "as_of_utc": as_of.isoformat(),
        "opening_cutoff_utc": cutoff.isoformat(),
        "cutoff_elapsed": as_of >= cutoff,
        "slots_visible": [slot for _, slot, _ in markers],
        "sources_visible_by_cutoff": by_cutoff,
        "matching_effective_date_by_cutoff": matched,
        "expected_pair_visible_by_cutoff": ready,
        "first_timely_pair_at_utc": first_timely_pair,
        "expected_pair_available_at_utc": max(
            stamp(row["available_at_utc"]) for row in by_cutoff.values()
        ).isoformat()
        if ready
        else None,
        "first_late_pair_at_utc": first_late_pair if not ready else None,
        "latest_sources_as_of": latest,
        "failed_sources_by_slot": errors,
    }


def run_due(folder, now, pilot=DEFAULT):
    slot = due_slot(now, pilot)
    if slot is None:
        return {"status": "outside_pilot_window", "as_of_utc": now.isoformat()}
    before = audit(folder, now, pilot)
    skip = slot in before["slots_visible"] or (
        slot == "review" and before["expected_pair_visible_by_cutoff"]
    )
    should_capture = not skip and due_slot(now_utc(), pilot) == slot
    if should_capture:
        capture(folder, slot, pilot)
    return {
        "slot": slot,
        "capture_attempted": should_capture,
        "opening_audit": audit(folder, now_utc(), pilot),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run-due", "status"))
    parser.add_argument(
        "--session", type=date.fromisoformat, choices=tuple(PILOTS), default=DEFAULT.session
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode == "run-due" or args.as_of > now):
        parser.error("--as-of applies only to current or earlier status clocks")
    try:
        pilot = PILOTS[args.session]
        folder = checked_path(_check(args.root, collection=True) / pilot.archive)
        result = (
            run_due(folder, now, pilot)
            if args.mode == "run-due"
            else audit(folder, args.as_of or now, pilot)
        )
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return int(
        result.get("capture_attempted", False)
        and result["slot"] in result["opening_audit"]["failed_sources_by_slot"]
    )


if __name__ == "__main__":
    raise SystemExit(main())
