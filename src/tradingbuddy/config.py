"""Configuration inspection; execution remains unconditionally disabled in this phase."""

from pathlib import Path
from typing import Any

import yaml


def read_config(path: Path) -> dict[str, Any]:
    result = yaml.safe_load(path.read_text())
    if not isinstance(result, dict):
        raise ValueError("configuration must be a mapping")
    return result


def require_strategy_execution_ready(config: dict[str, Any]) -> None:
    raise RuntimeError("Strategy execution is not implemented or enabled in Phases 0–1")
