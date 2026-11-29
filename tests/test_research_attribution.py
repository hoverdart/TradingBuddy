import sys
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.attribution import reconcile
from tradingbuddy.research.resting_account import run

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from attribute_xlf import observed_opportunity  # noqa: E402

D = Decimal


def test_unfilled_winner_stops_fees_and_halt_reconcile():
    cal = schedule("2026-11-30", "2026-12-04")
    days = list(cal.index.strftime("%Y-%m-%d"))
    frames, ops = [], []
    rate = D(".0006")
    expected = D(0)
    for i, (session, timing) in enumerate(cal.iterrows()):
        day = str(session.date())
        idx = pd.date_range(timing.open, timing.close, freq="min", inclusive="right")
        frame = pd.DataFrame(
            {"available_at": idx, "close": 50.0, "low": 49.90, "volume": 100}, index=idx
        )
        bid = [52, 47, 52, 41, 51][i]
        if i == 0:
            frame.loc[idx[31:60], "low"] = 50.20
            frame.loc[idx[31:60], "close"] = 50.25
        if i in (1, 2, 3):
            # Two different scheduled alternatives to the same protective sale.
            frame.loc[idx[140], ["close", "low"]] = 40 if i == 3 else 49.85
            frame.loc[idx[142], "low"] = 40 if i == 3 else 49.80
        ops.append(observed_opportunity(day, timing, frame, rate, {}, (D(50), D(bid))))
        frames.append(frame)
        expected += D(bid) * D(".9995") - D(50) * D("1.0005") - D(".02")
    account = run(cal, pd.concat(frames), set(days), rate)
    result = reconcile("fixture", ops, rate, account, expected, account["net"])
    assert result["unexplained_residual"] == 0
    assert result["unmatched"] == []
    by_key = {(r["session"], r["stage"]): r for r in result["rows"]}
    assert by_key[days[0], "one_share"]["net"] > 0
    assert by_key[days[0], "portfolio_risk"]["reason"] == "entry_expired"
    assert by_key[days[1], "stop_or_scheduled"]["stage_delta"] > 0
    assert by_key[days[2], "stop_or_scheduled"]["stage_delta"] < 0
    assert by_key[days[3], "portfolio_risk"]["reason"] == "drawdown_halt"
    assert by_key[days[4], "account_costs"]["closed"]
    assert by_key[days[4], "portfolio_risk"]["reason"] == "terminal_skip"
    with pytest.raises(ValueError, match="reconciliation"):
        reconcile("fixture", ops, rate, account, expected + D(".01"), account["net"])
