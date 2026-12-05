"""Verify the screen, calendar, and prepared inputs for the frozen replay handoff."""

import json
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pandas as pd
from audit_approved_bar_lineage import read_manifest
from audit_approved_replay_clock import SPLITS, check_context_grid, context_snapshot
from audit_approved_sip_recheck import checked

from tradingbuddy.config import read_config
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.screen import propose_splits, screen_candidates
from tradingbuddy.evaluation import load_approved_replay_inputs
from tradingbuddy.research.registration import publish

PREPARATION = Path("approved/dataset-preparation-v1.json")
PROPOSAL = "public-listing-screen-v1.json"
REPORT = Path("quarantine/phase1-handoff-v1/evidence.json")


def read_receipt(path):
    raw = checked(path).read_bytes()
    return json.loads(raw), sha256(raw).hexdigest()


def find_proposal(data, digest):
    matches = []
    for path in checked(data / "quarantine").glob(f"collection-*/{PROPOSAL}"):
        raw = checked(path).read_bytes()
        if sha256(raw).hexdigest() == digest:
            matches.append((path.parent, json.loads(raw)))
    if len(matches) != 1:
        raise ValueError("Expected one screen proposal matching the preparation receipt")
    return matches[0]


def rebuild_screen(quote_rows, approved_symbols, config):
    if [row["symbol"] for row in quote_rows] != config["candidates"]:
        raise ValueError("Archived quote-screen rows differ from the registered candidates")
    derived = {"symbol", "criteria", "status"}
    inputs = {}
    for row in quote_rows:
        symbol = row["symbol"]
        inputs[symbol] = {key: value for key, value in row.items() if key not in derived}
        if symbol in approved_symbols:
            inputs[symbol]["listing_verified"] = True
    return screen_candidates(inputs, config)


def verify_screen(collection, proposal, experiment, approval, config):
    source, source_hash = read_receipt(collection / "collection_report.json")
    quotes, quotes_hash = read_receipt(collection / "quote-observation-v1-review.json")
    config_hash = sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
    if (
        source["scope"] != "collection_only"
        or source["status"] != "collected_proposals_require_review"
        or source["screen_config"] != config
        or any(record["screen_config_hash"] != config_hash for record in (source, quotes, proposal))
        or source_hash != proposal["source_collection_sha256"]
        or source_hash != quotes["source_report_sha256"]
        or quotes_hash != proposal["quote_review_sha256"]
    ):
        raise ValueError("Screen configuration or source receipts disagree with the proposal")
    screen = rebuild_screen(
        quotes["screen"]["rows"], proposal["listing_review"]["approved_symbols"], config
    )
    winner = screen["proposed_symbol"]
    if (
        screen != proposal["screen"]
        or screen["status"] != "proposed"
        or experiment["universe"] != [winner]
    ):
        raise ValueError("Reconstructed screen disagrees with the proposal or frozen instrument")
    winner_row = next(row for row in screen["rows"] if row["symbol"] == winner)
    if str(winner_row["median_spread_bps"]) != str(approval["exploration_spread_bps"]):
        raise ValueError("Winning spread differs from the bound replay input")
    return source, {
        "collection_sha256": source_hash,
        "quote_review_sha256": quotes_hash,
        "canonical_screen_config_sha256": config_hash,
        "selected_symbol": winner,
        "ranked_passing_symbols": screen["ranking"],
    }


def verify_calendar(collection, source, proposal, experiment):
    raw = checked(collection / "calendar.parquet").read_bytes()
    calendar_hash = sha256(raw).hexdigest()
    expected = schedule(source["start"], source["end"])
    current = expected.rename_axis("session_date").reset_index()
    if calendar_hash != source["calendar_checksum"] or not pd.read_parquet(BytesIO(raw)).equals(
        current
    ):
        raise ValueError("Archived collection calendar disagrees with the exchange schedule")
    proposal_from_schedule = propose_splits(expected.index.strftime("%Y-%m-%d").tolist())
    if (
        proposal_from_schedule != source["proposed_splits"]
        or proposal_from_schedule != proposal["proposed_splits"]
    ):
        raise ValueError("Archived dates disagree with the chronological coverage split")
    periods = proposal_from_schedule["periods"]
    frozen = {
        name: {"start": period["start"], "end": period["end"]} for name, period in periods.items()
    }
    if experiment["date_splits"] != frozen:
        raise ValueError("Frozen dates disagree with the screened split proposal")
    return {
        "calendar_sha256": calendar_hash,
        "calendar_sessions": len(expected),
        "periods": periods,
    }


def verify_prepared(source, collection, preparation, config_dir, data, approval):
    collected = {Path(path).name for path in source["snapshots"]}
    evidence = {}
    for split in SPLITS:
        xlf = load_approved_replay_inputs(split, config_dir=config_dir, data_dir=data)
        if xlf.approval != approval:
            raise ValueError("Frozen replay approval changed during the handoff audit")
        bounds = {"start": str(xlf.start), "end": str(xlf.end)}
        spy, spy_manifest, spy_proof = context_snapshot(data, split, bounds)
        paired = check_context_grid(xlf.frame, spy)
        symbols = {}
        for symbol, manifest, manifest_hash in (
            ("XLF", xlf.manifest, xlf.approval["snapshot_manifests"][split]),
            ("SPY", spy_manifest, spy_proof["snapshot_manifest_sha256"]),
        ):
            staged = preparation["symbols"][symbol][split]
            original = manifest["source_snapshot"]
            if (
                original != staged["source_snapshot"]
                or original not in collected
                or staged["rows"] != paired
                or staged["sessions"] != len(xlf.days)
                or staged["missing_minutes"] != 0
                or staged["zero_volume_bars"] != 0
                or list(manifest["checksums"].values()) != [staged["checksum"]]
            ):
                raise ValueError(
                    "Prepared bars disagree with their original collection or staging receipt"
                )
            _, parent_hash = read_manifest(
                checked(collection / original), symbol, manifest["source_checksum"]
            )
            symbols[symbol] = {
                "approved_manifest_sha256": manifest_hash,
                "original_manifest_sha256": parent_hash,
                "normalized_page_sha256": staged["checksum"],
            }
        evidence[split] = {"sessions": len(xlf.days), "paired_minutes": paired, "symbols": symbols}
    return evidence


def audit(repo):
    data, config_dir = repo / "data", repo / "configs"
    preparation, preparation_hash = read_receipt(data / PREPARATION)
    proposal_hash = preparation["proposal_sha256"]
    collection, proposal = find_proposal(data, proposal_hash)
    experiment = read_config(checked(config_dir / "experiment_v0.yaml"))
    approval = read_config(checked(config_dir / "replay_approval_v1.yaml"))
    config = read_config(checked(config_dir / "instrument_screen_v0.yaml"))
    source, screen = verify_screen(collection, proposal, experiment, approval, config)
    return {
        "scope": "frozen_phase1_screen_calendar_and_prepared_replay_inputs",
        "dataset_preparation_sha256": preparation_hash,
        "screen_proposal_sha256": proposal_hash,
        "screen": screen,
        "calendar": verify_calendar(collection, source, proposal, experiment),
        "approved_replay_splits": verify_prepared(
            source, collection, preparation, config_dir, data, approval
        ),
    }


def main():
    repo = Path(__file__).resolve().parents[1]
    report = audit(repo)
    publish(checked(repo / "data" / REPORT), report)
    print(json.dumps(report, sort_keys=True, indent=2))


if __name__ == "__main__":
    main()
