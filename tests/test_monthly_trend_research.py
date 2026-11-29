import numpy as np
import pandas as pd
import pytest

from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.monthly import Market, decisions, paired_blocks, simulate


def fixture(start="2019-02-01", end="2020-04-30"):
    idx = schedule(start, end).index.tz_localize(None)
    raw = pd.DataFrame(100.0, index=idx, columns=["SPY", "IEF", "GLD", "DBC"])
    return Market(raw, raw.copy(), raw.copy(), pd.Series(1.0, index=idx), raw * 0 + 1, raw * 0, {})


def test_month_end_holiday_leap_and_late_inception():
    m = fixture()
    m.closes.loc["2020-02-28", "SPY"] = 101
    m.closes.loc[:"2019-03-01", "GLD"] = np.nan
    signal = decisions(m).loc["2020-03"]
    assert signal.SPY == 1.01 and signal.IEF == 1 and np.isnan(signal.GLD)
    assert m.closes.loc["2020-02"].index[-1].day == 28


def test_ex_date_precedes_opening_trade_and_payment():
    m = fixture()
    d = pd.Timestamp("2020-04-01")
    m.dividends.at[d, "SPY"] = 2.0
    m.payments[d, "SPY"] = pd.Timestamp("2020-04-03")
    weights = pd.DataFrame(
        [[1, 0, 0, 0], [0, 1, 0, 0]], index=pd.period_range("2020-03", "2020-04", freq="M")
    )
    arm = simulate(m, "2020-03-01", "2020-04-30", weights, 0, 1000.0)
    by_day = {r["date"]: r for r in arm["daily"]}
    assert by_day["2020-03-02"]["shares"] == [10, 0, 0, 0]
    assert by_day["2020-04-01"]["receivable"] == 20
    assert by_day["2020-04-03"]["cash"] == 20 and arm["ending_wealth"] == 1020
    assert paired_blocks(arm, arm, 1000, 1, 6) == [0.0, 0.0, 0.0]
    m.fills.at[d, "SPY"] = np.nan
    with pytest.raises(ValueError, match="Missing executable"):
        simulate(m, "2020-03-01", "2020-04-30", weights, 3, 1000.0)


def test_split_and_interest_counted_once():
    m = fixture()
    m.closes.loc["2020-03-04":, "SPY"] = 50.0
    m.splits.at[pd.Timestamp("2020-03-04"), "SPY"] = 2
    m.cash_factor.at[pd.Timestamp("2020-03-05")] = 1.01
    w = pd.DataFrame([[0.5, 0, 0, 0]], index=pd.period_range("2020-03", periods=1, freq="M"))
    result = simulate(m, "2020-03-01", "2020-03-31", w, 0, 1000.0)
    assert result["ending_wealth"] == 1005 and result["cash_interest"] == pytest.approx(5.0)
    assert decisions(m).loc["2020-04", "SPY"] == pytest.approx(1 / 1.01)


def test_all_arms_freeze_weights_and_reserved_publication(tmp_path, monkeypatch):
    import importlib
    import json
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    runner = importlib.import_module("monthly_trend")
    cfg = dict(
        runner.CFG, development=["2020-03-01", "2020-03-31"], reserved=["2020-04-01", "2020-04-30"]
    )
    monkeypatch.setattr(runner, "CFG", cfg)
    monkeypatch.setattr(runner, "OUT", tmp_path)
    monkeypatch.setattr(runner, "BASE", tmp_path)
    for name in ("development", "reserved"):
        (tmp_path / (name + ".json")).write_text(name)

    m = fixture()
    m.closes.at[pd.Timestamp("2020-02-28"), "SPY"] = 101.0
    monkeypatch.setattr(
        runner,
        "market_data",
        lambda split: (m, {split: runner.sha256(tmp_path / (split + ".json"))}, []),
    )
    with pytest.raises(ValueError, match="remain sealed"):
        runner.evaluate("reserved")
    runner.evaluate("development")
    weights_path = tmp_path / "development-weights.json"
    weights = weights_path.read_bytes()
    runner.evaluate("reserved")
    report = json.loads((tmp_path / "reserved-results.json").read_bytes())
    arms = report["scenarios"]["3"]
    assert all(arms[k]["months"] == 1 for k in ("timing", "matched", "invested", "cash"))
    assert arms["cash"]["costs"] == 0 and arms["invested"]["costs"] > 0
    assert weights == weights_path.read_bytes()
    monkeypatch.setattr(runner, "market_data", lambda *_: pytest.fail("Repeated reserved scoring"))
    runner.evaluate("reserved")
    weights_path.write_bytes(weights + b" ")
    with pytest.raises(ValueError, match="weights changed"):
        runner.evaluate("reserved")


def test_memorial_day_month_end_executes_june_first():
    m = fixture("2020-04-01", "2021-06-30")
    m.closes.at[pd.Timestamp("2021-05-28"), "GLD"] = 102
    score = decisions(m)
    assert pd.Timestamp("2021-05-31") not in m.closes.index
    assert score.loc["2021-06", "GLD"] == 1.02
    arm = simulate(m, "2021-06-01", "2021-06-30", (score > 1).astype(float) / 4, 3, 1000)
    assert arm["daily"][0]["date"] == "2021-06-01" and arm["daily"][0]["shares"][2] > 0
