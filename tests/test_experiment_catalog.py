import json
import runpy
import sys
from hashlib import sha256
from pathlib import Path

import pytest
import yaml

from tradingbuddy.data.access import RestrictedDataError
from tradingbuddy.evaluation import ARMS, PRIMARY, SCENARIOS, SIZING_EVIDENCE_SCHEMA
from tradingbuddy.research.experiment_catalog import build_catalog


def _repository(repo):
    (repo / "reports").mkdir()
    (repo / "research").mkdir()
    (repo / "research/claims.yaml").write_text(
        yaml.safe_dump(
            {
                "entries": [
                    {
                        "claim": "C1: A time-of-day hypothesis.",
                        "date": "2026-11-05",
                        "source_url": "https://example.com/publication",
                    }
                ]
            }
        )
    )


def test_alternate_report_names_and_unlinked_archives_remain_distinct(tmp_path):
    _repository(tmp_path)
    (tmp_path / "reports/v1-range-research.md").write_text(
        "# Range research\n\nEvidence at `data/v1-range-trial/screen.json`.\n"
    )
    (tmp_path / "reports/v1-other.md").write_text("# Unresolved proposal\n")
    archive = tmp_path / "data"
    trial = archive / "v1-range-trial"
    trial.mkdir(parents=True)
    artifact = trial / "screen.json"
    contents = b'{"saved_outcome":"archive-only fixture"}'
    artifact.write_bytes(contents)
    (archive / "v1-unlinked").mkdir()
    (archive / "v1-unlinked/registration.json").write_text("{}")

    catalog = build_catalog(tmp_path, archive)
    assert catalog["summary"]["reports"] == 2
    assert catalog["summary"]["v1_archives_without_report_link"] == 1
    assert catalog["summary"]["v1_json_artifacts"] == 2
    assert catalog["v1_archives"][0] == {
        "archive_id": "v1-range-trial",
        "same_name_report": None,
        "mentioned_by_reports": ["reports/v1-range-research.md"],
        "json_artifacts": [{"name": "screen.json", "sha256": sha256(contents).hexdigest()}],
    }
    assert "archive-only fixture" not in json.dumps(catalog)
    fresh = build_catalog(tmp_path, tmp_path / "unavailable")
    assert fresh["reports"] == catalog["reports"]
    assert not fresh["archive_present"] and fresh["v1_archives"] == []


def test_catalog_reports_changes_and_protocol_only_registrations(tmp_path):
    _repository(tmp_path)
    first = tmp_path / "research/registrations/bound"
    second = tmp_path / "research/registrations/protocol"
    for folder in (first, second):
        folder.mkdir(parents=True)
        (folder / "protocol.md").write_text("# Protocol\n")
    evidence = first / "protocol.md"
    (first / "bindings.json").write_text(
        json.dumps(
            {
                "files": {
                    evidence.relative_to(tmp_path).as_posix(): sha256(
                        evidence.read_bytes()
                    ).hexdigest()
                }
            }
        )
    )

    def registrations():
        return build_catalog(tmp_path, tmp_path / "data")["registrations"]

    bound, protocol = registrations()
    assert bound["repository_binding_status"] == "verified"
    assert protocol["repository_binding_status"] == "protocol_only"
    evidence.write_text("# Updated protocol\n")
    changed, _ = registrations()
    assert changed["repository_binding_status"] == "unverified"
    assert changed["changed_bindings"] == ["research/registrations/bound/protocol.md"]


def test_opening_variant_membership_retains_exclusions_and_missing_archives(tmp_path):
    _repository(tmp_path)
    archive = tmp_path / "data"
    retained = archive / "v1-opening-multiple-variant-audit" / "audit.json"
    retained.parent.mkdir(parents=True)
    (archive / "v1-included").mkdir()
    receipt = {
        "models": [{"name": "v1-included", "saved_score": "archive-only fixture"}],
        "excluded": ["v1-excluded"],
        "summary": {"included": 1},
    }
    retained.write_text(json.dumps(receipt))
    result = build_catalog(tmp_path, archive)["opening_variant_audit"]
    assert result["included_archive_ids"] == ["v1-included"]
    assert result["excluded_archive_ids"] == ["v1-excluded"]
    assert result["missing_archive_ids"] == ["v1-excluded"]
    assert "archive-only fixture" not in json.dumps(result)

    receipt["excluded"].append("v1-included")
    retained.write_text(json.dumps(receipt))
    with pytest.raises(ValueError, match="Invalid membership"):
        build_catalog(tmp_path, archive)


