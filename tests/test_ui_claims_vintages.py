import json
import sys
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_ui_claims_2025_archive as archive_2025  # noqa: E402
import audit_ui_claims_calendar as calendar_audit  # noqa: E402
import audit_ui_claims_vintages as claims  # noqa: E402
import verify_release_claim as verifier  # noqa: E402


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


def test_archive_wording_keeps_explicit_and_unqualified_prior_levels_separate(monkeypatch):
    text = """
    8:30 A.M. (Eastern) Thursday, August 7, 2025
    UNEMPLOYMENT INSURANCE WEEKLY CLAIMS
    SEASONALLY ADJUSTED DATA
    In the week ending August 2, the advance figure for seasonally adjusted initial claims was
    220,000, a decrease of 5,000 from the previous week's unrevised level of 225,000.
    The advance number for seasonally adjusted insured unemployment during the week ending
    July 26 was 1,750,000, an increase of 5,000 from the previous week's revised level.
    This is the highest level for insured unemployment since November 1, 2021 when it was 1,800,000.
    The previous week's level was revised down by 1,0 00 from 1,746,000 to 1,745,000.
    UNADJUSTED DATA
    """
    monkeypatch.setattr(
        claims,
        "PdfReader",
        lambda _: SimpleNamespace(pages=[SimpleNamespace(extract_text=lambda: text)]),
    )
    day = date(2025, 8, 7)
    edition = claims.parse_edition(b"fixture", day)
    assert edition["initial_claims"]["previous_advance"] == 225000
    assert edition["continuing_claims"]["previous_advance"] == 1746000
    original = text
    text = original.replace("225,000", "226,000")
    with pytest.raises(ValueError, match="explicit prior level"):
        claims.parse_edition(b"fixture", day)
    text = original.replace("unrevised level of 225,000", "level")
    prior = claims.parse_edition(b"fixture", day)["initial_claims"]
    assert prior["previous_advance"] is None
    assert prior["previous_revised"] == 225000
    text = original.replace("from 1,746,000 to 1,745,000", "from 1,747,000 to 1,745,000")
    with pytest.raises(ValueError, match="revision arithmetic"):
        claims.parse_edition(b"fixture", day)


def test_publisher_archive_counts_shifted_releases_and_requires_adjacent_reference_weeks():
    body = b"""
    <a href="/press/2025/112025.pdf">20</a>
    <a href="/press/2025/112625.pdf">26</a>
    <a href="/press/2026/112526.pdf">25</a>
    """
    assert archive_2025.edition_dates(body) == [date(2025, 11, 20), date(2025, 11, 26)]
    assert "2025-11-27" not in archive_2025.unlisted_thursdays(archive_2025.edition_dates(body))
    assert "2025-11-13" in archive_2025.unlisted_thursdays(archive_2025.edition_dates(body))
    with pytest.raises(ValueError, match="duplicate edition"):
        archive_2025.edition_dates(body + body)
    with pytest.raises(ValueError, match="inconsistent"):
        archive_2025.edition_dates(body.replace(b">20<", b">21<"))

    previous = {
        "initial_claims": {"week_ending": "2025-09-20", "advance": 200000},
        "continuing_claims": {"week_ending": "2025-09-13", "advance": 1750000},
    }
    resumed = {
        "release_date_et": "2025-11-20",
        "initial_claims": {"week_ending": "2025-11-15", "previous_advance": 200000},
        "continuing_claims": {"week_ending": "2025-11-08", "previous_advance": 1750000},
    }
    assert archive_2025.pair_status(previous, resumed) == {
        "status": "reference_week_gap",
        "series": ["initial_claims", "continuing_claims"],
    }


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


def test_claim_verifier_keeps_reference_weeks_and_revision_fields_separate(tmp_path, monkeypatch):
    day = "2026-12-03"
    publication = datetime(2026, 12, 6, 1, 46, tzinfo=UTC)
    edition = {
        "release_date_et": day,
        "initial_claims": {
            "week_ending": "2026-11-28",
            "advance": 181000,
            "previous_advance": 189000,
            "previous_revised": 191000,
            "published_weekly_change": -10000,
        },
    }

    def history(archive, attempt, cutoff):
        assert archive == tmp_path / claims.ARCHIVE and attempt == "tmpfixture"
        if cutoff < publication:
            return {"status": "not_observed"}
        return {
            "status": "verified",
            "available_at_utc": publication.isoformat(),
            "editions": [{}] * 4 + [edition],
            "receipt_sha256": {day: "1" * 64},
        }

    monkeypatch.setattr(claims, "verify_history", history)

    def check(at, field, week, expected, cited=()):
        return verifier.review_jobless(
            tmp_path,
            day,
            at,
            "initial_claims",
            field,
            date.fromisoformat(week),
            expected,
            cited,
            history="tmpfixture",
        )

    prior_week = "2026-11-21"
    old_citation = f"{day}/tmpfixture#initial_claims/previous_advance"
    pending = check(
        publication - timedelta(microseconds=1), "previous_advance", prior_week, "189000"
    )
    assert pending["status"] == "insufficient" and pending["evidence"] == []
    initial = check(publication, "previous_advance", prior_week, "189000", (old_citation,))
    assert initial["status"] == "supported" and initial["citation_check"]["matches"]
    assert initial["evidence"][0]["field_path"] == [
        "editions",
        4,
        "initial_claims",
        "previous_advance",
    ]
    revised = check(publication, "previous_revised", prior_week, "191000", (old_citation,))
    assert revised["status"] == "supported" and not revised["citation_check"]["matches"]
    wrong_week = check(publication, "previous_revised", "2026-11-28", "191000")
    assert (
        wrong_week["status"] == "contradicted" and wrong_week["observed_week_ending"] == prior_week
    )
    assert (
        check(publication, "published_weekly_change", "2026-11-28", "-10000")["status"]
        == "supported"
    )
    with pytest.raises(ValueError, match="finite value in claims"):
        check(publication, "advance", "2026-11-28", "181000.25")


def test_scheduled_claim_verifier_reports_field_conflict_at_the_second_publication(
    tmp_path, monkeypatch
):
    day = claims.PILOT_DATE
    first = claims.scheduled_at(day) + timedelta(minutes=1, seconds=1)
    second = first + timedelta(minutes=5)

    def attempts(archive, edition, cutoff):
        assert archive == tmp_path / claims.ARCHIVE and edition == day
        return {
            slot: {
                "status": "verified",
                "available_at_utc": at.isoformat(),
                "release_date_et": str(day),
                "receipt_sha256": {"dated-pdf": "a" * 64},
                "continuing_claims": {"week_ending": "2026-11-28", "advance": value},
            }
            if at <= cutoff
            else {"status": "pending"}
            for slot, at, value in (("plus-1m", first, 1730000), ("plus-6m", second, 1729000))
        }

    monkeypatch.setattr(claims, "scheduled_attempts", attempts)

    def check(at):
        return verifier.review_jobless(
            tmp_path, str(day), at, "continuing_claims", "advance", date(2026, 11, 28), "1730000"
        )

    assert check(first - timedelta(microseconds=1))["status"] == "insufficient"
    assert check(second - timedelta(microseconds=1))["status"] == "supported"
    conflict = check(second)
    assert conflict["status"] == "conflict" and conflict["observed_value"] is None
    assert [item["available_at_utc"] for item in conflict["evidence"]] == [
        first.isoformat(),
        second.isoformat(),
    ]
