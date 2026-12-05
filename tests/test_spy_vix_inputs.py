import sys
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_vix_inputs as vix  # noqa: E402


def test_opening_coverage_does_not_substitute_a_decision_day_vintage_for_an_earlier_one():
    previous = date(2019, 2, 28)
    session = date(2019, 3, 1)
    prior = vix.alfred_closes(
        b"observation_date,VIXCLS_20190228\n2019-02-28,.\n",
        day=previous,
        start=previous,
        end=session,
    )
    same_day = vix.alfred_closes(
        b"observation_date,VIXCLS_20190301\n2019-02-28,14.78\n2019-03-01,14.39\n",
        day=session,
        start=previous,
        end=session,
    )
    cboe = {previous: Decimal("14.78")}
    assert vix.opening_evidence(prior, same_day, cboe, previous, session) == {
        "prior_session_et": "2019-02-28",
        "cboe_close_present": True,
        "prior_vintage_has_required_close": False,
        "prior_vintage_close_matches_cboe": None,
        "decision_date_vintage_has_required_close": True,
        "decision_date_vintage_includes_session_close": True,
        "required_close_changed_between_vintages": None,
    }
    present = vix.opening_evidence(cboe, same_day, cboe, previous, session)
    assert present["prior_vintage_close_matches_cboe"] is True
    assert present["required_close_changed_between_vintages"] is False


def test_vix_vintage_rejects_a_nonmissing_observation_after_its_date():
    previous = date(2019, 2, 28)
    session = date(2019, 3, 1)
    with pytest.raises(ValueError, match="Invalid ALFRED VIX close"):
        vix.alfred_closes(
            b"observation_date,VIXCLS_20190228\n2019-03-01,14.39\n",
            day=previous,
            start=previous,
            end=session,
        )


def test_batched_vix_vintages_keep_late_and_revised_closes_in_their_own_columns():
    previous = date(2019, 2, 28)
    session = date(2019, 3, 1)
    later = date(2019, 3, 2)
    dates = (previous, session, later)
    body = (
        b"observation_date,VIXCLS_20190228,VIXCLS_20190301,VIXCLS_20190302\n"
        b"2019-02-28,.,14.78,14.78\n"
        b"2019-03-01,,14.38,14.39\n"
    )
    observed = vix.alfred_vintage_closes(body, dates, start=previous, end=session)
    assert observed == {
        previous: {},
        session: {previous: Decimal("14.78"), session: Decimal("14.38")},
        later: {previous: Decimal("14.78"), session: Decimal("14.39")},
    }
    with pytest.raises(ValueError, match="vintage columns"):
        vix.alfred_vintage_closes(body, dates[::-1], start=previous, end=session)
    with pytest.raises(ValueError, match="Invalid ALFRED VIX close"):
        vix.alfred_vintage_closes(
            body.replace(b"2019-03-01,,", b"2019-03-01,14.38,"), dates, start=previous, end=session
        )
