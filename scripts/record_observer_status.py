"""Record the opening and after-close evidence independently of the desktop app."""

import argparse
import json
from contextlib import redirect_stdout
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256 as hash_bytes
from io import StringIO
from pathlib import Path

import check_forward_health as forward
from probe_alpaca_stream import ARCHIVE as STREAM_ARCHIVE
from probe_alpaca_stream import FEED, MINUTE, SYMBOLS, opening_bounds
from probe_iex_quote_freshness import regular_status
from verify_alpaca_stream import read_attempt, safe_read

from buddycore.clock import ReplayClock
from buddycore.contracts import Decision
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256, write_json

ARCHIVE = Path("data/quarantine/observer-status")
OPENING_JOBS = ("iex-opening-probe", "iex-opening-verification")


def trace_abstentions(session, opening, deadline, observations):
    clock = ReplayClock(observations)
    run = f"iex-opening-observation:{session.isoformat()}"
    version = sha256(Path(__file__))
    trace = []
    for label, cutoff in (
        ("first_minute_close", opening + MINUTE),
        ("second_minute_close", opening + 2 * MINUTE),
        ("capture_deadline", deadline),
    ):
        visible = sorted(clock.visible_bars(cutoff), key=lambda bar: (bar.event_time, bar.symbol))
        raw = json.dumps([item.model_dump(mode="json") for item in visible], sort_keys=True)
        present = {(bar.symbol, bar.event_time) for bar in visible}
        missing = [
            {"symbol": symbol, "bar_start_utc": (opening + index * MINUTE).isoformat()}
            for index in range(2)
            for symbol in SYMBOLS
            if opening + (index + 1) * MINUTE <= cutoff
            and (symbol, opening + index * MINUTE) not in present
        ]
        decision = Decision(
            event_time=cutoff,
            available_at=cutoff,
            session_date=session,
            decision_id=f"{run}:{label}",
            as_of=cutoff,
            run_id=run,
            strategy_version="observation-only",
            code_version=version,
            config_version="iex-opening-checkpoints-v1",
            visible_data_cutoff=cutoff,
            visible_data_hash=hash_bytes(raw.encode()).hexdigest(),
            features={},
            hypothesis_id="opening-availability-check",
            proposed_side="none",
            proposed_notional=None,
            proposed_limit=None,
            proposed_expiry=None,
            no_trade_reason="opening_bars_unavailable" if missing else "execution_disabled",
        )
        trace.append(
            {
                "checkpoint": label,
                "decision": decision.model_dump(mode="json"),
                "visible_bar_count": len(visible),
                "missing_at_cutoff": missing,
            }
        )
    return trace


def opening_status(root, session, opening, deadline, now):
    due = opening + timedelta(minutes=10)
    if now < due:
        return {"status": "pending", "due_at_utc": due.isoformat()}
    parent = root / STREAM_ARCHIVE / session.isoformat()
    observations = []
    try:
        if _check(parent, collection=True) != parent:
            raise ValueError("Unexpected symlink at the opening archive")
        attempts = sorted(parent.glob(f"{FEED}-*"))
        if len(attempts) != 1:
            raise ValueError(f"Expected one scoped capture directory, found {len(attempts)}")
        (archive,) = attempts
        check, observations = read_attempt(archive, session, opening, deadline)
        verification_path = archive / "verification.json"
        recorded = json.loads(safe_read(verification_path))
        if recorded != check:
            raise ValueError("Opening verifier receipt disagrees with archived frames")
        result = {**check, "verification": str(verification_path.relative_to(root))}
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        result = {"status": "unverified", "reason": str(error)}
    trusted = observations if result["status"] == "verified" else []
    result["offline_no_trade_trace"] = trace_abstentions(session, opening, deadline, trusted)
    return result


def scheduler_status(root):
    jobs = {}
    for job in (
        *OPENING_JOBS,
        "iex-regular-quote-freshness",
        *forward.JOBS,
        "forward-collection-recovery",
        "forward-bar-gap-retrieval",
    ):
        with redirect_stdout(StringIO()) as diagnostics:
            info = forward.launchd_fields(root, job)
        if info is None:
            jobs[job] = {"state": "unavailable", "detail": diagnostics.getvalue().strip()}
            continue
        _, fields = info
        jobs[job] = {
            "state": fields.get("state"),
            "runs": forward.run_count(fields),
            "last_exit_code": fields.get("last exit code"),
            "last_terminating_signal": fields.get("last terminating signal"),
        }
    return jobs


def collect_status(root, session, now, *, archive_only=False):
    opening, deadline = opening_bounds(session)
    day = session.isoformat()
    close = schedule(day, day).close.iloc[0].to_pydatetime()
    data_due = close + timedelta(minutes=20)
    live_capture = opening_status(root, session, opening, deadline, now)
    with redirect_stdout(StringIO()) as diagnostics:
        sip_status = forward.archive_status(root, now)
    if now >= data_due:
        phase = "after-close"
    elif live_capture["status"] == "pending":
        phase = "before-opening-check"
    else:
        phase = "opening"
    ready = live_capture["status"] in {"verified", "pending"} and all(sip_status.values())
    status = "unverified"
    if ready:
        status = "pending" if live_capture["status"] == "pending" else "verified"
    return {
        "scope": "observation_evidence",
        "session_date_et": day,
        "checked_at_utc": now.isoformat(),
        "phase": phase,
        "opening_iex": live_capture,
        "iex_regular_quote_drill": regular_status(root, session, now),
        "sip_coverage": {
            "target_session_due": now >= data_due,
            "target_session_due_at_utc": data_due.isoformat(),
            "archives": sip_status,
            "details": diagnostics.getvalue().splitlines(),
        },
        "launchd": None if archive_only else scheduler_status(root),
        "status": status,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument("--root", type=Path, default=forward.DEFAULT_ROOT)
    parser.add_argument("--archive-only", action="store_true", help="Skip scheduler status")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private deployment directory does not exist")
        now = datetime.now(UTC)
        report = collect_status(root, args.session, now, archive_only=args.archive_only)
        parent = root / ARCHIVE / args.session.isoformat()
        if _check(parent, collection=True) != parent:
            raise ValueError("Status receipt directory contains a symlink")
        parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        timestamp = now.strftime("%Y%m%dT%H%M%S%fZ")
        path = parent / f"{report['phase']}-{timestamp}.json"
        write_json(path, report)
    except (OSError, ValueError, TypeError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    print(f"Observation status receipt: {path}")
    return int(report["status"] == "unverified")


if __name__ == "__main__":
    raise SystemExit(main())
