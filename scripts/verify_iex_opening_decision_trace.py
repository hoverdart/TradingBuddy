"""Reconstruct a saved observation-only opening report from its capture archive."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path

import check_iex_opening_availability as reporter
from check_forward_coverage import DEFAULT_ROOT
from check_iex_opening_availability import checked_path, session_status
from opening_report_sources import decision_code_version, reporter_runtime, reporter_sources
from verify_alpaca_stream import parse_utc, safe_read

from buddycore.contracts import Decision
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule

SCOPE = "iex_full_opening_receipt_availability"
TRACE_VERSION = "iex-full-opening-audit-v2"


def decision_clock(trace, checked, now, expected_code_version):
    if not trace:
        return checked
    decisions = [Decision.model_validate(row["decision"]) for row in trace]
    if any(decision.config_version != TRACE_VERSION for decision in decisions):
        raise ValueError("Opening trace was recorded by an unsupported audit version")
    if any(decision.code_version != expected_code_version for decision in decisions):
        raise ValueError("Saved opening decision fingerprint differs from the selected reporter")
    times = {decision.available_at for decision in decisions}
    if len(times) != 1:
        raise ValueError("Opening decisions disagree on their reconstruction time")
    (available,) = times
    if not checked <= available <= now:
        raise ValueError("Opening decision reconstruction time is outside the audit window")
    return available


def evidence_fields(session):
    # Recovery actions describe the original invocation. Verify the resulting receipt state.
    evidence = dict(session)
    verification = session.get("verification")
    if verification is not None:
        evidence["verification"] = {
            key: value for key, value in verification.items() if key != "recovered_files"
        }
    return evidence


def verify_binding(record, field, actual, label):
    if field not in record:
        return False
    saved = record[field]
    if not isinstance(saved, dict):
        raise ValueError(f"Invalid opening reporter {label} binding")
    absent = object()
    differences = sorted(
        name
        for name in actual.keys() | saved.keys()
        if actual.get(name, absent) != saved.get(name, absent)
    )
    if differences:
        raise ValueError(f"Opening reporter {label} mismatch: {', '.join(differences)}")
    return True


def verify_receipt(root, path, *, expected_sha256=None):
    root = _check(root, collection=True)
    raw = safe_read(checked_path(path.expanduser().absolute()))
    fingerprint = sha256(raw).hexdigest()
    if expected_sha256 is not None and fingerprint != expected_sha256:
        raise ValueError("Saved opening receipt does not match the expected SHA-256")
    record = json.loads(raw)
    if record["scope"] != SCOPE:
        raise ValueError("Expected an IEX opening-availability status receipt")
    sources = reporter_sources(Path(reporter.__file__))
    source_bound = verify_binding(record, "reporter_sources", sources, "source")
    runtime_bound = "reporter_runtime" in record and verify_binding(
        record, "reporter_runtime", reporter_runtime(), "runtime"
    )
    expected_code_version = decision_code_version(sources)
    now = datetime.now(UTC)
    checked = parse_utc(record["checked_at_utc"])
    if checked > now:
        raise ValueError("Saved opening report was checked in the future")
    saved = record["sessions"]
    days = sorted(saved)
    if not days:
        raise ValueError("Saved opening report contains no exchange sessions")
    calendar = schedule(days[0], days[-1])
    if list(calendar.index.strftime("%Y-%m-%d")) != days:
        raise ValueError("Saved opening report does not follow the exchange calendar")

    checked_times = {
        day: decision_clock(
            saved[day].get("offline_no_trade_trace", []), checked, now, expected_code_version
        )
        for day in days
    }
    verified = {}
    capture_counts = Counter()
    abstentions = Counter()
    unresolved = 0
    for day in days:
        stored = saved[day]
        trace = stored.get("offline_no_trade_trace", [])
        reconstructed_at = checked_times[day]
        rebuilt = session_status(
            root, date.fromisoformat(day), checked, audit_clock=lambda at=reconstructed_at: at
        )
        observed = evidence_fields(stored)
        reproduced = evidence_fields(json.loads(json.dumps(rebuilt)))
        if observed != reproduced:
            absent = object()
            differences = sorted(
                key
                for key in observed.keys() | reproduced.keys()
                if observed.get(key, absent) != reproduced.get(key, absent)
            )
            raise ValueError(
                f"Saved opening evidence does not reproduce for {day}: {', '.join(differences)}"
            )

        status = rebuilt["capture_status"]
        verification = rebuilt.get("verification", {}).get("status")
        capture_counts[status] += 1
        abstentions.update(row["decision"]["no_trade_reason"] for row in trace)
        unresolved += status not in {"pending", "ready", "late"} or verification in {
            "missing",
            "invalid",
        }
        verified[day] = {
            "capture_status": status,
            "checkpoint_count": len(trace),
            "availability_clocks": sorted({row["availability_clock"] for row in trace}),
        }

    if (
        record["counts"] != dict(capture_counts)
        or record["abstentions_by_reason"] != dict(abstentions)
        or record["sessions_requiring_archive_review"] != unresolved
    ):
        raise ValueError("Saved opening report totals disagree with the reconstructed sessions")
    return {
        "scope": "reconstructed_iex_opening_decision_trace",
        "source_receipt_sha256": fingerprint,
        "source_checked_at_utc": checked.isoformat(),
        "status": "reproduced",
        "decision_checkpoints": sum(item["checkpoint_count"] for item in verified.values()),
        "sessions": verified,
        **({"reporter_source_binding": "verified"} if source_bound else {}),
        **({"reporter_runtime_binding": "verified"} if runtime_bound else {}),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("receipt", type=Path)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--expect-sha256", help="Bind the complete saved receipt before reconstruction"
    )
    args = parser.parse_args()
    try:
        report = verify_receipt(args.root, args.receipt, expected_sha256=args.expect_sha256)
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
