"""Inventory documented experiments and retained evidence without running strategies."""

import json
import re
from hashlib import sha256
from pathlib import Path

import yaml

from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import sha256 as file_sha256
from tradingbuddy.evaluation import (
    ARMS,
    ENTRY_EVIDENCE_SCHEMA,
    EXECUTION_EVIDENCE_SCHEMA,
    PRIMARY,
    SCENARIOS,
    SIZING_EVIDENCE_SCHEMA,
    TREND_ARMS,
)

V1_ID = r"v1-[a-z0-9]+(?:-[a-z0-9]+)*"
ARTIFACT_MENTION = re.compile(rf"(?<![a-zA-Z0-9_.-])data/({V1_ID})(?=[/`)\s]|$)")
HEADING = re.compile(r"^# (.+)$", re.MULTILINE)
LEAD_ID = re.compile(r"^C[1-9][0-9]*(?=[:\s])")
APPROVAL = Path("configs/replay_approval_v1.yaml")
REPLAY_CONFIGS = {"experiment_sha256": "experiment_v0.yaml", "risk_sha256": "risk_v0.yaml"}
REGISTERED_ROOTS = {"configs", "reports", "research", "scripts", "src", "tests", "uv.lock"}
REPLAY_SCHEMAS = {EXECUTION_EVIDENCE_SCHEMA, ENTRY_EVIDENCE_SCHEMA, SIZING_EVIDENCE_SCHEMA}
OPENING_VARIANT_AUDIT = Path("v1-opening-multiple-variant-audit/audit.json")


def _local(root: Path, path: Path) -> Path:
    resolved = _check(path, collection=True)
    if resolved != path or not resolved.is_relative_to(root):
        raise ValueError(f"Catalog path must stay inside its declared root without aliases: {path}")
    return resolved


def _read(repo: Path, path: Path) -> bytes:
    return _local(repo, path).read_bytes()


def _document(repo: Path, path: Path) -> tuple[dict, str]:
    raw = _read(repo, path)
    body = raw.decode("utf-8")
    heading = HEADING.search(body)
    return {
        "path": path.relative_to(repo).as_posix(),
        "title": heading[1].strip() if heading else path.stem,
        "sha256": sha256(raw).hexdigest(),
    }, body


def _registration(repo: Path, folder: Path) -> dict:
    protocol, _ = _document(repo, folder / "protocol.md")
    binding = _local(repo, folder / "bindings.json")
    row = {"registration_id": folder.name, "protocol": protocol}
    if not binding.exists():
        return {**row, "repository_binding_status": "protocol_only"}
    raw = binding.read_bytes()
    files = json.loads(raw)["files"]
    if not isinstance(files, dict) or not files:
        raise ValueError(f"Registration has no repository binding entries: {folder.name}")
    missing, changed = [], []
    for name, digest in sorted(files.items()):
        relative = Path(name)
        if (
            relative.is_absolute()
            or not relative.parts
            or relative.parts[0] not in REGISTERED_ROOTS
        ):
            raise ValueError(
                f"Registration binding falls outside the repository source scope: {name}"
            )
        path = _local(repo, repo / relative)
        if not path.is_file():
            missing.append(name)
        elif file_sha256(path) != digest:
            changed.append(name)
    return {
        **row,
        "binding_sha256": sha256(raw).hexdigest(),
        "repository_binding_status": "unverified" if missing or changed else "verified",
        "bound_files": len(files),
        "missing_bindings": missing,
        "changed_bindings": changed,
    }


def _proposal(repo: Path, path: Path) -> dict:
    raw = _read(repo, path)
    proposal = json.loads(raw)
    if proposal["proposal_id"] != path.stem:
        raise ValueError(f"Proposal ID differs from its filename: {path.name}")
    return {
        "proposal_id": proposal["proposal_id"],
        "lead_id": proposal["lead_id"],
        "kind": proposal["kind"],
        "authored_at": proposal["authored_at"],
        "path": path.relative_to(repo).as_posix(),
        "sha256": sha256(raw).hexdigest(),
    }


def _leads(repo: Path) -> list[dict]:
    notebook = Path("research/claims.yaml")
    content = yaml.safe_load(_read(repo, repo / notebook))
    leads = {}
    for entry in content["entries"]:
        match = LEAD_ID.match(entry["claim"])
        if match is None or match[0] in leads:
            raise ValueError("Expected a unique lead ID at the start of each research claim")
        leads[match[0]] = {
            "lead_id": match[0],
            "recorded_date": entry["date"],
            "claim": entry["claim"],
            "source_url": entry["source_url"],
        }
    return list(leads.values())


def _artifacts(
    archive: Path, reports: dict[str, dict], mentions: dict[str, list[str]]
) -> list[dict]:
    rows = []
    for path in sorted(archive.glob("v1-*")):
        if re.fullmatch(V1_ID, path.name) is None or not _local(archive, path).is_dir():
            continue
        files = []
        for file in sorted(path.glob("*.json")):
            if _local(archive, file).is_file():
                files.append({"name": file.name, "sha256": file_sha256(file)})
        rows.append(
            {
                "archive_id": path.name,
                "same_name_report": reports.get(path.name, {}).get("path"),
                "mentioned_by_reports": mentions.get(path.name, []),
                "json_artifacts": files,
            }
        )
    return rows


