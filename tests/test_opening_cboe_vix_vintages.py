import sys
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_cboe_vix_vintages as audit  # noqa: E402


def test_first_decision_using_new_strike_method_follows_the_first_updated_close():
    monday = audit.FIRST_UPDATED_CLOSE
    friday = monday - timedelta(days=3)
    tuesday = monday + timedelta(days=1)
    close = Decimal("17.34")
    histories = {name: {friday: close, monday: close} for name in audit.HISTORIES}
    versions = {
        monday - timedelta(days=1): {friday: close},
        monday: {friday: close},
        tuesday: {monday: close},
    }

    old = audit.opening_check(monday, friday, histories, versions)
    new = audit.opening_check(tuesday, monday, histories, versions)
    assert old["strike_selection_method"] == "original"
    assert new["strike_selection_method"] == "updated"
    assert old["prior_vintage_has_required_close"]
    assert not new["prior_vintage_has_required_close"]
    assert new["opening_vintage_vix_matches_cboe"]


def test_opening_date_observation_does_not_repair_a_missing_prior_session():
    opened = date(2026, 4, 7)
    preceding = opened - timedelta(days=1)
    earlier = preceding - timedelta(days=3)
    close = Decimal("21.65")
    histories = {name: {preceding: close} for name in audit.HISTORIES}
    result = audit.opening_check(
        opened, preceding, histories, {preceding: {earlier: close}, opened: {opened: close}}
    )
    assert result["cboe_close_present"] and result["cboe_vix9d_close_present"]
    assert not result["decision_date_vintage_has_required_close"]
    assert result["decision_date_vintage_includes_session_close"]
    assert result["opening_vintage_vix_matches_cboe"] is None
    with pytest.raises(ValueError, match="preceding session"):
        audit.opening_check(opened, opened, histories, {})


@pytest.mark.parametrize("single_has_future_row", (True, False))
def test_batch_future_rows_require_an_independent_single_vintage(
    monkeypatch, tmp_path, single_has_future_row
):
    opened = date(2026, 4, 7)
    vintage = opened - timedelta(days=1)
    observed = vintage - timedelta(days=1)

    def archive(path, url, params, **_options):
        if params["vintage_date"] == str(vintage):
            late = f"{opened},23.45\n" if single_has_future_row else ""
            raw = f"observation_date,VIXCLS_{vintage:%Y%m%d}\n{observed},21.65\n{late}"
        else:
            raw = (
                f"observation_date,VIXCLS_{vintage:%Y%m%d},VIXCLS_{opened:%Y%m%d}\n"
                f"{observed},21.65,21.65\n{opened},23.45,23.45\n"
            )
        return raw.encode(), path.name

    monkeypatch.setattr(audit, "archived_response", archive)
    versions, receipts, reviews = audit.vintage_history(tmp_path, (opened,))
    assert len(receipts) == 2
    assert versions[opened][opened] == Decimal("23.45")
    assert reviews[str(vintage)] == {
        "batch_future_observation_dates": [str(opened)],
        "single_future_observation_dates": [str(opened)] if single_has_future_row else [],
        "past_observations_agree": True,
        "quarantined": single_has_future_row,
    }
    assert versions[vintage] == ({} if single_has_future_row else {observed: Decimal("21.65")})
