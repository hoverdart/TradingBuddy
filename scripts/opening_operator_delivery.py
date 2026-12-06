"""Deliver and independently check a redacted opening operator result."""

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path, PurePosixPath
from tempfile import NamedTemporaryFile
from zoneinfo import ZoneInfo

EASTERN = ZoneInfo("America/New_York")
EXTENDED = date(2026, 12, 11)
SESSIONS = tuple(date(2026, 12, day) for day in range(7, 12))
EXPORT_ARCHIVE = PurePosixPath("data/quarantine/opening-research-operator-export")
DEFAULT_REMOTE = PurePosixPath("Library/Application Support/TradingBuddy-forward") / EXPORT_ARCHIVE
PI_ROOT = PurePosixPath(".local/share/tradingbuddy-opening-operator")
PI_INBOX = PI_ROOT / "inbox"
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


def inbox_deadline(session):
    return operator_time(session) + timedelta(minutes=2)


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


def ssh_command(host, command):
    if re.fullmatch(r"(?:[A-Za-z0-9_.-]+@)?[A-Za-z0-9][A-Za-z0-9_.-]*", host) is None:
        raise ValueError("Expected an SSH hostname or alias")
    return [
        "ssh",
        "-o",
        "BatchMode=yes",
        "-o",
        "StrictHostKeyChecking=yes",
        "-o",
        "ConnectTimeout=5",
        "--",
        host,
        command,
    ]


def read_remote(host, directory, session):
    folder = shlex.quote(str(directory))
    path = shlex.quote(str(directory / f"{session.isoformat()}.json"))
    response = subprocess.run(
        ssh_command(
            host,
            f"test -d {folder} && test -r {folder} && test -x {folder} || exit 45; "
            f"test ! -L {path} || exit 45; "
            f"if test -f {path}; then cat -- {path}; else exit 44; fi",
        ),
        capture_output=True,
        timeout=10,
        check=False,
    )
    if response.returncode == 44:
        return None
    response.check_returncode()
    return response.stdout


def read_session_file(directory, session):
    if not directory.is_dir() or directory.is_symlink():
        raise OSError("Expected a private operator directory")
    path = directory / f"{session.isoformat()}.json"
    if path.is_symlink():
        raise OSError("Operator archive entry is a symlink")
    if path.exists() and not path.is_file():
        raise OSError("Operator archive entry is not a file")
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def retain_first(directory, session, payload):
    path = directory / f"{session.isoformat()}.json"
    with NamedTemporaryFile(dir=directory) as staged:
        staged.write(json.dumps(payload, sort_keys=True).encode())
        staged.flush()
        os.fsync(staged.fileno())
        try:
            os.link(staged.name, path)
        except FileExistsError:
            pass
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)
    return read_session_file(directory, session)


def unpack_inbox(raw, session, as_of):
    receipt = json.loads(raw)
    if not isinstance(receipt, dict) or receipt.keys() != {"received_at_utc", "operator_result"}:
        raise ValueError("Unexpected operator inbox receipt")
    received = utc_stamp(receipt["received_at_utc"])
    export = verified_export(json.dumps(receipt["operator_result"]), session, received)
    return export, received if received <= as_of else None


def receive_export(directory, session, raw, received_at):
    if len(raw) > 8192:
        raise ValueError("Operator export exceeds the inbox size limit")
    export = verified_export(raw, session, received_at)
    prior = read_session_file(directory, session)
    if prior is None:
        receipt = {"received_at_utc": received_at.isoformat(), "operator_result": export}
        prior = retain_first(directory, session, receipt)
    saved, saved_at = unpack_inbox(prior, session, datetime.now(UTC))
    if saved != export or saved_at is None:
        raise ValueError("Operator inbox already holds a different result or clock")
    return {"export_sha256": saved["export_sha256"], "received_at_utc": saved_at.isoformat()}


def push_export(host, session, raw, now):
    export = verified_export(raw, session, now)
    command = shlex.join(
        [
            "/usr/bin/python3",
            str(PI_ROOT / "receiver.py"),
            "--session",
            str(session),
            "--receive",
            str(PI_INBOX),
        ]
    )
    response = subprocess.run(
        ssh_command(host, command), input=raw, capture_output=True, timeout=10, check=True
    )
    receipt = json.loads(response.stdout)
    if receipt["export_sha256"] != export["export_sha256"] or not utc_stamp(
        export["export_available_at_utc"]
    ) <= utc_stamp(receipt["received_at_utc"]) <= datetime.now(UTC):
        raise ValueError("Pi receipt does not match the sent operator export")
    return receipt


