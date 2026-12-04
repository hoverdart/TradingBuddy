"""Check scheduled full-opening IEX evidence without fetching data or running a strategy."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from check_forward_coverage import DEFAULT_ROOT
from opening_decision_trace import trace_opening
from probe_alpaca_stream import FEED, MINUTE, MODEL_MINUTES, opening_archive, opening_bounds
from verify_alpaca_stream import (
    cutoff_outcome,
    cutoff_readiness,
    opening_attempt_receipt,
    read_attempt,
    record_cutoff_readiness,
    safe_read,
)

from buddycore.contracts import Decision, utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256 as file_sha256
from tradingbuddy.data.snapshots import write_json
from tradingbuddy.research.registration import publish

FIRST, LAST = date(2026, 12, 4), date(2026, 12, 10)
VERIFY_OFFSET = timedelta(minutes=33)
STATUS_ARCHIVE = Path("data/quarantine/iex-opening-availability-status")


def checked_path(path):
    if _check(path, collection=True) != path:
        raise ValueError("IEX opening evidence path contains a symlink")
    return path


def verification_status(archive, check, *, recover):
    verification = checked_path(archive / "verification.json")
    readiness = checked_path(archive / "cutoff-readiness.json")
    if not verification.exists() and readiness.exists():
        raise ValueError("Cutoff receipt has no matching verifier receipt")
    missing = tuple(path.name for path in (verification, readiness) if not path.exists())
    if verification.exists():
        original = safe_read(verification)
        if json.loads(original) != check:
            raise ValueError("Verifier receipt disagrees with raw opening evidence")
        if readiness.exists():
            expected, _ = cutoff_readiness(check, sha256(original).hexdigest())
            if json.loads(safe_read(readiness)) != expected:
                raise ValueError("Cutoff receipt disagrees with the verifier receipt")
    if missing and not recover:
        return {"status": "missing", "missing": missing}
    if missing:
        publish(verification, check)
        record_cutoff_readiness(verification, check)
    return {"status": "verified", "recovered_files": missing}


def opening_trace(session, opening, deadline, observations, cutoff, available):
    checkpoints = [("model_input_cutoff", cutoff)]
    if available is not None and available > cutoff:
        before = available - timedelta(microseconds=1)
        if before > cutoff:
            checkpoints.append(("before_complete_grid", before))
        checkpoints.append(("first_complete_grid", available))
    if available is None or deadline > available:
        checkpoints.append(("capture_deadline", deadline))
    return trace_opening(
        session,
        opening,
        observations,
        minutes=MODEL_MINUTES,
        checkpoints=checkpoints,
        run_name="iex-full-opening-observation",
        config_version="iex-full-opening-checkpoints-v1",
    )


def stamp_audit_trace(trace, session, checked_at, *, blocker=None):
    """Expose the reconstructed trace only once the archive audit has run."""
    version = file_sha256(Path(__file__))
    evidence_state = blocker or "verified"
    run = f"iex-full-opening-audit:{session.isoformat()}:{checked_at.isoformat()}:{evidence_state}"
    for row in trace:
        decision = row["decision"]
        decision = Decision.model_validate(
            {
                **decision,
                "available_at": checked_at,
                "decision_id": f"{run}:{row['checkpoint']}",
                "run_id": run,
                "code_version": sha256(
                    f"{version}:{decision['code_version']}".encode()
                ).hexdigest(),
                "config_version": "iex-full-opening-audit-v1",
                "no_trade_reason": blocker or decision["no_trade_reason"],
            }
        )
        row["decision"] = decision.model_dump(mode="json")
    return trace


def session_status(root, session, as_of, *, recover=False, audit_clock=None):
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    cutoff, due = opening + MODEL_MINUTES * MINUTE, opening + VERIFY_OFFSET
    timing = {
        "decision_cutoff_utc": cutoff.isoformat(),
        "capture_deadline_utc": deadline.isoformat(),
        "verification_scheduled_at_utc": due.isoformat(),
    }
    if as_of < due:
        return {**timing, "capture_status": "pending"}

    def recorded_time():
        return max(as_of, utc(audit_clock())) if audit_clock else as_of

    def without_verified_inputs(result):
        status = result["capture_status"]
        if status in {"ready", "late"}:
            blocker = f"opening_verification_{result['verification']['status']}"
        else:
            blocker = f"opening_capture_{status}"
        empty = opening_trace(session, opening, deadline, (), cutoff, None)
        return {
            **result,
            "offline_no_trade_trace": stamp_audit_trace(
                empty, session, recorded_time(), blocker=blocker
            ),
        }

    try:
        parent = checked_path(opening_archive(root, session, MODEL_MINUTES))
        attempts = []
        for archive in sorted(parent.glob(f"{FEED}-*")):
            state, raw = opening_attempt_receipt(checked_path(archive), session, as_of)
            if state != "pending":
                attempts.append((archive, raw))
        if not attempts:
            return without_verified_inputs({**timing, "capture_status": "missing"})
        if len(attempts) != 1:
            return without_verified_inputs(
                {**timing, "capture_status": "ambiguous", "attempt_count": len(attempts)}
            )
        ((archive, raw),) = attempts
        if raw is None:
            return without_verified_inputs({**timing, "capture_status": "unfinished"})
        check, observations = read_attempt(
            archive, session, opening, deadline, minutes=MODEL_MINUTES
        )
        if check["manifest_sha256"] != sha256(raw).hexdigest():
            raise ValueError("Opening manifest changed during the audit")
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        return without_verified_inputs(
            {**timing, "capture_status": "invalid", "capture_error": str(error)}
        )

    readiness_reason, readiness_code = cutoff_outcome(check)
    capture_status = "incomplete"
    available = None
    if check["status"] == "verified":
        if readiness_code == 1:
            capture_status = "cutoff_unverified"
        else:
            available = max(item.available_at for item in observations)
            capture_status = "ready" if readiness_code == 0 else "late"
    try:
        receipts = verification_status(archive, check, recover=recover)
    except (OSError, ValueError, KeyError, TypeError) as error:
        receipts = {"status": "invalid", "error": str(error)}
    result = {
        **timing,
        "capture_status": capture_status,
        "blockers": check["blockers"],
        "recorded_bars": check["record_count"],
        "bars_available_by_symbol": check["model_input_cutoff"]["recorded_bars_by_symbol"],
        "missing_at_cutoff": check["model_input_cutoff"]["missing_at_cutoff"],
        "complete_grid_available_at_utc": available.isoformat() if available is not None else None,
        "milliseconds_after_cutoff": round((available - cutoff).total_seconds() * 1000, 6)
        if available is not None
        else None,
        "maximum_local_receipt_delay_ms": check["maximum_local_receipt_delay_ms"],
        "frames_sha256": check["frames_sha256"],
        "verification": receipts,
    }
    if "live_cutoff_observation" in check:
        result["live_cutoff_observation"] = check["live_cutoff_observation"]
        result["cutoff_gate_reason"] = readiness_reason
    if "first_complete_grid_commit" in check:
        result["first_complete_grid_commit"] = check["first_complete_grid_commit"]
    if quotes := check.get("quote_observations"):
        result["quote_coverage"] = {
            field: value for field, value in quotes.items() if field != "cutoffs"
        }
    if available is None or receipts["status"] != "verified":
        return without_verified_inputs(result)
    result["offline_no_trade_trace"] = stamp_audit_trace(
        opening_trace(session, opening, deadline, observations, cutoff, available),
        session,
        recorded_time(),
    )
    return result


def audit(root, start, end, now, *, recover=False, audit_clock=None):
    root = _check(root, collection=True)
    now = utc(now)
    calendar = schedule(start.isoformat(), end.isoformat())
    if not root.is_dir():
        raise ValueError("IEX opening archive root does not exist")
    if calendar.empty:
        raise ValueError("No regular exchange sessions in the requested range")
    results = {
        day.date().isoformat(): session_status(
            root, day.date(), now, recover=recover, audit_clock=audit_clock
        )
        for day in calendar.index
    }
    counts = Counter(row["capture_status"] for row in results.values())
    abstentions = Counter(
        row["decision"]["no_trade_reason"]
        for item in results.values()
        for row in item.get("offline_no_trade_trace", ())
    )
    incomplete = sum(
        row["capture_status"] not in {"pending", "ready", "late"}
        or row.get("verification", {}).get("status") in {"missing", "invalid"}
        for row in results.values()
    )
    return {
        "scope": "iex_full_opening_receipt_availability",
        "checked_at_utc": now.isoformat(),
        "sessions": results,
        "counts": dict(counts),
        "abstentions_by_reason": dict(abstentions),
        "sessions_requiring_archive_review": incomplete,
    }, (1 if incomplete else 3 if counts["late"] else 0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", type=date.fromisoformat, default=FIRST)
    parser.add_argument("--end", type=date.fromisoformat, default=LAST)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument(
        "--recover-verification",
        action="store_true",
        help="Rebuild missing receipts from intact raw archives",
    )
    parser.add_argument("--write-report", action="store_true", help="Save a new status receipt")
    args = parser.parse_args()
    try:
        report, code = audit(
            args.root,
            args.start,
            args.end,
            datetime.now(UTC),
            recover=args.recover_verification,
            audit_clock=lambda: datetime.now(UTC),
        )
        if args.write_report:
            root = _check(args.root, collection=True)
            folder = checked_path(root / STATUS_ARCHIVE / f"{args.start}--{args.end}")
            folder.mkdir(mode=0o700, parents=True, exist_ok=True)
            destination = checked_path(folder / f"{uuid4().hex}.json")
            write_json(destination, report)
            report["status_receipt"] = str(destination.relative_to(root))
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
