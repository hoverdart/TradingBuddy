import importlib
from datetime import timedelta
from pathlib import Path

import pytest


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_g19_market")


def test_g19_market_window_reaches_the_regular_close(observer, tmp_path):
    slot = observer.plan()
    assert slot["launch_utc"] == "2026-12-07T19:54:00+00:00"
    assert slot["start_utc"] == "2026-12-07T19:55:00+00:00"
    assert slot["end_utc"] == "2026-12-07T21:00:00+00:00"
    assert slot["capture_deadline_utc"] == "2026-12-07T21:00:45+00:00"
    assert slot["readout_launch_utc"] == "2026-12-07T21:04:00+00:00"
    assert slot["symbols"] == ["XLF", "SPY"]
    folder = tmp_path.resolve() / "capture"
    assert observer.windows.run_due(folder, slot, observer.MARK) == {
        "status": "outside_capture_window"
    }
    assert not folder.exists()


def test_g19_readout_obeys_publisher_and_closing_market_receipt_clocks(
    observer, tmp_path, monkeypatch, write_iex_capture
):
    slot = observer.plan()
    tick = timedelta(microseconds=1)
    folder = tmp_path.resolve()
    market = folder / "market"
    finish = write_iex_capture(market, slot, final_bar=True)
    published = finish + tick
    publication = importlib.import_module("opening_receipt_publication")
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    coverage, _ = observer.windows.read_coverage(market, slot)
    publication.publish_timed_report(market / "coverage.json", coverage)

    first = observer.MARK + timedelta(minutes=1)
    second = observer.MARK + timedelta(minutes=6) + tick
    attempts = {
        "plus-1m": (first, "-0.3"),
        "plus-6m": (second, "-0.2"),
    }

    def replay(_folder, clock):
        return {
            "attempts": {
                name: {
                    "status": "verified",
                    "annualized_growth_percent": {"current": value, "prior": "0.1"},
                    "available_at_utc": available.isoformat(),
                }
                for name, (available, value) in attempts.items()
                if available <= clock
            }
        }

    monkeypatch.setattr(observer.publisher, "replay", replay)
    before = observer.readout(folder, market, slot, finish)
    assert before["minute_boundary_reconstruction"] == []
    assert before["market"]["status"] == "pending"
    result = observer.readout(folder, market, slot, published)
    rows = result["minute_boundary_reconstruction"]
    assert len(rows) == 65 and rows[-1]["cutoff_utc"] == slot["end_utc"]
    assert rows[4]["g19_at_cutoff"]["verified_attempts"] == []
    assert rows[5]["g19_at_cutoff"]["verified_attempts"] == ["plus-1m"]
    assert rows[10]["g19_at_cutoff"]["verified_attempts"] == ["plus-1m"]
    assert rows[11]["g19_at_cutoff"] == {
        "verified_attempts": ["plus-1m", "plus-6m"],
        "revolving_growth_disagrees": True,
    }
    close = rows[-1]
    assert close["quote_coverage"]["XLF"]["status"] == "no_visible_quote"
    assert close["completed_bar_coverage"]["XLF"]["gaps"][-1] == {
        "minute_start_utc": "2026-12-07T20:59:00+00:00",
        "status": "missing_initial",
    }
    assert close["completed_bar_coverage"]["XLF"]["available_minutes"] == 1
    assert result["market"]["bar_coverage"]["XLF"]["available_minutes"] == 2