def _repeatable_replay(repo: Path):
    config = repo / "configs"
    config.mkdir()
    (config / "experiment_v0.yaml").write_text("{}\n")
    (config / "risk_v0.yaml").write_text("{}\n")
    digest = sha256(b"{}\n").hexdigest()
    approval = {
        "implementation": "minute-mandate-v1",
        "approved_splits": ["exploration", "validation"],
        "snapshot_manifests": {"validation": "a" * 64},
        "experiment_sha256": digest,
        "risk_sha256": digest,
    }
    (config / "replay_approval_v1.yaml").write_text(yaml.safe_dump(approval))
    archive = repo / "data"
    archive.mkdir()
    saved = archive / "replay.json"
    report = {
        "split": "validation",
        "registration": "v0.1.0",
        "experiment_sha256": digest,
        "risk_sha256": digest,
        "execution_evidence": {
            "schema": SIZING_EVIDENCE_SCHEMA,
            "implementation": "minute-mandate-v1",
            "snapshot_manifest_sha256": approval["snapshot_manifests"]["validation"],
        },
        "scenarios": [
            {
                "hypothesis": hypothesis if arm in ("strategy", "random") else None,
                "arm": arm,
                "profit_stop": stop,
                "slippage_bps_per_side": bps,
                "primary": bps == PRIMARY,
                "saved_outcome": "archive-only fixture",
            }
            for bps in SCENARIOS
            for hypothesis, arm, stop in ARMS
        ],
    }
    saved.write_text(json.dumps(report))
    return saved, report


def test_approved_replay_inventory_must_match_the_entire_saved_scenario_matrix(tmp_path):
    _repository(tmp_path)
    saved, report = _repeatable_replay(tmp_path)

    def catalog():
        return build_catalog(tmp_path, tmp_path / "data", (saved,))

    good = catalog()
    replay = good["approved_replays"][0]
    assert len(replay["scenarios"]) == len(report["scenarios"]) == 32
    assert {row["arm"] for row in replay["scenarios"]} == {
        "cash",
        "strategy",
        "buy_and_hold",
        "random",
    }
    assert "archive-only fixture" not in json.dumps(good)

    first = report["scenarios"].pop(0)
    saved.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="missing registered scenarios"):
        catalog()
    report["scenarios"].extend((first, first))
    saved.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="disagrees with the registered matrix"):
        catalog()
    report["scenarios"].pop()
    report["execution_evidence"]["snapshot_manifest_sha256"] = "b" * 64
    saved.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="source metadata disagrees"):
        catalog()


def test_research_catalog_does_not_follow_holdout_aliases(tmp_path):
    _repository(tmp_path)
    archive = tmp_path / "data"
    trial = archive / "v1-trial"
    trial.mkdir(parents=True)
    (trial / "screen.json").symlink_to(archive / "holdout" / "reserved.json")
    with pytest.raises(RestrictedDataError, match="Restricted dataset path"):
        build_catalog(tmp_path, archive)


def test_catalog_html_embeds_the_same_inert_inventory_and_local_roots(
    tmp_path, monkeypatch, capsys
):
    from tradingbuddy.research import experiment_catalog

    _repository(tmp_path)
    (tmp_path / "reports/v1-local.md").write_text("# </script><em>Trial</em>\n")
    archive = tmp_path / "archive with spaces"
    archive.mkdir()
    catalog = build_catalog(tmp_path, archive)
    monkeypatch.setattr(experiment_catalog, "build_catalog", lambda *args: catalog)
    command = Path(__file__).resolve().parents[1] / "scripts/catalog_research_experiments.py"
    arguments = [str(command), "--archive-root", str(archive)]

    monkeypatch.setattr(sys, "argv", arguments)
    runpy.run_path(str(command), run_name="__main__")
    assert json.loads(capsys.readouterr().out) == catalog

    monkeypatch.setattr(sys, "argv", [*arguments, "--format", "html"])
    runpy.run_path(str(command), run_name="__main__")
    html = capsys.readouterr().out
    assert "<em>Trial</em>" not in html
    payload = json.loads(html.split('id="catalog-data">', 1)[1].split("</script>", 1)[0])
    assert payload == {
        "catalog": catalog,
        "repository_url": command.parents[1].as_uri() + "/",
        "archive_url": archive.resolve().as_uri() + "/",
    }
