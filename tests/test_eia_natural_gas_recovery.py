import importlib
from pathlib import Path


def test_c21_recovery_uses_fixed_receipt_snapshots_and_implied_flow(monkeypatch):
    repo = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(repo / "scripts"))
    script = importlib.import_module("rehearse_eia_natural_gas_recovery")
    report = script.rehearse((repo / script.PROPOSAL).read_bytes())
    assert report["proposal_status"] == "draft"
    cases = report["cases"]
    expected = {
        "withdrawal_with_recovery": ("setup_present", "setup_present"),
        "injection_with_recovery": ("setup_present", "filtered_by_implied_flow"),
        "flat_flow_with_recovery": ("setup_present", "filtered_by_implied_flow"),
        "dip_equals_reference": ("setup_absent", "setup_absent"),
        "recovery_equals_reference": ("setup_absent", "setup_absent"),
        "missing_reference": ("withheld", "withheld"),
        "dip_received_after_cutoff": ("withheld", "withheld"),
        "recovery_received_after_cutoff": ("withheld", "withheld"),
        "recovery_event_at_cutoff": ("withheld", "withheld"),
        "dip_conflict_at_cutoff": ("withheld", "withheld"),
        "dip_conflict_after_cutoff": ("setup_present", "setup_present"),
        "recovery_book_crossed": ("withheld", "withheld"),
        "second_publisher_poll": ("setup_present", "setup_present"),
        "publisher_at_window_end": ("setup_present", "setup_present"),
        "publisher_after_window": ("withheld", "withheld"),
    }
    assert {name: (row["ungated"], row["flow_gated"]) for name, row in cases.items()} == expected

    withdrawal = cases["withdrawal_with_recovery"]
    injection = cases["injection_with_recovery"]
    assert withdrawal["published_net_change_bcf"] > 0 > withdrawal["published_implied_flow_bcf"]
    assert withdrawal["synthetic_frames_sha256"] == injection["synthetic_frames_sha256"]
    assert withdrawal["snapshots"] == injection["snapshots"]
    for row in withdrawal["snapshots"].values():
        assert row["first_receipt_at_utc"] == row["cutoff_utc"]

    conflict = cases["dip_conflict_at_cutoff"]["snapshots"]["dip"]
    assert conflict["status"] == "conflicting_quotes"
    assert conflict["visible_updates"] == 3
    assert "midpoint" not in conflict
    assert cases["dip_conflict_after_cutoff"]["snapshots"]["dip"]["visible_updates"] == 2
    assert cases["recovery_book_crossed"]["snapshots"]["recovery"]["status"] == "unusable_quote"
    assert (
        cases["second_publisher_poll"]["snapshots"]["recovery"]["cutoff_utc"]
        == "2026-12-10T15:38:04+00:00"
    )
    assert (
        cases["publisher_at_window_end"]["snapshots"]["recovery"]["cutoff_utc"]
        == "2026-12-10T15:40:00+00:00"
    )
    assert cases["publisher_after_window"]["status"] == "publisher_outside_window"
    assert "snapshots" not in cases["publisher_after_window"]
