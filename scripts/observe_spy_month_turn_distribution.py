"""Record sponsor responses and their local publication before the SPY month-turn cutoff."""

import argparse
import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from observe_sector_distributions import (
    EASTERN,
    SPY_ARCHIVE,
    fetch_symbol,
    parse_time,
    rows_from_capture,
)
from observe_sector_distributions import (
    audit as distribution_history,
)
from opening_receipt_publication import now_utc, publish_timed_report, read_timed_report
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import write_json

ARCHIVE = Path("data/quarantine/spy-month-turn-distribution-cutoff-v1")
SESSION = date(2026, 12, 30)
EX_DATE = "2026-12-31"
CUTOFF = datetime.combine(SESSION, time(15, 50), EASTERN).astimezone(UTC)
SLOTS = {
    f"preclose-{minute}": CUTOFF - timedelta(minutes=offset)
    for minute, offset in ((45, 5), (48, 2))
}
RESEARCH_SHA256 = "b32035c66f7652129217687fa4b26eb2ce5cc8bfb1a73198a3f9c26b8081d270"


def due_slot(at):
    return next(
        (name for name, start in SLOTS.items() if start <= at < start + timedelta(minutes=1)),
        None,
    )


def paths_for(root, slot):
    if slot not in SLOTS:
        raise ValueError("Unexpected month-turn capture slot")
    day = SESSION.isoformat()
    source = checked_path(root / SPY_ARCHIVE / day / f"month-turn-{slot}" / "SPY.json")
    result = checked_path(root / ARCHIVE / day / f"{slot}.json")
    return source, result


def describe_response(raw, slot, published_at):
    record = json.loads(raw)
    requested, received = (
        parse_time(record[field]) for field in ("requested_at_utc", "observed_at_utc")
    )
    if due_slot(requested) != slot or not requested <= received <= published_at:
        raise ValueError("Sponsor request or receipt falls outside its recorded chronology")
    evidence = {
        "source_receipt_sha256": sha256(raw).hexdigest(),
        "source_body_sha256": record["sha256"],
        "requested_at_utc": requested.isoformat(),
        "http_received_at_utc": received.isoformat(),
        "http_status": record["status_code"],
    }
    try:
        terms = rows_from_capture(record, "SPY")
    except (InvalidOperation, KeyError, TypeError, ValueError):
        return {**evidence, "status": "unverified_response"}
    if terms is None:
        return {**evidence, "status": "http_unavailable"}
    row = terms.get(EX_DATE)
    if row is None:
        return {**evidence, "status": "complete_response_without_declaration"}
    payable, amount = row
    return {
        **evidence,
        "status": "declaration_observed",
        "declaration": {
            "ex_date_et": EX_DATE,
            "payable_date": payable,
            "exact_amount": str(amount),
        },
    }


def envelope(slot, raw, available):
    return {
        "session_et": SESSION.isoformat(),
        "slot": slot,
        "cash_research_sha256": RESEARCH_SHA256,
        **describe_response(raw, slot, available),
    }


def audit(root, as_of):
    attempts = []
    for slot in SLOTS:
        source, result = paths_for(root, slot)
        publication = read_timed_report(result, as_of)
        if publication is None:
            continue
        raw, available = publication
        expected = envelope(slot, source.read_bytes(), available)
        if json.loads(raw) != expected:
            raise ValueError("Published sponsor evidence differs from its archived response")
        attempts.append({**expected, "available_at_utc": available.isoformat()})
    attempts.sort(key=lambda row: parse_time(row["available_at_utc"]))
    on_time = [row for row in attempts if parse_time(row["available_at_utc"]) < CUTOFF]
    usable = [
        row
        for row in on_time
        if row["status"] in ("declaration_observed", "complete_response_without_declaration")
    ]
    selected = usable[-1] if usable else None
    if selected is not None:
        status = selected["status"]
    else:
        status = "pending" if as_of < CUTOFF else "no_usable_publication_before_reference"
    after_reference = []
    if as_of >= CUTOFF:
        history = distribution_history(checked_path(root / SPY_ARCHIVE), as_of, symbols=("SPY",))[
            "versions"
        ]["SPY"].get(EX_DATE, [])
        after_reference = [row for row in history if parse_time(row["observed_at_utc"]) >= CUTOFF]
    return {
        "scope": "spy_month_turn_sponsor_declaration_cutoff",
        "session_et": SESSION.isoformat(),
        "candidate_ex_date_et": EX_DATE,
        "broker_reference_utc": CUTOFF.isoformat(),
        "as_of_utc": as_of.isoformat(),
        "status_at_reference": status,
        "latest_usable_publication_before_reference": selected,
        "attempts_visible_as_of": attempts,
        "later_issuer_versions_by_http_receipt": after_reference,
    }


def capture(root, slot):
    now = now_utc()
    if due_slot(now) != slot:
        return {"status": "outside_capture_minute"}
    source, result = paths_for(root, slot)
    if read_timed_report(result, now) is None:
        if not source.exists():
            source.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            record = fetch_symbol("SPY")
            if due_slot(parse_time(record["requested_at_utc"])) != slot:
                return {"status": "request_started_outside_capture_minute"}
            try:
                write_json(source, record)
            except FileExistsError:
                pass
        publish_timed_report(result, envelope(slot, source.read_bytes(), now_utc()))
    return audit(root, now_utc())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=parse_time)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("--as-of requires status and a current or earlier clock")
    try:
        root = _check(args.root, collection=True)
        if args.mode == "status":
            result = audit(root, args.as_of or now)
        elif slot := due_slot(now):
            result = capture(root, slot)
        else:
            result = {"status": "outside_capture_minute"}
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
