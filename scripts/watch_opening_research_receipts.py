"""Check that the scheduled opening research report started and published locally."""

import argparse
import json
import subprocess
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from zoneinfo import ZoneInfo

import check_opening_research_receipts as opening
from opening_operator_delivery import (
    EXPORT_ARCHIVE,
    make_export,
    operator_time,
    push_export,
    verified_export,
)
from opening_receipt_publication import publish_timed_report, read_timed_report
from public_http_receipt import stamp

from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-research-operator-checks")
EASTERN = ZoneInfo("America/New_York")
UNREADABLE = (OSError, KeyError, TypeError, ValueError, RuntimeError)
REQUIRED = (
    "c1_delayed_sip_reference",
    "c2_iex_opening_quotes",
    "c2_iex_historical_quotes",
    "c2_iex_quote_connections",
)
EXTENDED = (
    "c1_delayed_sip_candles",
    "c1_delayed_sip_historical_bars",
    opening.H1_SECTION,
    opening.H1_VISIBILITY_SECTION,
)
REVIEWED_STATUSES = {
    opening.H1_SECTION: {"reproduced", "abstention_reproduced"},
    opening.H1_VISIBILITY_SECTION: {"verified_on_time"},
}
LATE_STATUSES = {"late", "verified_published_late"}


def scheduled_start(session):
    market_open, _ = opening.opening_bounds(session)
    return market_open + timedelta(minutes=83 if session == opening.EXTENDED_SESSION else 75)


def visible_attempt(root, session, scheduled, as_of):
    directory = opening.checked_path(root / opening.ATTEMPT_ARCHIVE / session.isoformat())
    candidates = []
    for attempt in directory.glob("*"):
        try:
            started = datetime.strptime(attempt.name, opening.STAMP).replace(tzinfo=UTC)
        except ValueError:
            continue
        if (
            started.strftime(opening.STAMP) == attempt.name
            and scheduled <= started <= as_of
            and started.astimezone(EASTERN).date() == session
        ):
            candidates.append((started, attempt))
    for started, attempt in sorted(candidates):
        publication = read_timed_report(attempt / "started.json", as_of)
        if publication is None:
            continue
        raw, available = publication
        if available < started or json.loads(raw) != {
            "scope": opening.ATTEMPT_START,
            "session_date_et": session.isoformat(),
            "checked_at_utc": started.isoformat(),
        }:
            raise ValueError("Opening report start receipt disagrees with the scheduled attempt")
        return attempt, started, available, sha256(raw).hexdigest()
    return None


def completed_attempt(
    root, session, as_of, attempt, started, started_available, started_digest, *, require_h1_readout
):
    publication = read_timed_report(attempt / "completed.json", as_of)
    if publication is None:
        return None
    raw, available = publication
    receipt = json.loads(raw)
    filename = receipt["report_filename"]
    report_clock = datetime.strptime(filename, f"{opening.STAMP}.json").replace(tzinfo=UTC)
    if (
        receipt["scope"] != opening.ATTEMPT_COMPLETE
        or receipt["started_sha256"] != started_digest
        or report_clock.strftime(f"{opening.STAMP}.json") != filename
        or not started_available <= report_clock <= available
    ):
        raise ValueError("Opening report completion receipt disagrees with its start")
    path = root / opening.STATUS_ARCHIVE / filename
    saved, metadata = opening.read_saved_report(path, as_of, opening.SESSIONS)
    if (
        tuple(saved) != (session,)
        or stamp(metadata["checked_at_utc"]) != started
        or stamp(metadata["available_at_utc"]) != report_clock
        or metadata["receipt_sha256"] != receipt["report_sha256"]
        or receipt["exit_code"] != opening.report_exit({"sessions": list(saved.values())})
    ):
        raise ValueError("Opening report disagrees with its linked completion receipt")
    scopes = ["include_quote_connections"]
    required = REQUIRED
    if session == opening.EXTENDED_SESSION:
        scopes += [
            "include_wick_inputs",
            "include_h1_reconciliation",
            "include_h1_inputs",
            "include_h1_quote_handoff",
            "include_h1_quote_visibility",
        ]
        required += EXTENDED
        if require_h1_readout:
            scopes.append("include_h1_readout")
        if metadata.get("include_h1_readout"):
            required += (opening.H1_READOUT_SECTION,)
    if not all(metadata.get(scope) is True for scope in scopes):
        raise ValueError("Opening report omitted a scheduled scope")
    opening.replay_saved_report(saved, metadata, root)
    sections = {name: saved[session][name]["status"] for name in required}
    return {
        "completion_available_at_utc": available.isoformat(),
        "completion_sha256": sha256(raw).hexdigest(),
        "report_available_at_utc": report_clock.isoformat(),
        "report_sha256": receipt["report_sha256"],
        "report_exit_code": receipt["exit_code"],
        "sections": sections,
        **(
            {"h1_cutoff_readout": saved[session][opening.H1_READOUT_SECTION]}
            if opening.H1_READOUT_SECTION in required
            else {}
        ),
    }


