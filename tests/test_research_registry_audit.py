import json
import sys
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.data.access import RestrictedDataError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_research_registry as registry  # noqa: E402


def test_registry_revision_history_requires_the_retained_bytes(tmp_path):
    registered = "2026-11-28T22:46:33+00:00"

    def write(name, data):
        raw = json.dumps(data).encode()
        (tmp_path / name).write_bytes(raw)
        return sha256(raw).hexdigest()

    initial = write("initial.json", {"registered_utc": registered})
    prior = write("prior.json", {"registered_utc": registered, "initial_binding_sha256": initial})
    current = {
        "registered_utc": registered,
        "initial_binding_sha256": initial,
        "prior_binding_sha256": prior,
    }

    assert registry.verify_history(tmp_path, current, "initial.json", "prior.json") == {
        "initial_binding_sha256": initial,
        "prior_binding_sha256": prior,
    }
    write("initial.json", {"registered_utc": registered, "revision_note": "changed"})
    with pytest.raises(ValueError, match="differs from the binding history"):
        registry.verify_history(tmp_path, current, "initial.json", "prior.json")


def test_registry_checks_holdout_aliases_before_reading(tmp_path):
    target = tmp_path / "holdout" / "reserved.json"
    (tmp_path / "source.json").symlink_to(target)
    with pytest.raises(RestrictedDataError, match="Restricted dataset path"):
        registry.verify_hashes(tmp_path, {"source.json": "ignored"})