def _opening_variant_cohort(archive: Path, known: set[str]) -> dict | None:
    path = _local(archive, archive / OPENING_VARIANT_AUDIT)
    if not path.exists():
        return None
    raw = path.read_bytes()
    receipt = json.loads(raw)
    included = [row["name"] for row in receipt["models"]]
    excluded = receipt["excluded"]
    if not isinstance(excluded, list):
        raise ValueError("Invalid exclusions in the retained opening-variant audit")
    members = [*included, *excluded]
    if (
        len(included) != receipt["summary"]["included"]
        or any(not isinstance(name, str) or re.fullmatch(V1_ID, name) is None for name in members)
        or len(set(members)) != len(members)
    ):
        raise ValueError("Invalid membership in the retained opening-variant audit")
    return {
        "archive_path": OPENING_VARIANT_AUDIT.as_posix(),
        "sha256": sha256(raw).hexdigest(),
        "included_archive_ids": sorted(included),
        "excluded_archive_ids": sorted(excluded),
        "missing_archive_ids": sorted(set(members) - known),
    }


def _replay(path: Path, archive: Path, approval: dict) -> dict:
    if path.suffix != ".json":
        raise ValueError("Catalog replay must be a saved JSON report")
    raw = _local(archive, path).read_bytes()
    report = json.loads(raw)
    split = report["split"]
    registration = report["registration"]
    arms = {"v0.1.0": ARMS, "v1-slower-trend-challenger": TREND_ARMS}.get(registration)
    evidence = report["execution_evidence"]
    if (
        arms is None
        or split not in ("exploration", "validation")
        or split not in approval["approved_splits"]
        or evidence["schema"] not in REPLAY_SCHEMAS
        or evidence["implementation"] != approval["implementation"]
        or evidence["snapshot_manifest_sha256"] != approval["snapshot_manifests"][split]
        or any(report[key] != approval[key] for key in REPLAY_CONFIGS)
    ):
        raise ValueError("Saved replay registration or source metadata disagrees with the approval")

    expected = {
        (hypothesis if arm in {"strategy", "random"} else None, arm, stop, bps)
        for hypothesis, arm, stop in arms
        for bps in SCENARIOS
    }
    scenarios = []
    for row in report["scenarios"]:
        identity = (row["hypothesis"], row["arm"], row["profit_stop"], row["slippage_bps_per_side"])
        if (
            type(identity[2]) is not bool
            or type(identity[3]) is not int
            or identity not in expected
            or row["primary"] is not (identity[3] == PRIMARY)
        ):
            raise ValueError("Saved replay scenario grid disagrees with the registered matrix")
        expected.remove(identity)
        hypothesis, arm, profit_stop, slippage = identity
        scenarios.append(
            {
                "hypothesis": hypothesis,
                "arm": arm,
                "profit_stop": profit_stop,
                "slippage_bps_per_side": slippage,
            }
        )
    if expected:
        raise ValueError("Saved replay is missing registered scenarios")
    return {
        "registration_id": registration,
        "split": split,
        "archive_path": path.relative_to(archive).as_posix(),
        "report_sha256": sha256(raw).hexdigest(),
        "snapshot_manifest_sha256": evidence["snapshot_manifest_sha256"],
        "scenarios": scenarios,
    }


def build_catalog(repo: Path, archive: Path, replay_paths: tuple[Path, ...] = ()) -> dict:
    repo = _check(repo, collection=True)
    archive = _check(archive, collection=True)
    if archive.exists() and not archive.is_dir():
        raise ValueError("Catalog archive root must be a directory")
    reports, mentions = {}, {}
    for path in sorted(_local(repo, repo / "reports").glob("*.md")):
        document, body = _document(repo, path)
        referenced = sorted(set(ARTIFACT_MENTION.findall(body)))
        document["mentioned_archive_ids"] = referenced
        reports[path.stem] = document
        for archive_id in referenced:
            mentions.setdefault(archive_id, []).append(document["path"])
    registrations = [
        _registration(repo, path.parent)
        for path in sorted(_local(repo, repo / "research/registrations").glob("*/protocol.md"))
    ]
    proposals = [
        _proposal(repo, path)
        for path in sorted(_local(repo, repo / "research/proposals").glob("*.json"))
    ]
    leads = _leads(repo)
    if not {item["lead_id"] for item in proposals} <= {lead["lead_id"] for lead in leads}:
        raise ValueError("A research proposal has no matching notebook lead")
    artifacts = _artifacts(archive, reports, mentions)
    cohort = _opening_variant_cohort(archive, {row["archive_id"] for row in artifacts})
    replays = []
    approval_hash = None
    if replay_paths:
        raw_approval = _read(repo, repo / APPROVAL)
        approval_hash = sha256(raw_approval).hexdigest()
        approval = yaml.safe_load(raw_approval)
        for key, config in REPLAY_CONFIGS.items():
            if file_sha256(_local(repo, repo / "configs" / config)) != approval[key]:
                raise ValueError(
                    f"Replay approval differs from its repository configuration: {config}"
                )
        replays = [_replay(path, archive, approval) for path in sorted(replay_paths)]
        if len({row["archive_path"] for row in replays}) != len(replays):
            raise ValueError("Catalog replay report was supplied more than once")
    return {
        "schema": "tradingbuddy_experiment_catalog_v1",
        "archive_present": archive.is_dir(),
        "summary": {
            "reports": len(reports),
            "registrations": len(registrations),
            "proposals": len(proposals),
            "leads": len(leads),
            "v1_archives": len(artifacts),
            "v1_json_artifacts": sum(len(row["json_artifacts"]) for row in artifacts),
            "v1_archives_without_report_link": sum(
                not (row["same_name_report"] or row["mentioned_by_reports"]) for row in artifacts
            ),
            "replay_reports": len(replays),
            "replay_scenario_rows": sum(len(replay["scenarios"]) for replay in replays),
        },
        "reports": list(reports.values()),
        "registrations": registrations,
        "proposals": proposals,
        "leads": leads,
        "v1_archives": artifacts,
        "opening_variant_audit": cohort,
        "replay_approval_sha256": approval_hash,
        "approved_replays": replays,
    }
