import json
import sys
from datetime import UTC, date, datetime, time
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_ui_claims_calendar as calendar_audit  # noqa: E402
import audit_ui_claims_vintages as claims  # noqa: E402


def test_claims_edition_keeps_reference_weeks_and_original_prior_values(monkeypatch):
    text = """
    8:30 A.M. (Eastern) Thursday, January 7, 2027
    UNEMPLOYMENT INSURANCE WEEKLY CLAIMS
    SEASONALLY ADJUSTED DATA
    In the week ending January 2, the advance figure for seasonally adjusted initial claims was
    190,000, a decrease of 5,000 from the previous week's revised level.
    The previous week's level was revised up 3,000 from 192,000 to 195,000.
    The advance seasonally adjusted insured unemployment rate was 1.1 percent.
    The advance number for seasonally adjusted insured unemployment during the week ending
    December 26 was 1,750,000, unchanged from the previous week's unrevised level.
    """
    monkeypatch.setattr(
        claims,
        "PdfReader",
        lambda _: SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda: text)]),
    )
    release = date(2027, 1, 7)
    edition = claims.parse_edition(b"fixture", release)
    assert edition["initial_claims"] == {
        "week_ending": "2027-01-02",
        "advance": 190000,
        "previous_advance": 192000,
        "previous_revised": 195000,
        "published_weekly_change": -5000,
    }
    continuing = edition["continuing_claims"]
    assert continuing["week_ending"] == "2026-12-26"
    assert continuing["previous_advance"] == continuing["previous_revised"] == 1750000
    with pytest.raises(ValueError, match="requested 8:30 a.m. claims edition"):
        claims.parse_edition(b"fixture", date(2027, 1, 14))

    original = text
    text = original.replace("192,000 to 195,000", "192,000 to 196,000")
    with pytest.raises(ValueError, match="revision arithmetic"):
        claims.parse_edition(b"fixture", release)
    text = original.replace("December 26", "December 19")
    with pytest.raises(ValueError, match="release-week lags"):
        claims.parse_edition(b"fixture", release)


def test_vintage_reconciliation_allows_revision_but_requires_the_original_advance():
    original = {
        "initial_claims": {"week_ending": "2026-11-28", "advance": 181000},
        "continuing_claims": {"week_ending": "2026-11-21", "advance": 1730000},
    }
    later = {
        "release_date_et": "2026-12-10",
        "initial_claims": {
            "week_ending": "2026-12-05",
            "previous_advance": 181000,
            "previous_revised": 183000,
        },
        "continuing_claims": {
            "week_ending": "2026-11-28",
            "previous_advance": 1730000,
            "previous_revised": 1729000,
        },
    }
    (pair,) = claims.reconcile_editions([original, later])
    assert pair["initial_claims"]["prior_revision"] == 2000
    assert pair["continuing_claims"]["prior_revision"] == -1000
    later["continuing_claims"]["previous_advance"] = 1729000
    with pytest.raises(ValueError, match="prior value for continuing_claims"):
        claims.reconcile_editions([original, later])


def test_claims_calendar_matches_clocks_and_includes_the_opening_boundary():
    fred = calendar_audit.fred_claims(b"""
        <p>All times are US Central Time.</p><table>
        <tr><td>Thursday December 24, 2026</td></tr>
        <tr><td>7:30 am</td>
        <td><a href="/release?rid=180">Unemployment Insurance Weekly Claims Report</a></td></tr>
        <tr><td>Thursday December 31, 2026</td></tr>
        <tr><td>7:30 am</td>
        <td><a href="/release?rid=180">Unemployment Insurance Weekly Claims Report</a></td></tr>
        </table>
    """)
    nyfed = calendar_audit.nyfed_calendar(b"""
        <p>December 2026, all Eastern Time</p><table><tr>
        <td><div>24 <span class="ts-accordion-content">Initial Claims<br>(08:30)<br>
        Inflation release<br>(10:00)<br>Later release<br>(10:01)</span></div></td>
        <td><div>31 <span class="ts-accordion-content">Initial Claims<br>(08:30)</span></div></td>
        </tr></table>
    """)
    calendars = {"new_york_fed": nyfed, "bls": {}, "census": {}}
    rows = calendar_audit.classify(fred, calendars)
    eve, year_end = rows["2026-12-24"], rows["2026-12-31"]
    assert eve["shortened_session"] and not eve["year_end_session"]
    assert eve["other_releases_through_opening"]["new_york_fed"] == [
        {"time_et": "10:00", "release": "Inflation release"}
    ]
    assert year_end["year_end_session"] and not year_end["shortened_session"]
    assert not any(year_end["other_releases_through_opening"].values())
    fred[date(2026, 12, 31)] = time(9, 30)
    with pytest.raises(ValueError, match="claims releases disagree"):
        calendar_audit.classify(fred, calendars)


def test_claims_run_due_uses_the_calendar_date_of_the_slot(tmp_path, monkeypatch, capsys):
    clock = datetime(2026, 12, 24, 13, 36, tzinfo=UTC)

    def run_due(folder, now, slots, *_):
        assert folder == tmp_path / claims.ARCHIVE / "scheduled" / "2026-12-24"
        assert now == slots["plus-6m"] == clock
        return False

    monkeypatch.setattr(claims, "now_utc", lambda: clock)
    monkeypatch.setattr(claims.receipts, "run_due", run_due)
    monkeypatch.setattr(sys, "argv", ["claims", "run-due", "--root", str(tmp_path)])
    assert claims.main() == 0
    assert json.loads(capsys.readouterr().out) == {"status": "outside_capture_window"}
