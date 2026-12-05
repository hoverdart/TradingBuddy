import importlib
from datetime import timedelta
from pathlib import Path

import pytest

from tradingbuddy.research.registration import publish


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_eia_natural_gas_storage")


def write_receipts(folder, files, started):
    for index, source in enumerate(files):
        request = started + timedelta(seconds=2 * index)
        publish(
            folder / f"{source}.receipt.json",
            {
                "requested_at_utc": request.isoformat(),
                "received_at_utc": (request + timedelta(seconds=1)).isoformat(),
            },
        )


def test_stale_first_poll_and_second_poll_preserve_the_publication_clock(
    observer, tmp_path, monkeypatch
):
    publication = importlib.import_module("opening_receipt_publication")
    clock = observer.MARK
    calls = []

    def fetch(folder):
        calls.append(folder.name)
        write_receipts(folder, observer.FILES, clock)

    def audit(folder, release, week, *, as_of):
        assert (release, week) == (observer.RELEASE, observer.WEEK)
        assert as_of == observer.SLOTS[folder.name] + 2 * observer.MINUTE
        if folder.name == "plus-1m":
            raise ValueError("EIA natural gas CSV is for a different edition")
        return {
            "status": "verified",
            "publisher_label_at_utc": observer.MARK.isoformat(),
            "published_implied_flow_bcf": -3,
        }

    monkeypatch.setattr(observer, "fetch_receipts", fetch)
    monkeypatch.setattr(observer, "audit", audit)
    monkeypatch.setattr(observer, "now_utc", lambda: clock + timedelta(seconds=5))
    monkeypatch.setattr(publication, "now_utc", lambda: clock + timedelta(seconds=5))

    assert not observer.run_due(tmp_path, clock)
    assert observer.replay(tmp_path, clock)["first_verified"] is None
    clock = observer.SLOTS["plus-1m"]
    assert observer.run_due(tmp_path, clock)
    assert observer.run_due(tmp_path, clock + timedelta(seconds=5))
    clock = observer.SLOTS["plus-6m"]
    assert observer.run_due(tmp_path, clock)
    assert calls == ["plus-1m", "plus-6m"]
    available = clock + timedelta(seconds=5)
    before = observer.replay(tmp_path, available - timedelta(microseconds=1))
    assert before["first_verified"] is None
    assert before["attempts"]["plus-1m"]["status"] == "unverified_edition"
    assert before["attempts"]["plus-6m"] == {"status": "capture_in_progress"}
    result = observer.replay(tmp_path, available)
    assert result["first_verified_within_slot"]["available_at_utc"] == available.isoformat()
    assert result["first_verified"]["published_implied_flow_bcf"] == -3


def test_recovery_never_backdates_a_completed_receipt_pair(observer, tmp_path, monkeypatch):
    publication = importlib.import_module("opening_receipt_publication")
    start = observer.SLOTS["plus-1m"]
    slot = tmp_path / "plus-1m"
    recovery = start + timedelta(minutes=20)
    monkeypatch.setattr(publication, "now_utc", lambda: recovery)
    monkeypatch.setattr(
        observer,
        "audit",
        lambda *_args, **_kwargs: {
            "status": "verified",
            "publisher_label_at_utc": observer.MARK.isoformat(),
        },
    )
    publish(slot / "started.json", {"started_at_utc": start.isoformat()})
    observer.complete(slot, start, recovery)
    assert (
        observer.replay(tmp_path, recovery)["attempts"]["plus-1m"]["status"]
        == "capture_unpublished"
    )

    write_receipts(slot, observer.FILES, start)
    observer.complete(slot, start, recovery)
    assert observer.replay(tmp_path, recovery - timedelta(microseconds=1))["first_verified"] is None
    result = observer.replay(tmp_path, recovery)
    assert result["first_verified"]["available_at_utc"] == recovery.isoformat()
    assert result["first_verified_within_slot"] is None
