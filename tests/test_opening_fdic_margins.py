import sys
from pathlib import Path

import pytest
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_fdic_margins as fdic  # noqa: E402


def page(text, *, released="August 26, 2025"):
    return BeautifulSoup(f'<div class="news-date">{released}</div>{text}', "html.parser")


def test_overview_direction_cannot_replace_concordant_release_and_briefing():
    overview = page("<p>The industry net interest margin was stable, down just 1 basis point.</p>")
    release = page(
        "<p>The community bank net interest margin increased 16 basis points to 3.62 percent.</p>"
        "<p>The net interest margin (NIM) was flat, up by one basis point to 3.26 percent.</p>"
    )
    briefing = page(
        "<p>The industry’s NIM increased to 3.26 percent, up 1 basis point from the prior quarter"
        " and up 6 basis points from the year-ago quarter.</p>"
    )

    result = fdic.reconcile(overview, release, briefing)

    assert result["overview_disagrees"]
    assert result["published_qoq_basis_points"] == 1
    assert result["overview_qoq_basis_points"] == -1
    assert result["implied_prior_margin_percent"] == "3.25"
    assert result["publisher_intraday_release_clock"] is None
    assert result["historical_local_receipt_clock"] is None


def test_margin_reconciliation_requires_same_date_direction_and_level():
    overview = page("")
    briefing = page("<p>The industry’s NIM rose 5 basis points to 3.39 percent.</p>")
    unquantified = page(
        "<p>The net interest margin rose from the previous quarter to 3.39 percent.</p>"
    )
    assert fdic.reconcile(overview, unquantified, briefing)["press_qoq_basis_points"] is None

    with pytest.raises(ValueError, match="dates disagree"):
        fdic.reconcile(overview, page(str(unquantified.p), released="August 27, 2025"), briefing)
    for statement in (
        "The net interest margin fell to 3.39 percent.",
        "The net interest margin rose 4 basis points to 3.39 percent.",
        "The net interest margin rose 5 basis points to 3.38 percent.",
    ):
        with pytest.raises(ValueError, match="margin figures disagree"):
            fdic.reconcile(overview, page(f"<p>{statement}</p>"), briefing)
