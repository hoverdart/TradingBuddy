import sys
from collections import defaultdict
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_sector_spread_funding as funding  # noqa: E402
from audit_sector_monthly_coverage import quote_checks  # noqa: E402


def quote(bid, ask, ask_lots=1):
    return {"bp": bid, "ap": ask, "bs": 1, "as": ask_lots}


def test_funding_keeps_equal_sleeves_and_checks_depth_in_both_units():
    vector = dict.fromkeys(funding.SYMBOLS, quote(19.99, 20))
    vector["XLB"] = quote(99.99, 100)
    vector["XLC"] = quote(10, 10)
    result = funding.describe_snapshot(vector)
    positions = result["equal_weight_budget_check"]
    assert positions["funded_names"] == 10
    assert positions["whole_shares"]["XLB"] == 0
    assert positions["whole_shares"]["XLC"] == 9
    assert positions["residual_cash"] == 190
    assert positions["above_historical_ask_depth"] == []
    assert positions["above_raw_ask_size"] == list(funding.SYMBOLS[1:])
    assert result["quotes"]["XLC"]["spread_bps"] == 0
    assert result["quotes"]["XLB"]["spread_bps"] == pytest.approx(1.0, rel=0.0001)


def test_later_quote_only_affects_later_audit_and_incomplete_vectors_have_no_funding():
    mark = pd.Timestamp("2019-01-02T14:32:00Z")
    first = mark + pd.Timedelta(seconds=1)
    second = mark + pd.Timedelta(seconds=2)
    records = defaultdict(list, {symbol: [(first, quote(19.99, 20))] for symbol in funding.SYMBOLS})
    records["XLB"].append((second, quote(99.99, 100)))
    coverage = quote_checks(records, mark)
    vectors = funding.quote_evidence(records, mark, coverage)
    assert vectors["1"]["equal_weight_budget_check"]["whole_shares"]["XLB"] == 4
    assert vectors["2"]["equal_weight_budget_check"]["whole_shares"]["XLB"] == 0
    assert set(vectors["4"]["quotes"]) == {"XLB"}
    assert vectors["4"]["equal_weight_budget_check"] is None
    report = funding.summarize({"2019-01-02": vectors})
    assert report["4"]["complete_quote_vectors"] == 0
    assert report["5"]["p90_spread_bps"] is None
    coverage["1"]["symbols"]["XLB"]["status"] = "missing"
    with pytest.raises(ValueError, match="disagrees"):
        funding.quote_evidence(records, mark, coverage)
