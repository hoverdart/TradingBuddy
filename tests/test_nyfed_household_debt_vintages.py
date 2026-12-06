import importlib
from pathlib import Path

import pytest


@pytest.fixture
def audit(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_nyfed_household_debt_vintages")


def test_advisory_gates_the_public_clock_on_the_correct_quarter_and_date(audit):
    edition = audit.EDITIONS[1]
    advisory = (
        b"<p>The New York Fed will release its Q2 2025 Household Debt and Credit Report "
        b"on Tuesday, August 5 at 11:00 AM ET.</p>"
        b"<p>The press call begins at 9:30 AM ET.</p>"
    )
    assert audit.scheduled_clock(advisory, edition).isoformat() == "2025-08-05T15:00:00+00:00"
    with pytest.raises(ValueError, match="does not confirm"):
        audit.scheduled_clock(advisory.replace(b"at 11:00", b"at 9:30"), edition)
    with pytest.raises(ValueError, match="does not confirm"):
        audit.scheduled_clock(advisory.replace(b"Q2 2025", b"Q1 2025"), edition)


def test_reader_checks_the_same_edition_year_ago_flow_table_and_units(audit):
    edition = audit.EDITIONS[1]
    release = b"""
    <div class="ts-contact-info">August 05, 2025</div>
    <p>Flow into Serious Delinquency (90 days or more delinquent)</p>
    <table>
      <tr><th>Category</th><th>Q2 2024</th><th>Q2 2025</th></tr>
      <tr><td>Auto Loan Debt</td><td>2.90%</td><td>2.95%</td></tr>
      <tr><td>Credit Card Debt</td><td>7.00%</td><td>6.99%</td></tr>
    </table>
    <p>Rates represent annualized shares of balances transitioning into delinquency.</p>
    """
    assert audit.parse_release(release, edition) == {
        "auto_loans": {"prior_year_percent": "2.90", "current_percent": "2.95"},
        "credit_cards": {"prior_year_percent": "7.00", "current_percent": "6.99"},
    }
    with pytest.raises(ValueError, match="same-quarter comparison"):
        audit.parse_release(release.replace(b"Q2 2024", b"Q1 2025"), edition)
    with pytest.raises(ValueError, match="annualized"):
        audit.parse_release(release.replace(b"annualized", b"quarterly"), edition)
    with pytest.raises(ValueError, match="release date"):
        audit.parse_release(release.replace(b"August 05", b"August 06"), edition)
