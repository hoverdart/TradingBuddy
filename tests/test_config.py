from pathlib import Path

import pytest

from tradingbuddy.config import read_config, require_strategy_execution_ready, unresolved_fields
from tradingbuddy.execution.paper import PaperExecution


def test_execution_disabled():
    config = read_config(Path("configs/experiment_v0.yaml"))
    assert config["universe"] == ["XLF"]
    assert config["live_enabled"] is False
    assert config["hypotheses"]["H2_wick_rejection"]["frozen"] is True
    with pytest.raises(RuntimeError):
        require_strategy_execution_ready(config)
    with pytest.raises(RuntimeError):
        PaperExecution()


def test_unresolved_inventory_preserves_valid_false_and_zero_policies():
    config = {
        "live_enabled": False,
        "fee": 0,
        "frozen": False,
        "hypotheses": {"H1": {"horizon": None, "frozen": False}},
        "universe": "TBD_BY_SCREEN",
        "version": "v0.1.0-unfrozen",
        "variants": [{"seed": None}],
    }
    assert unresolved_fields(config) == [
        "frozen",
        "hypotheses.H1.horizon",
        "hypotheses.H1.frozen",
        "universe",
        "version",
        "variants[0].seed",
    ]
    assert config["hypotheses"]["H1"]["horizon"] is None


def test_resolved_inventory_never_enables_execution():
    config = {"frozen": True, "live_enabled": False, "mode": "replay"}
    assert unresolved_fields(config) == []
    with pytest.raises(RuntimeError):
        require_strategy_execution_ready(config)
