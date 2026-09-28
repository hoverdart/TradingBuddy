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