def delivery_status(session, as_of, read, *, inbox=False):
    result = {
        "scope": "opening_research_operator_delivery_v1",
        "session_date_et": session.isoformat(),
        "checked_at_utc": as_of.isoformat(),
    }
    # The independent check treats absence as actionable after the scheduled minute ends.
    deadline = inbox_deadline(session) if inbox else operator_time(session) + timedelta(minutes=1)
    if as_of < deadline:
        return {**result, "status": "pending"}
    try:
        raw = read(session)
    except (OSError, subprocess.SubprocessError):
        return {**result, "status": "source_unavailable"}
    if raw is None:
        return {**result, "status": "operator_result_missing"}
    try:
        if inbox:
            export, received = unpack_inbox(raw, session, as_of)
        else:
            export, received = verified_export(raw, session, as_of), None
    except (KeyError, TypeError, ValueError):
        return {**result, "status": "operator_result_unverified"}
    if not inbox:
        return {**result, "status": "received", "operator_result": export}
    if received is None:
        return {**result, "status": "operator_result_missing"}
    return {
        **result,
        "status": "received" if received <= deadline else "operator_result_late",
        "received_at_utc": received.isoformat(),
        "operator_result": export,
    }


def check_due_inbox(inbox, archive, now):
    """Retain the first check for each due calendar slot, including missed days."""
    results = []
    for session in SESSIONS:
        scheduled = inbox_deadline(session)
        if scheduled > now:
            break
        raw = read_session_file(archive, session)
        if raw is None:
            checked = delivery_status(
                session, now, lambda day: read_session_file(inbox, day), inbox=True
            )
            checked.update(
                scheduled_check_at_utc=scheduled.isoformat(),
                checked_after_scheduled_minute=now >= scheduled + timedelta(minutes=1),
            )
            raw = retain_first(archive, session, {**checked, "check_sha256": digest(checked)})
        result = json.loads(raw)
        expected = result.pop("check_sha256", None)
        checked_at = utc_stamp(result["checked_at_utc"])
        if (
            expected != digest(result)
            or result["session_date_et"] != session.isoformat()
            or result["scheduled_check_at_utc"] != scheduled.isoformat()
            or not scheduled <= checked_at <= now
        ):
            raise ValueError("Retained operator check receipt disagrees with its digest or scope")
        results.append(result)
    return results


def healthy(result):
    return not result.get("checked_after_scheduled_minute", False) and (
        result["status"] == "pending"
        or (result["status"] == "received" and result["operator_result"]["status"] == "verified")
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    selection = parser.add_mutually_exclusive_group(required=True)
    selection.add_argument("--session", type=date.fromisoformat, choices=SESSIONS)
    selection.add_argument("--check-archive", type=Path, help="Retain checks for all due sessions")
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--ssh-host", help="Host with an existing trusted SSH key")
    source.add_argument("--inbox", type=Path, help="Check a local operator inbox")
    source.add_argument("--receive", type=Path, help="Verify and store one export from stdin")
    parser.add_argument("--remote-directory", type=PurePosixPath, default=DEFAULT_REMOTE)
    parser.add_argument("--as-of", type=utc_stamp)
    args = parser.parse_args()
    now = datetime.now(UTC)
    if args.as_of is not None and args.as_of > now:
        parser.error("The observation clock cannot be in the future")
    try:
        if args.check_archive is not None:
            if args.inbox is None or args.as_of is not None:
                parser.error("Retaining due checks requires a local inbox and the current clock")
            if args.check_archive.resolve() == args.inbox.resolve():
                parser.error("Use separate directories for the inbox and check receipts")
            sessions = check_due_inbox(args.inbox, args.check_archive, now)
            print(
                json.dumps(
                    {"checked_at_utc": now.isoformat(), "sessions": sessions}, sort_keys=True
                )
            )
            return 0 if all(map(healthy, sessions)) else 3
        if args.receive is not None:
            if args.as_of is not None:
                parser.error("Receiving an export uses the current clock")
            raw = sys.stdin.buffer.read(8193)
            result = receive_export(args.receive, args.session, raw, datetime.now(UTC))
            print(json.dumps(result, sort_keys=True))
            return 0
        if args.inbox is not None:
            result = delivery_status(
                args.session,
                args.as_of or now,
                lambda session: read_session_file(args.inbox, session),
                inbox=True,
            )
        else:
            result = delivery_status(
                args.session,
                args.as_of or now,
                lambda session: read_remote(args.ssh_host, args.remote_directory, session),
            )
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return 0 if healthy(result) else 3


if __name__ == "__main__":
    raise SystemExit(main())
