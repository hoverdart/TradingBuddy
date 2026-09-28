from pathlib import Path

import pytest

from tradingbuddy.config import read_config, require_strategy_execution_ready
from tradingbuddy.execution.paper import PaperExecution


def test_execution_disabled():
    config = read_config(Path("configs/experiment_v0.yaml"))
    assert config["universe"] == "TBD_BY_SCREEN"
    assert config["live_enabled"] is False
    assert config["hypotheses"]["H2_wick_rejection"]["frozen"] is False
    with pytest.raises(RuntimeError):
        require_strategy_execution_ready(config)
    with pytest.raises(RuntimeError):
        PaperExecution()
