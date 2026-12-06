import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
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