def operator_check(root, session, as_of, *, require_h1_readout=False):
    scheduled = scheduled_start(session)
    operator_deadline = operator_time(session)
    report = {
        "scope": "opening_research_operator_check_v1",
        "session_date_et": session.isoformat(),
        "checked_at_utc": as_of.isoformat(),
        "publisher_scheduled_at_utc": scheduled.isoformat(),
        "operator_scheduled_at_utc": operator_deadline.isoformat(),
    }
    if as_of < scheduled + opening.MINUTE:
        return {**report, "status": "pending"}
    reasons = []
    try:
        attempt = visible_attempt(root, session, scheduled, as_of)
        if attempt is None:
            reasons.append("publisher_start_not_observed")
        else:
            path, started, available, digest = attempt
            report.update(
                {
                    "publisher_checked_at_utc": started.isoformat(),
                    "start_available_at_utc": available.isoformat(),
                    "start_sha256": digest,
                }
            )
            if started >= scheduled + opening.MINUTE:
                reasons.append("publisher_started_late")
            completed = completed_attempt(
                root,
                session,
                as_of,
                path,
                started,
                available,
                digest,
                require_h1_readout=require_h1_readout,
            )
            if completed is None:
                reasons.append("publisher_completion_not_observed")
            else:
                report.update(completed)
                if stamp(completed["completion_available_at_utc"]) > operator_deadline:
                    reasons.append("publisher_completed_late")
                unresolved = {
                    status
                    for name, status in completed["sections"].items()
                    if status not in REVIEWED_STATUSES.get(name, {"verified"})
                }
                if unresolved & LATE_STATUSES:
                    reasons.append("required_sections_late")
                if unresolved - LATE_STATUSES:
                    reasons.append("required_sections_need_review")
    except UNREADABLE as error:
        reasons.append("publisher_evidence_unverified")
        report["detail"] = str(error)
    return {**report, "status": "attention_required" if reasons else "verified", "reasons": reasons}


def export_operator_result(root, session, result, receipt_path, now):
    if not operator_time(session) <= stamp(result["checked_at_utc"]):
        return
    destination = opening.checked_path(root / EXPORT_ARCHIVE / f"{session.isoformat()}.json")
    if destination.is_file():
        raw = destination.read_bytes()
        verified_export(raw, session, now)
        return raw
    source = read_timed_report(receipt_path, now)
    if source is None or json.loads(source[0]) != result:
        raise ValueError("Off-host export requires the published local operator result")
    raw, _ = source
    payload = make_export(result, sha256(raw).hexdigest(), now)
    verified_export(json.dumps(payload), session, now)
    publish(destination, payload)
    return destination.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--session", required=True, type=date.fromisoformat, choices=opening.SESSIONS
    )
    parser.add_argument("--root", type=Path, default=opening.DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    parser.add_argument("--export-operator-status", action="store_true")
    parser.add_argument("--push-operator-status-ssh", help="Push the redacted export to a Pi inbox")
    parser.add_argument("--require-h1-readout", action="store_true")
    parser.add_argument(
        "--as-of", type=stamp, help="Check a past clock without retaining a receipt"
    )
    args = parser.parse_args()
    if args.export_operator_status and not args.retain:
        parser.error("Off-host export requires a retained local operator check")
    if args.push_operator_status_ssh and not args.export_operator_status:
        parser.error("Off-host push requires a saved export")
    now = datetime.now(UTC)
    if args.as_of is not None and (args.retain or args.as_of > now):
        parser.error("A past clock is only supported for read-only checks")
    try:
        root = opening.checked_path(args.root.expanduser().absolute())
        if not root.is_dir():
            raise ValueError("Expected an existing opening research archive")
        result = operator_check(
            root, args.session, args.as_of or now, require_h1_readout=args.require_h1_readout
        )
        if args.retain:
            path = root / ARCHIVE / args.session.isoformat() / f"{now:{opening.STAMP}}.json"
            publish_timed_report(path, result)
            if args.export_operator_status:
                exported = export_operator_result(
                    root, args.session, result, path, datetime.now(UTC)
                )
                if exported is not None and args.push_operator_status_ssh:
                    result = {
                        **result,
                        "independent_inbox_receipt": push_export(
                            args.push_operator_status_ssh, args.session, exported, datetime.now(UTC)
                        ),
                    }
    except (*UNREADABLE, subprocess.SubprocessError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return 3 if result["status"] == "attention_required" else 0


if __name__ == "__main__":
    raise SystemExit(main())
