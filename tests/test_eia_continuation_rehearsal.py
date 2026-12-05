import importlib
from pathlib import Path


def test_synthetic_continuation_uses_only_inputs_visible_to_both_arms(monkeypatch):
    repo = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(repo / "scripts"))
    rehearsal = importlib.import_module("rehearse_eia_continuation")
    report = rehearsal.rehearse((repo / rehearsal.PROPOSAL).read_bytes())
    assert report["proposal_status"] == "draft"
    cases = report["cases"]
    draw = cases["draw_and_breakout"]
    build = cases["build_and_breakout"]
    assert draw["window"] == build["window"]
    assert draw["market_frames_sha256"] == build["market_frames_sha256"]
    assert draw["publisher_archive_sha256"] != build["publisher_archive_sha256"]
    assert len(draw["xle_bars"]) == 4
    assert all(len(bar["frame_sha256"]) == 64 for bar in draw["xle_bars"])

    for name, expected in {
        "draw_and_breakout": ("setup_present", "setup_present"),
        "build_and_breakout": ("setup_present", "filtered_by_inventory"),
        "equality_at_range_high": ("setup_absent", "setup_absent"),
        "missing_reference_minute": ("withheld", "withheld"),
        "confirmation_after_cutoff": ("withheld", "withheld"),
        "revision_at_cutoff": ("setup_present", "setup_present"),
        "revision_after_cutoff": ("setup_absent", "setup_absent"),
        "quote_after_cutoff": ("withheld", "withheld"),
        "second_poll_breakout": ("setup_present", "setup_present"),
        "publisher_after_window": ("withheld", "withheld"),
    }.items():
        assert (cases[name]["ungated"], cases[name]["draw_gated"]) == expected, name

    at_cutoff = cases["revision_at_cutoff"]
    assert at_cutoff["xle_bars"][-1]["version"] == "revision"
    assert (
        at_cutoff["xle_bars"][-1]["available_at_utc"] == at_cutoff["window"]["decision_cutoff_utc"]
    )
    assert cases["revision_after_cutoff"]["xle_bars"][-1]["version"] == "initial"
    assert cases["quote_after_cutoff"]["missing_inputs"] == ["decision_quote"]
    assert cases["publisher_after_window"]["publisher_status"] == "observed_after_window"
    assert (
        cases["second_poll_breakout"]["window"]["decision_cutoff_utc"]
        == "2026-12-09T15:42:00+00:00"
    )
