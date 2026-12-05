import json
import sys
from gzip import compress
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.data.access import RestrictedDataError
from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.snapshots import fetch_snapshot

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_iex_registered_inputs as iex_inputs  # noqa: E402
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


def test_iex_leaf_requires_bound_request_and_original_response_from_its_normalized_page(tmp_path):
    root = tmp_path.resolve()
    archive = Path("data/quarantine/registered-iex/quotes")
    params = {
        "symbols": "XLF",
        "feed": "iex",
        "start": "2026-09-25T14:02:00+00:00",
        "end": "2026-09-25T14:02:05+00:00",
        "sort": "asc",
        "limit": 10000,
    }
    roles = ["iex_entry"]
    response = {
        "quotes": {"XLF": [{"t": "2026-09-25T14:02:01Z", "bp": 40, "ap": 41, "bs": 1, "as": 1}]},
        "next_page_token": None,
    }

    class ArchivedSource:
        def pages(self, kind, request):
            assert kind == "quotes" and request == params
            yield Page(json.dumps(response).encode(), response, request, "2026-09-26T00:00:00Z")

    snapshot = fetch_snapshot(ArchivedSource(), root / archive, "quotes", params, roles=roles)
    manifest_path = snapshot / "manifest.json"
    manifest = json.loads(manifest_path.read_bytes())
    evidence = {"snapshot": str(snapshot.relative_to(root)), "checksum": manifest["checksum"]}

    def audit(request=params):
        return iex_inputs.snapshot_frame(
            root, archive, evidence, kind="quotes", request=request, roles=roles
        )

    frame, pages = audit()
    assert len(frame) == pages == 1
    with pytest.raises(ValueError, match="disagrees with the registered request"):
        audit({**params, "end": "2026-09-25T14:02:06+00:00"})

    # Even self-consistent file checksums cannot relink a normalized page to other source bytes.
    response["quotes"]["XLF"][0]["ap"] = 42
    original = "raw/000000.json.gz"
    raw = compress(json.dumps(response).encode(), mtime=0)
    (snapshot / original).write_bytes(raw)
    manifest["checksums"][original] = sha256(raw).hexdigest()
    manifest["checksum"] = sha256(
        json.dumps(manifest["checksums"], sort_keys=True).encode()
    ).hexdigest()
    evidence["checksum"] = manifest["checksum"]
    manifest_path.write_text(json.dumps(manifest))
    with pytest.raises(ValueError, match="rows disagree with their source page"):
        audit()
