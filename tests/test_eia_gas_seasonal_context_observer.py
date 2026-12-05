import importlib
import json
from datetime import timedelta
from pathlib import Path

import pytest

from tradingbuddy.research.registration import publish


@pytest.mark.parametrize("late_backup", [False, True])
def test_pre_release_context_replays_the_backed_up_observation(tmp_path, monkeypatch, late_backup):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    observer = importlib.import_module("observe_eia_gas_seasonal_context")
    publication = importlib.import_module("opening_receipt_publication")
    root, reference = tmp_path / "scheduled", tmp_path / "ref"
    primary = observer.SLOTS["primary"]
    backup = observer.SLOTS["backup"]
    clock = primary
    copies = (observer.context.WORKBOOK_LABEL, observer.context.NORMAL_LABEL)
    for label in copies:
        publish(
            reference / f"{label}.json",
            {"received_at_utc": (primary - timedelta(days=1)).isoformat()},
        )
    calls = []

    def capture(folder, urls):
        assert observer.OBSERVED_LABEL in urls
        calls.append(folder.name)
        publish(
            folder / f"{observer.OBSERVED_LABEL}.json",
            {
                "requested_at_utc": clock.isoformat(),
                "received_at_utc": (clock + timedelta(seconds=1)).isoformat(),
            },
        )

    def audit(folder, week, cutoff):
        assert week == observer.gas.WEEK
        published = {}
        for label in (*copies, observer.OBSERVED_LABEL):
            source = json.loads((folder / f"{label}.json").read_bytes())
            assert observer.stamp(source["received_at_utc"]) <= cutoff
            published[label] = {"received_at_utc": source["received_at_utc"]}
        return {
            "storage_normal": {"status": "verified", "source": published[copies[0]]},
            "gas_weighted_heating_weather": {
                "status": "incomplete_week" if folder.name == "primary" else "verified",
                "sources": {
                    "normal": published[copies[1]],
                    str(week.year): published[observer.OBSERVED_LABEL],
                },
            },
        }

    monkeypatch.setattr(observer.context, "capture", capture)
    monkeypatch.setattr(observer.context, "audit", audit)

    def publication_clock():
        return (
            observer.gas.MARK if clock == backup and late_backup else clock + timedelta(seconds=2)
        )

    monkeypatch.setattr(observer, "now_utc", publication_clock)
    monkeypatch.setattr(publication, "now_utc", publication_clock)
    assert (
        observer.run_due(root, reference, primary - timedelta(seconds=1))["status"]
        == "outside_capture_window"
    )
    first = observer.run_due(root, reference, primary)
    assert first["attempts"]["primary"]["status"] == "incomplete"
    assert first["first_complete_before_release"] is None
    assert observer.run_due(root, reference, primary) == first

    clock = backup
    second = observer.run_due(root, reference, backup)
    assert second["attempts"]["backup"]["status"] == "complete"
    assert second["attempts"]["backup"]["available_before_release"] == (not late_backup)
    if late_backup:
        assert second["first_complete_before_release"] is None
    else:
        assert second["first_complete_before_release"]["slot"] == "backup"
    before = observer.replay(root, backup + timedelta(seconds=1))
    assert before["first_complete_before_release"] is None
    assert (
        observer.replay(root, observer.gas.MARK)["first_complete_before_release"]
        == second["first_complete_before_release"]
    )
    assert calls == ["primary", "backup"]
    for label in copies:
        assert (reference / f"{label}.json").read_bytes() == (
            root / "backup" / f"{label}.json"
        ).read_bytes()
