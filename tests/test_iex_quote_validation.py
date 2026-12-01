import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import evaluate_iex_huber_quote as validation  # noqa: E402


def test_selection_is_logged_even_when_exit_quote_is_missing(tmp_path, monkeypatch):
    complete, incomplete = "2026-02-02", "2026-02-03"
    present = {"coverage": {"250": {"status": "present"}}}
    missing = {"coverage": {"250": {"status": "no_observation"}}}
    coverage = {
        "sessions": {
            day: {
                "full_session": True,
                "missing_bar_inputs": [],
                "quotes": {"entry": present, "exit": exit_quote},
            }
            for day, exit_quote in ((complete, present), (incomplete, missing))
        }
    }
    fit = {
        "center": [0] * 10,
        "scale": [1] * 10,
        "coef": [0] * 10,
        "intercept": 1,
    }
    monkeypatch.setattr(
        validation, "features", lambda *_: {complete: (0,) * 5, incomplete: (0,) * 5}
    )

    def price(_, record, field):
        assert record is present
        return Decimal("50")

    monkeypatch.setattr(validation, "selected_price", price)
    result = validation.quote_outcomes(tmp_path, fit, coverage, {"XLF": None, "SPY": None}, None)
    assert result["comparison"]["selected"] == 1
    assert result["comparison"]["covered"] == 1
    assert result["opportunities"][incomplete] == {
        "selected": True,
        "missing_quote_marks": ["exit"],
    }
