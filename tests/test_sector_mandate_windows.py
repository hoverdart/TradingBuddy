import json
import sys
from datetime import date
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sector_mandate_windows as mandate  # noqa: E402


def test_change_after_friday_close_classifies_monday_as_post_change():
    friday, monday = date(2018, 9, 21), date(2018, 9, 24)
    decision = date(2018, 10, 1)
    assert mandate.interval_marks((friday, monday), decision, friday, monday) == {
        "pre_change_marks": 1,
        "post_change_marks": 1,
        "spans_change": True,
    }
    assert not mandate.interval_marks((monday,), decision, friday, monday)["spans_change"]
    assert not mandate.interval_marks((friday,), decision, friday, monday)["spans_change"]


def test_formation_rejects_repeated_marks_and_future_observations():
    friday, monday = date(2018, 9, 21), date(2018, 9, 24)
    with pytest.raises(ValueError, match="Unordered formation marks"):
        mandate.interval_marks((friday, friday), monday, friday, monday)
    with pytest.raises(ValueError, match="relative to decision"):
        mandate.interval_marks((friday, monday), monday, friday, monday)
    with pytest.raises(ValueError, match="regime boundary"):
        mandate.interval_marks((date(2018, 9, 22),), monday, friday, monday)


def test_edgar_filing_acceptance_is_distinct_from_the_report_period():
    selected = list(mandate.FILINGS.values())
    recent = {
        "accessionNumber": [row[0] for row in selected],
        "form": [row[1] for row in selected],
        "reportDate": [row[2] for row in selected],
        "primaryDocument": [row[3] for row in selected],
        "acceptanceDateTime": ["2018-08-28T14:25:02Z"] * len(selected),
    }
    payload = {"cik": "1064641", "filings": {"recent": recent}}
    june = mandate.filing_metadata(json.dumps(payload))["june_holdings"]
    assert june["report_date"] == "2018-06-30"
    assert june["edgar_accepted_at_utc"] == "2018-08-28T14:25:02+00:00"
    recent["primaryDocument"][1] = "wrong.htm"
    with pytest.raises(ValueError, match="Unexpected EDGAR metadata"):
        mandate.filing_metadata(json.dumps(payload))
