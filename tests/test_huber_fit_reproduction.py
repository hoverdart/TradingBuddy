import sys
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.data.access import RestrictedDataError

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from rebuild_huber_fit import bound_json  # noqa: E402


def test_training_input_must_match_registered_bytes(tmp_path):
    path = tmp_path / "quotes.json"
    original = b'[{"date": "2024-09-27"}]'
    path.write_bytes(original)
    expected = sha256(original).hexdigest()
    assert bound_json(path, expected) == [{"date": "2024-09-27"}]

    path.write_bytes(b"changed bytes")
    with pytest.raises(ValueError, match="Changed training input"):
        bound_json(path, expected)


def test_training_refuses_holdout_alias_before_open(tmp_path, monkeypatch):
    holdout = tmp_path / "holdout"
    holdout.mkdir()
    alias = tmp_path / "training-quotes.json"
    alias.symlink_to(holdout / "quotes.json")

    def fail_if_opened(_):
        pytest.fail("Training tried to read a holdout alias")

    monkeypatch.setattr(Path, "read_bytes", fail_if_opened)
    with pytest.raises(RestrictedDataError):
        bound_json(alias, "0" * 64)
