"""Configuration inspection; execution remains unconditionally disabled in this phase."""

from collections.abc import Hashable
from pathlib import Path
from typing import Any

import yaml
from yaml.nodes import MappingNode


class _ConfigLoader(yaml.SafeLoader):
    _merge_key = object()

    def __init__(self, stream: str | bytes) -> None:
        super().__init__(stream)
        self._checked_mappings: set[MappingNode] = set()

    def flatten_mapping(self, node: MappingNode) -> None:
        # Inspect explicit keys before SafeLoader expands inherited values.
        if node not in self._checked_mappings:
            self._checked_mappings.add(node)
            seen: set[Hashable] = set()
            for key_node, _ in node.value:
                if key_node.tag == "tag:yaml.org,2002:merge":
                    key = self._merge_key
                elif key_node.tag == "tag:yaml.org,2002:value":
                    key = key_node.value
                else:
                    key = self.construct_object(key_node)
                if not isinstance(key, Hashable):
                    continue
                if key in seen:
                    line = key_node.start_mark.line + 1
                    raise ValueError(
                        f"Duplicate configuration key {key_node.value!r} at line {line}"
                    )
                seen.add(key)
        super().flatten_mapping(node)


def parse_config(raw: str | bytes) -> dict[str, Any]:
    result = yaml.load(raw, Loader=_ConfigLoader)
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
