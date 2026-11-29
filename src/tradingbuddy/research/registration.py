"""Immutable bindings and idempotent publication for offline experiments."""

import json
from pathlib import Path

from tradingbuddy.data.snapshots import sha256, write_json


def verify_bindings(repo: Path, identifier: str) -> dict:
    directory = repo / "research/registrations" / identifier
    record = json.loads((directory / "bindings.json").read_bytes())
    for name, expected in record["files"].items():
        if sha256(repo / name) != expected:
            raise ValueError(f"Changed registered file: {name}")
    return record


def publish(path: Path, payload) -> None:
    serial = json.loads(json.dumps(payload, default=str, allow_nan=False))
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        write_json(path, serial)
    except FileExistsError:
        if json.loads(path.read_bytes()) != serial:
            raise ValueError(f"Changed inputs or result at {path}") from None
