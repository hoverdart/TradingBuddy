import importlib
import os
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.access import RestrictedDataError, load_analysis, load_collection


@pytest.mark.parametrize("loader", [load_analysis, load_collection])
@pytest.mark.parametrize("route", ["direct", "parent", "symlink", "directory_symlink"])
def test_holdout_rejected_before_read(tmp_path, monkeypatch, loader, route):
    root = tmp_path / "data"
    holdout = root / "holdout"
    holdout.mkdir(parents=True)
    target = holdout / "secret.parquet"
    target.write_bytes(b"not readable")
    alias = tmp_path / "alias.parquet"
    alias.symlink_to(target)
    directory_alias = tmp_path / "linked"
    directory_alias.symlink_to(holdout, target_is_directory=True)
    path = {
        "direct": target,
        "parent": root,
        "symlink": alias,
        "directory_symlink": directory_alias,
    }[route]

    def fail(*args, **kwargs):
        pytest.fail("holdout content was opened")

    monkeypatch.setattr(pd, "read_parquet", fail)
    with pytest.raises(RestrictedDataError):
        loader(path)


def test_analysis_rejects_quarantine(tmp_path):
    path = tmp_path / "quarantine"
    path.mkdir()
    with pytest.raises(RestrictedDataError):
        load_analysis(path)


def test_runtime_audit_rejects_other_splits_and_side_effect_events(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    audit = importlib.import_module("audit_phase1_runtime_boundaries")
    data = tmp_path / "data"
    guard = audit.ReplayInputGuard(data)
    guard.active_split = "exploration"
    page = data / "approved/exploration/XLF-sip-raw/normalized/sample.parquet"
    guard.check("open", (page, "r", os.O_RDONLY))
    assert guard.reads["exploration"] == {
        "approved/exploration/XLF-sip-raw/normalized/sample.parquet"
    }

    with pytest.raises(audit.BoundaryViolation, match="outside the selected approved"):
        guard.check(
            "open", (data / "approved/validation/XLF-sip-raw/manifest.json", "r", os.O_RDONLY)
        )
    with pytest.raises(audit.BoundaryViolation, match="Holdout file open"):
        guard.check("open", (data / "holdout/manifest.json", "r", os.O_RDONLY))
    with pytest.raises(audit.BoundaryViolation, match="File write"):
        guard.check("open", (page, "w", os.O_CREAT | os.O_WRONLY))
    guard.check("socket.__new__", ())
    guard.check("socket.bind", (None, ("::1", 0)))
    with pytest.raises(audit.BoundaryViolation, match="Network audit event"):
        guard.check("socket.bind", (None, ("::", 0)))
    with pytest.raises(audit.BoundaryViolation, match="Network audit event"):
        guard.check("socket.bind", (None, ("::1", 5000)))
    with pytest.raises(audit.BoundaryViolation, match="Network audit event"):
        guard.check("socket.connect", ())
    with pytest.raises(audit.BoundaryViolation, match="Mutation or process launch"):
        guard.check("subprocess.Popen", ())
