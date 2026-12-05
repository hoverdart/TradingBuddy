import json
import sys
from datetime import UTC, date, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_spy_cash_rates as observer  # noqa: E402


def test_archive_cutoff_excludes_revision_and_later_missing_record(tmp_path, monkeypatch):
    cutoff = datetime(2026, 12, 4, 14, 32, tzinfo=UTC)

    class Clock(datetime):
        current = datetime(2026, 12, 4, 13, 50, tzinfo=UTC)

        @classmethod
        def now(cls, _timezone):
            return cls.current

    def rate(day, value, flag=""):
        return {
            "effectiveDate": day,
            "type": "EFFR",
            "percentRate": value,
            "revisionIndicator": flag,
        }

    rows = [rate("2026-12-02", 4.00)]
    status = 200

    def get(url, *, params, allow_redirects, **_kwargs):
        assert url == observer.NY_FED and not allow_redirects
        assert params == observer.request_parameters(date(2026, 12, 4))
        return SimpleNamespace(
            status_code=status,
            content=json.dumps({"refRates": rows}).encode(),
            headers={"Date": "Fri, 04 Dec 2026 14:32:00 GMT"},
        )

    monkeypatch.setattr(observer, "datetime", Clock)
    monkeypatch.setattr(observer.requests, "get", get)
    assert observer.capture(tmp_path)["latest_effective_date"] == "2026-12-02"

    rows.append(rate("2026-12-03", 4.01))
    Clock.current = cutoff
    assert observer.capture(tmp_path)["latest_effective_date"] == "2026-12-03"
    at_cutoff = observer.audit(tmp_path, cutoff)
    observed = at_cutoff["openings"]["2026-12-04"]["latest_rate_observed"]
    assert observed["percent_rate"] == "4.01"
    assert observed["available_at_utc"] == cutoff.isoformat()
    assert "source_receipt_sha256" not in observed
    receipts = [path.read_bytes() for path in tmp_path.glob("*/*/EFFR.json")]
    original = next(
        raw for raw in receipts if json.loads(raw)["observed_at_utc"] == cutoff.isoformat()
    )
    bound = observer.audit(tmp_path, cutoff, include_receipt_hashes=True)
    bound_observation = bound["openings"]["2026-12-04"]["latest_rate_observed"]
    assert bound_observation == {**observed, "source_receipt_sha256": sha256(original).hexdigest()}

    rows[-1] = rate("2026-12-03", 4.03, "R")
    Clock.current = datetime(2026, 12, 4, 19, 45, tzinfo=UTC)
    assert observer.capture(tmp_path)["status"] == "captured"
    status = 503
    Clock.current = datetime(2026, 12, 4, 20, 0, tzinfo=UTC)
    assert observer.capture(tmp_path)["status"] == "incomplete"
    after_revision = observer.audit(tmp_path, Clock.current)
    assert after_revision["openings"]["2026-12-04"]["latest_rate_observed"] == observed
    assert after_revision["versions"]["2026-12-03"][-1]["revision_indicator"] == "R"
    assert len(after_revision["failed_responses"]) == 1
    bound_revision = observer.audit(tmp_path, Clock.current, include_receipt_hashes=True)
    assert bound_revision["openings"]["2026-12-04"]["latest_rate_observed"] == bound_observation
    assert (
        bound_revision["versions"]["2026-12-03"][-1]["source_receipt_sha256"]
        != sha256(original).hexdigest()
    )

    rows.pop()
    status = 200
    Clock.current = datetime(2026, 12, 4, 21, 0, tzinfo=UTC)
    assert observer.capture(tmp_path)["status"] == "captured"
    after_withdrawal = observer.audit(tmp_path, Clock.current)
    assert after_withdrawal["versions"]["2026-12-03"][-1]["percent_rate"] is None
    assert (
        after_withdrawal["openings"]["2026-12-07"]["latest_rate_observed"]["effective_date"]
        == "2026-12-02"
    )
    assert observer.audit(tmp_path, cutoff) == at_cutoff


def test_rolling_request_scope_preserves_rates_that_aged_out():
    day = date(2026, 12, 4)
    old = date(2026, 12, 2)
    new = date(2026, 12, 18)
    samples = [
        (datetime(2026, 12, 4, 14, tzinfo=UTC), day, {old: (Decimal("4.00"), "")}, "old"),
        (
            datetime(2026, 12, 21, 14, tzinfo=UTC),
            date(2026, 12, 21),
            {new: (Decimal("4.01"), "")},
            "new",
        ),
    ]
    history = observer.rate_versions(samples)
    assert len(history[old]) == 1
    assert observer.latest_before(history, samples[1][0])["effective_date"] == new.isoformat()
