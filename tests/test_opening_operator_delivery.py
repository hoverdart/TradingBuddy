import importlib
import json
import subprocess
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest


@pytest.fixture
def delivery(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("opening_operator_delivery")


@pytest.mark.parametrize(
    "reason",
    ["publisher_completion_not_observed", "publisher_completed_late", "required_sections_late"],
)
def test_delivery_separates_missing_unavailable_and_tampered_exports(delivery, reason):
    session = delivery.EXTENDED
    started = delivery.operator_time(session)
    as_of = started + timedelta(minutes=1)

    def unavailable(_):
        raise subprocess.TimeoutExpired("ssh", 10)

    def check(read):
        return delivery.delivery_status(session, as_of, read)

    assert delivery.delivery_status(session, started, unavailable)["status"] == "pending"
    assert check(unavailable)["status"] == "source_unavailable"
    assert check(lambda _: None)["status"] == "operator_result_missing"
    report = {
        "session_date_et": session.isoformat(),
        "checked_at_utc": started.isoformat(),
        "status": "attention_required",
        "reasons": [reason],
    }
    export = delivery.make_export(report, "a" * 64, as_of)
    checker = check(lambda _: json.dumps(export))
    assert checker["status"] == "received"
    assert checker["operator_result"] == export
    data = {**export, "reasons": ["publisher_start_not_observed"]}
    assert check(lambda _: json.dumps(data))["status"] == "operator_result_unverified"


def test_remote_read_uses_existing_ssh_host_keys_and_reports_missing_file(delivery, monkeypatch):
    session = delivery.EXTENDED
    directory = delivery.DEFAULT_REMOTE

    def remote(args, **options):
        assert options == {"capture_output": True, "timeout": 10, "check": False}
        assert "BatchMode=yes" in args and "StrictHostKeyChecking=yes" in args
        assert args[-2] == "user@host.local"
        folder = f"'{directory}'"
        filename = f"'{directory}/{session.isoformat()}.json'"
        assert args[-1] == (
            f"test -d {folder} && test -r {folder} && test -x {folder} || exit 45; "
            f"test ! -L {filename} || exit 45; "
            f"if test -f {filename}; then cat -- {filename}; else exit 44; fi"
        )
        return subprocess.CompletedProcess(args, 44, stdout=b"", stderr=b"")

    monkeypatch.setattr(subprocess, "run", remote)
    assert delivery.read_remote("user@host.local", directory, session) is None
    with pytest.raises(ValueError, match="Expected an SSH hostname"):
        delivery.read_remote("-oProxyCommand=bad", directory, session)


def test_pi_inbox_uses_first_receipt_and_keeps_late_arrivals_unhealthy(delivery, tmp_path):
    session = date(2020, 12, 7)
    exported = delivery.operator_time(session)
    deadline = delivery.inbox_deadline(session)
    source = {
        "session_date_et": session.isoformat(),
        "checked_at_utc": exported.isoformat(),
        "status": "verified",
        "reasons": [],
    }
    export = delivery.make_export(source, "a" * 64, exported)
    raw = json.dumps(export).encode()
    late = deadline + timedelta(microseconds=1)

    def check(at):
        return delivery.delivery_status(
            session, at, lambda _: delivery.read_session_file(tmp_path, session), inbox=True
        )

    assert check(deadline)["status"] == "operator_result_missing"
    receipt = delivery.receive_export(tmp_path, session, raw, late)
    assert receipt == {
        "export_sha256": export["export_sha256"],
        "received_at_utc": late.isoformat(),
    }
    assert check(deadline)["status"] == "operator_result_missing"
    assert check(late)["status"] == "operator_result_late"
    assert check(late)["operator_result"] == export
    assert delivery.receive_export(tmp_path, session, raw, late + timedelta(minutes=1)) == receipt
    changed = json.dumps(delivery.make_export(source, "b" * 64, exported)).encode()
    with pytest.raises(ValueError, match="different result"):
        delivery.receive_export(tmp_path, session, changed, late)
    assert check(late)["operator_result"] == export


def test_push_binds_the_receipt_to_the_export_over_trusted_ssh(delivery, monkeypatch):
    session = date(2020, 12, 7)
    exported = delivery.operator_time(session)
    export = delivery.make_export(
        {
            "session_date_et": session.isoformat(),
            "checked_at_utc": exported.isoformat(),
            "status": "verified",
            "reasons": [],
        },
        "a" * 64,
        exported,
    )
    raw = json.dumps(export).encode()
    receipt = {"export_sha256": export["export_sha256"], "received_at_utc": exported.isoformat()}

    def send(args, **kwargs):
        assert args[-2] == "user@pi.local"
        assert "BatchMode=yes" in args and "StrictHostKeyChecking=yes" in args
        assert "--receive" in args[-1]
        assert kwargs == {"input": raw, "timeout": 10, "check": True, "capture_output": True}
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps(receipt).encode())

    monkeypatch.setattr(subprocess, "run", send)
    assert delivery.push_export("user@pi.local", session, raw, datetime.now(UTC)) == receipt
    receipt["export_sha256"] = "bad"
    with pytest.raises(ValueError, match="does not match"):
        delivery.push_export("user@pi.local", session, raw, datetime.now(UTC))


def test_pi_catches_up_after_missed_day_without_rewriting_evidence(delivery, tmp_path, monkeypatch):
    first, second, future = (date(2020, 12, day) for day in (7, 8, 9))
    monkeypatch.setattr(delivery, "SESSIONS", (first, second, future))
    inbox, checks = tmp_path / "inbox", tmp_path / "checks"
    inbox.mkdir()
    checks.mkdir()

    def deliver(session, at):
        exported = delivery.operator_time(session)
        summary = {
            "session_date_et": session.isoformat(),
            "checked_at_utc": exported.isoformat(),
            "status": "verified",
            "reasons": [],
        }
        raw = json.dumps(delivery.make_export(summary, "a" * 64, exported)).encode()
        delivery.receive_export(inbox, session, raw, at)

    deadline = delivery.inbox_deadline(second)
    deliver(second, deadline - timedelta(seconds=5))
    assert (
        delivery.check_due_inbox(
            inbox, checks, delivery.inbox_deadline(first) - timedelta(seconds=1)
        )
        == []
    )
    missed, current = delivery.check_due_inbox(inbox, checks, deadline)
    assert (missed["session_date_et"], missed["status"]) == (str(first), "operator_result_missing")
    assert missed["checked_after_scheduled_minute"] is True
    assert missed["checked_at_utc"] == deadline.isoformat()
    assert (current["session_date_et"], current["status"]) == (str(second), "received")
    assert current["checked_after_scheduled_minute"] is False
    assert sorted(path.stem for path in checks.iterdir()) == [str(first), str(second)]

    arrived = deadline + timedelta(minutes=1)
    deliver(first, arrived)
    assert delivery.check_due_inbox(inbox, checks, arrived) == [missed, current]
    late = delivery.delivery_status(
        first, arrived, lambda day: delivery.read_session_file(inbox, day), inbox=True
    )
    assert late["status"] == "operator_result_late"
    check_file = checks / f"{first}.json"
    check_file.write_text(check_file.read_text().replace("operator_result_missing", "received"))
    with pytest.raises(ValueError, match="check receipt disagrees"):
        delivery.check_due_inbox(inbox, checks, arrived)
