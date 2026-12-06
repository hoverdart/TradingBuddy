import importlib
import json
import subprocess
from datetime import timedelta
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
