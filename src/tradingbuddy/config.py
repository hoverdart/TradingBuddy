"""Configuration inspection; execution remains unconditionally disabled in this phase."""

from pathlib import Path
from typing import Any

import yaml


def parse_config(raw: str | bytes) -> dict[str, Any]:
    result = yaml.safe_load(raw)
    if not isinstance(result, dict):
        raise ValueError("configuration must be a mapping")
    return result


def read_config(path: Path) -> dict[str, Any]:
    return parse_config(path.read_text())


def require_strategy_execution_ready(config: dict[str, Any]) -> None:
    raise RuntimeError("Strategy execution is not implemented or enabled in Phases 0–1")


def unresolved_fields(config: dict[str, Any]) -> list[str]:
    """List undecided values for review, without interpreting or changing policy.

    False is a valid policy value except for explicit registration freeze flags.
    This inventory is not an execution-readiness validator or an approval gate.
    """
    found: list[str] = []

    def visit(value: Any, path: str) -> None:
        if isinstance(value, dict):
            for key, child in value.items():
                visit(child, f"{path}.{key}" if path else str(key))
        elif isinstance(value, list):
            for index, child in enumerate(value):
                visit(child, f"{path}[{index}]")
        elif (
            value is None
            or (isinstance(value, str) and (value.startswith("TBD") or value.endswith("-unfrozen")))
            or (path.rsplit(".", 1)[-1] == "frozen" and value is False)
        ):
            found.append(path)

    visit(config, "")
    return found
