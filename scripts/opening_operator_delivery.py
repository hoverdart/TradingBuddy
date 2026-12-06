"""Check a redacted opening operator result from an independent host over SSH."""

import argparse
import json
import re
import shlex
import subprocess
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import PurePosixPath
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
EXTENDED = date(2026, 12, 11)
SESSIONS = tuple(date(2026, 12, day) for day in range(7, 12))
EXPORT_ARCHIVE = PurePosixPath("data/quarantine/opening-research-operator-export")
DEFAULT_REMOTE = PurePosixPath("Library/Application Support/TradingBuddy-forward") / EXPORT_ARCHIVE
SCOPE = "opening_research_operator_export_v1"
STATUSES = {"verified", "attention_required"}
REASONS = {
    "publisher_start_not_observed",
    "publisher_started_late",
    "publisher_completion_not_observed",
    "publisher_completed_late",
    "required_sections_late",
    "required_sections_need_review",
    "publisher_evidence_unverified",
}


def operator_time(session):
    scheduled = time(11, 0) if session == EXTENDED else time(10, 52)
    return datetime.combine(session, scheduled, tzinfo=EASTERN).astimezone(UTC)


def utc_stamp(value):
    timestamp = datetime.fromisoformat(value)
    if timestamp.utcoffset() != timedelta(0):
        raise ValueError("Opening operator export clocks must be UTC")
    return timestamp


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return sha256(raw).hexdigest()


def make_export(report, report_sha256, exported_at):
    payload = {
        "scope": SCOPE,
        "session_date_et": report["session_date_et"],
        "checked_at_utc": report["checked_at_utc"],
        "export_available_at_utc": exported_at.isoformat(),
        "status": report["status"],
        "reasons": report["reasons"],
        "operator_report_sha256": report_sha256,
    }
    return {**payload, "export_sha256": digest(payload)}


def verified_export(raw, session, as_of):
    data = json.loads(raw)
    payload = {
        key: data[key]
        for key in (
            "scope",
            "session_date_et",
            "checked_at_utc",
            "export_available_at_utc",
            "status",
            "reasons",
            "operator_report_sha256",
        )
    }
    checked = utc_stamp(payload["checked_at_utc"])
    exported = utc_stamp(payload["export_available_at_utc"])
    reasons = payload["reasons"]
    if (
        data != {**payload, "export_sha256": digest(payload)}
        or payload["scope"] != SCOPE
        or payload["session_date_et"] != session.isoformat()
        or not operator_time(session) <= checked <= exported <= as_of
        or checked.astimezone(EASTERN).date() != session
        or payload["status"] not in STATUSES
        or not isinstance(reasons, list)
        or any(reason not in REASONS for reason in reasons)
        or bool(reasons) != (payload["status"] == "attention_required")
        or re.fullmatch(r"[0-9a-f]{64}", payload["operator_report_sha256"]) is None
    ):
        raise ValueError("Opening operator export failed verification")
    return data


def read_remote(host, directory, session):
    if re.fullmatch(r"(?:[A-Za-z0-9_.-]+@)?[A-Za-z0-9][A-Za-z0-9_.-]*", host) is None:
        raise ValueError("Expected an SSH hostname or alias")
    folder = shlex.quote(str(directory))
    path = shlex.quote(str(directory / f"{session.isoformat()}.json"))
    response = subprocess.run(
        [
            "ssh",
            "-o",
            "BatchMode=yes",
            "-o",
            "StrictHostKeyChecking=yes",
            "-o",
            "ConnectTimeout=5",
            "--",
            host,
            f"test -d {folder} && test -r {folder} && test -x {folder} || exit 45; "
            f"test ! -L {path} || exit 45; "
            f"if test -f {path}; then cat -- {path}; else exit 44; fi",
        ],
        capture_output=True,
        timeout=10,
        check=False,
    )
    if response.returncode == 44:
        return None
    response.check_returncode()
    return response.stdout


def delivery_status(session, as_of, read):
    result = {
        "scope": "opening_research_operator_delivery_v1",
        "session_date_et": session.isoformat(),
        "checked_at_utc": as_of.isoformat(),
    }
    # The independent check treats absence as actionable after the scheduled minute ends.
    if as_of < operator_time(session) + timedelta(minutes=1):
        return {**result, "status": "pending"}
    try:
        raw = read(session)
    except (OSError, subprocess.SubprocessError):
        return {**result, "status": "source_unavailable"}
    if raw is None:
        return {**result, "status": "operator_result_missing"}
    try:
        export = verified_export(raw, session, as_of)
    except (KeyError, TypeError, ValueError):
        return {**result, "status": "operator_result_unverified"}
    return {**result, "status": "received", "operator_result": export}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat, choices=SESSIONS)
    parser.add_argument("--ssh-host", required=True, help="Host with an existing trusted SSH key")
    parser.add_argument("--remote-directory", type=PurePosixPath, default=DEFAULT_REMOTE)
    parser.add_argument("--as-of", type=utc_stamp)
    args = parser.parse_args()
    now = datetime.now(UTC)
    if args.as_of is not None and args.as_of > now:
        parser.error("The observation clock cannot be in the future")
    try:
        result = delivery_status(
            args.session,
            args.as_of or now,
            lambda session: read_remote(args.ssh_host, args.remote_directory, session),
        )
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    healthy = result["status"] == "pending" or (
        result["status"] == "received" and result["operator_result"]["status"] == "verified"
    )
    return 0 if healthy else 3


if __name__ == "__main__":
    raise SystemExit(main())
