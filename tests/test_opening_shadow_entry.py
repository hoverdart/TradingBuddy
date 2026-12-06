import importlib
from pathlib import Path

from buddycore.halt import HaltJournal


def test_frozen_h1_rehearsal_records_entries_rejections_and_a_persistent_halt(
    monkeypatch, tmp_path
):
    repo = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(repo / "scripts"))
    runner = importlib.import_module("rehearse_opening_shadow_entry")
    cases = runner.rehearse(tmp_path, repo)["cases"]
    opening, delayed = cases["opening_cutoff"], cases["late_signal_bar"]
    assert opening["decision"]["proposed_side"] == "none"
    assert opening["signal_reason"] == "opening_range_cross_not_yet_eligible"
    assert delayed["decision"]["proposed_side"] == "none" and delayed["visible_bars"] == 30
    assert delayed["risk"]["reason"] == "stale_data"

    crossed, retry = cases["cross_with_sizing"], cases["duplicate_after_reopen"]
    assert crossed["visible_bars"] == 31 and crossed["signal_reason"] == "opening_range_crossed"
    assert crossed["entry_request"]["shares"] == 9
    assert crossed["risk"]["outcome"] == "downsized"
    assert crossed["risk"]["values"]["hypothetical_permitted_shares"] == 2
    assert retry["decision"] == crossed["decision"]
    assert retry["risk"]["reason"] == "duplicate_decision"
    assert cases["over_budget"]["risk"]["reason"] == "entry_sizing_budget"
    assert cases["disconnected"]["journal_outcome"] == "halted"
    assert cases["healthy_after_halt"]["risk"]["reason"] == "halt_latched"
    for name, row in cases.items():
        if name != "cross_with_sizing":
            assert row["risk"]["values"]["hypothetical_permitted_shares"] == 0
    persisted = HaltJournal(tmp_path / "halted.sqlite", f"{runner.SCOPE}:halted").audit()
    assert [check.outcome for check in persisted] == ["halted", "blocked"]
    assert persisted[0].source_evidence["decision"] == cases["disconnected"]["decision"]
