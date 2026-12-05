import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_treasury_curve as treasury  # noqa: E402


def feed(*rows, next_link=False):
    entries = []
    for day, two_year, ten_year in rows:
        entries.append(
            "<entry><content><m:properties>"
            f"<d:NEW_DATE>{day}T00:00:00</d:NEW_DATE>"
            f"<d:BC_2YEAR>{two_year}</d:BC_2YEAR>"
            f"<d:BC_10YEAR>{ten_year}</d:BC_10YEAR>"
            "</m:properties></content></entry>"
        )
    continuation = '<link rel="next" href="/more"/>' if next_link else ""
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices" '
        'xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">'
        + continuation
        + "".join(entries)
        + "</feed>"
    ).encode()


def test_coverage_requires_both_maturities_on_the_same_earlier_day():
    rows = treasury.treasury_rows(
        feed(
            ("2025-02-14", "1.0", "2.0"),
            ("2025-02-18", "1.0", ""),
            ("2025-02-19", "", "2.0"),
            ("2025-02-20", "1.0", "2.0"),
        ),
        date(2025, 2, 1),
    )
    tuesday, wednesday, thursday, friday = (date(2025, 2, day) for day in range(18, 22))
    result = treasury.coverage(
        [tuesday, wednesday, thursday, friday],
        {tuesday: date(2025, 2, 14), wednesday: tuesday, thursday: wednesday, friday: thursday},
        rows,
    )
    assert result["both_maturities_on_previous_equity_session"] == 2
    assert result["previous_equity_session_pairs_by_curve_inputs"] == {
        "before_six_week_bill": 1,
        "with_six_week_bill": 1,
    }
    assert result["openings_with_an_earlier_treasury_pair"] == 4
    assert result["calendar_exceptions"] == [
        {
            "opening_session_et": "2025-02-19",
            "previous_equity_session_et": "2025-02-18",
            "previous_equity_session_maturities_missing": ["10y"],
            "latest_earlier_treasury_pair_date": "2025-02-14",
        },
        {
            "opening_session_et": "2025-02-20",
            "previous_equity_session_et": "2025-02-19",
            "previous_equity_session_maturities_missing": ["2y"],
            "latest_earlier_treasury_pair_date": "2025-02-14",
        },
    ]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (feed(("2025-02-18", "1", "2"), ("2025-02-18", "1", "2")), "duplicate"),
        (feed(("2025-03-03", "1", "2")), "Unexpected"),
        (feed(("2025-02-18", "1", "NaN")), "Invalid Treasury 10y"),
        (feed(("2025-02-18", "1", "2"), next_link=True), "unpaginated"),
    ],
)
def test_monthly_export_fails_closed_on_wrong_or_incomplete_response(body, error):
    with pytest.raises(ValueError, match=error):
        treasury.treasury_rows(body, date(2025, 2, 1))


def test_monthly_requests_stop_at_the_last_historical_month():
    months = list(treasury.month_starts(date(2025, 12, 20), date(2026, 2, 2)))
    assert [treasury.month_params(month)["field_tdr_date_value_month"] for month in months] == [
        "202512",
        "202601",
        "202602",
    ]
