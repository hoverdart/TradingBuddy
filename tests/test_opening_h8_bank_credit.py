import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_h8_bank_credit as audit  # noqa: E402


def release_html():
    weeks = ("Dec 11", "Dec 18", "Dec 25", "Jan 01")
    headings = "".join(
        f'<th headers="h8t2a10" id="week{number}">{week}</th>' for number, week in enumerate(weeks)
    )

    def row(number, label, values):
        cells = "".join(
            f'<td headers="h8t2a10 week{index}">{value}</td>' for index, value in enumerate(values)
        )
        return f'<tr><th id="h8t2r{number}b">{label}</th><td>100.0</td>{cells}</tr>'

    loans = row(10, "Commercial and industrial loans", ("2,790.1", "2,791.2", "2,792.3", "2,793.4"))
    deposits = row(34, "Deposits", ("17,790.1", "17,791.2", "17,792.3", "17,793.4"))
    title = "Table 2. Assets and Liabilities of Commercial Banks in the United States"
    return f"""
    <div class="dates">Release Date: January 10, 2025</div>
    <div class="data-table">
      <span class="tableunit">Seasonally adjusted, billions of dollars.</span>
      <table id="h8t2" title="{title}">
        <thead><tr>{headings}</tr></thead>
        <tbody>{loans}{deposits}</tbody>
      </table>
    </div>
    """


def test_table_binds_weekly_rows_across_new_year_without_using_monthly_values():
    weeks = audit.board_weeks(release_html(), date(2025, 1, 10))
    assert tuple(weeks) == (
        date(2024, 12, 11),
        date(2024, 12, 18),
        date(2024, 12, 25),
        date(2025, 1, 1),
    )
    assert weeks[date(2025, 1, 1)] == {
        "commercial_and_industrial_loans": Decimal("2793.4"),
        "deposits": Decimal("17793.4"),
    }
    with pytest.raises(ValueError, match="units"):
        audit.board_weeks(release_html().replace("billions", "millions"), date(2025, 1, 10))
    with pytest.raises(ValueError, match="Wednesday columns"):
        audit.board_weeks(release_html().replace("Dec 25", "Dec 24"), date(2025, 1, 10))


def test_openings_exclude_same_day_editions_and_revisions_use_the_prior_first_print():
    first, next_release = date(2025, 1, 3), date(2025, 1, 10)
    earlier_week = date(2024, 12, 25)
    original = {
        "commercial_and_industrial_loans": Decimal("2792.3"),
        "deposits": Decimal("17792.1"),
    }
    editions = {
        first: ({earlier_week: original}, "first-edition"),
        next_release: (audit.board_weeks(release_html(), next_release), "next-edition"),
    }
    evidence = audit.release_evidence(editions)
    assert evidence[next_release]["previous_week_first_release_et"] == first.isoformat()
    assert evidence[next_release]["revised_legs_since_previous_week_first_release"] == ["deposits"]
    coverage = audit.opening_coverage(
        schedule("2025-01-10", "2025-01-13"),
        {"start": "2025-01-10", "end": "2025-01-13"},
        tuple(editions),
        evidence,
    )
    assert coverage["openings"]["2025-01-10"]["board_release_date_et"] == first.isoformat()
    assert coverage["openings"]["2025-01-13"]["board_release_date_et"] == next_release.isoformat()
    assert coverage["summary"]["same_day_releases_excluded_at_full_sessions"] == 1
