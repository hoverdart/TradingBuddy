"""Verify archived research provenance without fitting models or evaluating strategies."""

import argparse
import json
from hashlib import sha256
from pathlib import Path

from audit_iex_missing_minutes import PERIOD_SHA256
from audit_iex_registered_inputs import training_inputs, validation_inputs
from check_forward_coverage import DEFAULT_ROOT
from check_iex_quote_coverage import BAR_COVERAGE_SHA256
from check_iex_training_coverage import ROLES as TRAINING_BAR_ROLES
from evaluate_iex_huber_quote import BAR_ROLES as VALIDATION_BAR_ROLES
from evaluate_iex_huber_quote import FIRST, FIT_SHA256, LAST
from fit_iex_huber_quote import QUOTE_COVERAGE_SHA256
from rebuild_huber_fit import FIRST_SESSION, LAST_SESSION

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

REGISTRY = Path("research/registrations")
ARCHIVE = Path("data/quarantine/research-registry-audit-v1")
HUBER = "huber-account-v1"
MONTHLY = "monthly-trend-v1"
ATTRIBUTION = "xlf-attribution-v1"
IEX_FIT = "iex-huber-quote-fit-v1"
IEX_VALIDATION = "iex-huber-quote-validation-v1"
TRAINING = Path("data/quarantine/iex-huber-training-overlap")
VALIDATION = Path("data/quarantine") / IEX_VALIDATION


def safe_path(root, name):
    path = root / name
    if not path.is_relative_to(root) or _check(path, collection=True) != path:
        raise ValueError("Research evidence must stay within its declared archive")
    return path


def read_receipt(root, name):
    raw = safe_path(root, name).read_bytes()
    return json.loads(raw), sha256(raw).hexdigest()


def verify_hashes(root, expected):
    if not expected:
        raise ValueError("Research evidence must declare at least one file hash")
    for name, digest in expected.items():
        actual = sha256(safe_path(root, name).read_bytes()).hexdigest()
        if actual != digest:
            raise ValueError(f"Research evidence hash differs for {name}")
    return len(expected)


def verify_history(root, current, initial_path, prior_path):
    initial, initial_hash = read_receipt(root, initial_path)
    prior, prior_hash = read_receipt(root, prior_path)
    if (
        initial_hash != current["initial_binding_sha256"]
        or prior_hash != current["prior_binding_sha256"]
        or initial_hash != prior["initial_binding_sha256"]
        or any(record["registered_utc"] != current["registered_utc"] for record in (initial, prior))
    ):
        raise ValueError("Archived initial or prior registration differs from the binding history")
    return {"initial_binding_sha256": initial_hash, "prior_binding_sha256": prior_hash}


def audit_iex(repo):
    fit_path = TRAINING / f"{IEX_FIT}.json"
    fit, fit_hash = read_receipt(repo, fit_path)
    validation, validation_hash = read_receipt(repo, VALIDATION / "result.json")
    if (
        (fit["id"], fit["feed"], fit["artifact_type"]) != (IEX_FIT, "iex", "offline_training_fit")
        or validation["id"] != IEX_VALIDATION
        or not validation["fit_sha256"] == fit_hash == FIT_SHA256
    ):
        raise ValueError("IEX validation does not reference the registered training fit")
    bar_path = TRAINING / "coverage.json"
    quote_path = TRAINING / "quote-coverage.json"
    validation_path = VALIDATION / "coverage.json"
    bars, bars_hash = read_receipt(repo, bar_path)
    quotes, quotes_hash = read_receipt(repo, quote_path)
    coverage, coverage_hash = read_receipt(repo, validation_path)
    if (
        not bars_hash == fit["bar_coverage_sha256"] == BAR_COVERAGE_SHA256
        or not quotes_hash == fit["quote_coverage_sha256"] == QUOTE_COVERAGE_SHA256
        or not coverage_hash == validation["coverage_sha256"] == PERIOD_SHA256
    ):
        raise ValueError("IEX coverage receipts disagree with their registered hashes")
    fit_files = {
        **fit["dependency_checksums"],
        REGISTRY / IEX_FIT / "protocol.md": fit["protocol_sha256"],
        "scripts/fit_iex_huber_quote.py": fit["fitter_sha256"],
        bar_path: bars_hash,
        quote_path: quotes_hash,
    }
    validation_files = {
        REGISTRY / IEX_VALIDATION / "protocol.md": validation["protocol_sha256"],
        "scripts/evaluate_iex_huber_quote.py": validation["evaluator_sha256"],
        validation_path: coverage_hash,
    }
    return {
        IEX_FIT: {
            "fit_receipt_sha256": fit_hash,
            "files_verified": verify_hashes(repo, fit_files),
            "source_coverage": training_inputs(
                repo,
                TRAINING,
                bars,
                quotes,
                bars_hash,
                FIRST_SESSION,
                LAST_SESSION,
                TRAINING_BAR_ROLES,
            ),
        },
        IEX_VALIDATION: {
            "result_receipt_sha256": validation_hash,
            "referenced_fit_sha256": fit_hash,
            "files_verified": verify_hashes(repo, validation_files),
            "source_coverage": validation_inputs(
                repo, VALIDATION, coverage, FIRST, LAST, VALIDATION_BAR_ROLES
            ),
        },
    }


def audit(repo, runtime):
    report = {}
    for identifier in (HUBER, MONTHLY, ATTRIBUTION):
        binding_path = REGISTRY / identifier / "bindings.json"
        binding, binding_hash = read_receipt(repo, binding_path)
        row = {
            "binding_sha256": binding_hash,
            "repository_files_verified": verify_hashes(repo, binding["files"]),
        }
        if identifier == HUBER:
            verify_hashes(runtime, {binding_path: binding_hash})
            row["deployed_files_verified"] = verify_hashes(runtime, binding["files"])
            archive = Path("data") / identifier
            row.update(
                verify_history(
                    runtime,
                    binding,
                    archive / "registration-initial/bindings.json",
                    archive / "registration-before-cash-audit/bindings.json",
                )
            )
            config, _ = read_receipt(repo, REGISTRY / identifier / "config.json")
            source, _ = read_receipt(repo, REGISTRY / identifier / "data.json")
            row["deployed_fit_files_verified"] = verify_hashes(
                runtime, {source["fit"]: config["fit_sha256"]}
            )
        elif identifier == MONTHLY:
            archive = Path("data") / identifier
            row.update(
                verify_history(
                    repo,
                    binding,
                    archive / "initial-audit/bindings.json",
                    archive / "availability-audit/bindings.json",
                )
            )
        else:
            sources, _ = read_receipt(repo, REGISTRY / identifier / "source-hashes.json")
            row["archived_source_files_verified"] = verify_hashes(repo, sources)
        report[identifier] = row
    report.update(audit_iex(repo))
    return {
        "scope": "research_registration_and_archived_receipt_integrity",
        "registrations": report,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runtime-root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    try:
        report = audit(repo, _check(args.runtime_root, collection=True))
        if args.retain:
            digest = sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
            publish(safe_path(repo, ARCHIVE / f"{digest}.json"), report)
    except (KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
