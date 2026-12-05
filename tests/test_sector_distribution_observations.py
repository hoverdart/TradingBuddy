import hashlib
import json
import sys
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from tradingbuddy.data.snapshots import write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_sector_distributions as observer  # noqa: E402


def payment(ex_date, amount):
    return {
        "exDate": ex_date,
        "payableDate": "12/23/2026",
        "dividend": amount,
        "shortTeamCapital": "-",
        "longTeamCapital": "-",
    }


def test_prospective_versions_preserve_previous_state_and_exclude_failed_and_future_evidence(
    tmp_path, monkeypatch
):
    archive = tmp_path / "quarantine"
    old = payment("09/21/2026", "0.30")

    class Clock(datetime):
        current = datetime(2026, 12, 17, 23, tzinfo=UTC)

        @classmethod
        def now(cls, _timezone):
            return cls.current

    future_rows = []
    failed = set()

    def get(url, *, params, allow_redirects, **_kwargs):
        assert url == observer.SOURCE and not allow_redirects
        if params["ticker"] in failed:
            return SimpleNamespace(status_code=503, content=b"temporarily unavailable")
        return SimpleNamespace(status_code=200, content=json.dumps([old, *future_rows]).encode())

    monkeypatch.setattr(observer, "datetime", Clock)
    monkeypatch.setattr(observer.requests, "get", get)
    baseline = Clock.current
    assert observer.capture(archive)["status"] == "captured"

    Clock.current = datetime(2026, 12, 18, 23, tzinfo=UTC)
    initial = Clock.current
    future_rows.append(payment("12/21/2026", "0.42"))
    assert observer.capture(archive)["status"] == "captured"
    before = observer.audit(archive, baseline)
    assert len(before["versions"]) == 11 and all(not rows for rows in before["versions"].values())
    evidence = observer.audit(archive, baseline, include_receipts=True)
    (path,) = (archive / "2026-12-17").glob("*/XLF.json")
    raw = path.read_bytes()
    assert evidence["successful_receipts"]["XLF"] == {
        baseline.isoformat(): {
            "available_at_utc": baseline.isoformat(),
            "source_sha256": json.loads(raw)["sha256"],
            "source_receipt_sha256": hashlib.sha256(raw).hexdigest(),
        }
    }
    first = observer.audit(archive, initial)["versions"]["XLF"]["2026-12-21"]
    assert first[0]["previous_complete_observation_at_utc"] == baseline.isoformat()
    assert first[0]["observed_at_utc"] == initial.isoformat()
    assert first[0]["issuer_record"] == {"payable_date": "2026-12-23", "exact_amount": "0.42"}

    Clock.current = datetime(2026, 12, 21, 23, tzinfo=UTC)
    failed.add("XLF")
    future_rows[:] = [payment("12/21/2026", "0.43")]
    assert observer.capture(archive)["status"] == "incomplete"
    updated = observer.audit(archive, Clock.current, include_receipts=True)
    assert updated["failed_observations"] == {"XLF": 1}
    assert list(updated["successful_receipts"]["XLF"]) == [
        baseline.isoformat(),
        initial.isoformat(),
    ]
    assert updated["versions"]["XLF"]["2026-12-21"] == first
    assert len(updated["versions"]["XLK"]["2026-12-21"]) == 2

    Clock.current = datetime(2026, 12, 22, 23, tzinfo=UTC)
    failed.clear()
    future_rows.clear()
    assert observer.capture(archive)["status"] == "captured"
    historical = observer.audit(archive, Clock.current)
    disappeared = historical["versions"]["XLF"]["2026-12-21"][-1]
    assert disappeared["previous_complete_observation_at_utc"] == initial.isoformat()
    assert disappeared["issuer_record"] is None
    assert observer.audit(archive, initial)["versions"]["XLF"]["2026-12-21"] == first


def test_audit_rejects_holdout_directory_alias_before_reading(tmp_path):
    archive = tmp_path / "quarantine"
    archive.mkdir()
    holdout = tmp_path / "holdout"
    holdout.mkdir()
    (archive / "2026-12-04").symlink_to(holdout, target_is_directory=True)
    with pytest.raises(ValueError, match="Restricted dataset path"):
        observer.audit(archive, datetime(2026, 12, 4, 23, tzinfo=UTC))


def test_changed_body_is_failed_evidence(tmp_path):
    run = tmp_path / "2026-12-04" / "run"
    run.mkdir(parents=True)
    observed = "2026-12-04T23:00:00+00:00"
    write_json(
        run / "XLF.json",
        {
            "url": observer.SOURCE,
            "request": observer.issuer_request("XLF"),
            "requested_at_utc": observed,
            "observed_at_utc": observed,
            "status_code": 200,
            "transport_error": None,
            "sha256": hashlib.sha256(b"original").hexdigest(),
            "body": "W10=",
        },
    )
    result = observer.audit(tmp_path, datetime.fromisoformat(observed))
    assert result["failed_observations"] == {"XLF": 1}
    assert result["successful_observations"]["XLF"] == 0
