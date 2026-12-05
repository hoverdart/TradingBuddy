"""Audit same-minute SIP adjustment factors on the approved historical dates."""

import argparse
import json
from pathlib import Path

import numpy as np
from audit_approved_distributions import audit as distribution_audit
from audit_approved_replay_clock import SPLITS, context_snapshot
from audit_approved_sip_recheck import FIELDS, checked, compare_bars, replay_snapshot
from check_forward_coverage import DEFAULT_ROOT

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.approved_replay import check_historical_bar_clock
from tradingbuddy.data.collect import SnapshotReuse, bar_parameters
from tradingbuddy.data.validate import adjustment_consistency, validate_bars
from tradingbuddy.evaluation import load_approved_replay_inputs
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/approved-sip-adjustment-audit-v1")
ROLES = ["approved_sip_adjustment_audit"]
MAPPING_ROLES = ["approved_adjustment_symbol_mapping_control"]
ADJUSTMENTS = ("raw", "split", "dividend", "all")
PRICE_FIELDS = FIELDS[:-1]


def session_factors(paired, distribution_dates):
    ratios = paired.close_adjusted / paired.close_raw
    stats = ratios.groupby(paired.session_date).agg(["median", "min", "max"])
    medians = stats["median"]
    first, last = medians.index[0], medians.index[-1]
    periods = []
    boundaries = [day for day in sorted(distribution_dates) if first < day <= last]
    for begin, end_exclusive in zip([first, *boundaries], [*boundaries, None], strict=True):
        interval = medians.loc[medians.index >= begin]
        if end_exclusive is not None:
            interval = interval.loc[interval.index < end_exclusive]
        if interval.empty:
            continue
        periods.append(
            {
                "first_session_et": interval.index[0],
                "last_session_et": interval.index[-1],
                "sessions": len(interval),
                "min_session_median_close_factor": float(interval.min()),
                "max_session_median_close_factor": float(interval.max()),
                "distribution_ex_date_at_start": begin if begin in distribution_dates else None,
            }
        )
    return {
        "session_count": len(medians),
        "first_session_et": first,
        "first_session_median_close_factor": float(medians[first]),
        "last_session_et": last,
        "last_session_median_close_factor": float(medians[last]),
        "largest_within_session_close_factor_range": float((stats["max"] - stats["min"]).max()),
        "periods_bounded_by_reconciled_ex_dates": periods,
    }


def compare_adjustment(raw, adjusted, start, end, distribution_dates):
    regular = adjusted.loc[adjusted.regular_session]
    check_historical_bar_clock(regular)
    if not validate_bars(regular, start, end)["quality_pass"]:
        raise ValueError("Adjusted SIP bars failed structural quality checks")
    consistency = adjustment_consistency(raw, regular)
    left = raw[["event_time", "session_date", *FIELDS]]
    right = regular[["event_time", *FIELDS]]
    paired = left.merge(
        right, on="event_time", suffixes=("_raw", "_adjusted"), validate="one_to_one"
    )
    if paired.empty:
        raise ValueError("Raw and adjusted SIP snapshots have no comparable minutes")
    differing = {field: paired[f"{field}_raw"].ne(paired[f"{field}_adjusted"]) for field in FIELDS}
    price_changes = np.logical_or.reduce([differing[field] for field in PRICE_FIELDS])
    return {
        "adjustment_consistency": consistency,
        "paired_regular_minutes": len(paired),
        "regular_minutes_with_any_price_difference": int(price_changes.sum()),
        "different_minutes_by_field": {
            field: int(changed.sum()) for field, changed in differing.items()
        },
        "session_close_factors": session_factors(paired, distribution_dates),
    }


def snapshot_series(store, request, roles, client):
    path = store.index.get(store.key("bars", request, roles))
    if path is None:
        if client is None:
            raise FileNotFoundError(f"Missing SIP snapshot for {request}; use --fetch")
        path = store.get(client, "bars", request, roles=roles)
    return replay_snapshot(checked(path), request, roles=roles)


def mapping_control(archive, day, client):
    directory = checked(archive / "symbol-mapping-control")
    if client is not None:
        directory.mkdir(parents=True, exist_ok=True)
    store = SnapshotReuse(directory, resume=True)
    results = {}
    for symbol in ("XLF", "SPY"):
        frames, sources = {}, {}
        for asof in ("-", day):
            request = {**bar_parameters(symbol, "sip", day, day, "dividend"), "asof": asof}
            frames[asof], sources[asof] = snapshot_series(store, request, MAPPING_ROLES, client)
        baseline = frames["-"]
        results[symbol] = {
            "snapshots": sources,
            "comparison": compare_bars(
                baseline.loc[baseline.regular_session], frames[day], day, day
            ),
        }
    result = {"session_date_et": day, "mode": "dividend", "stocks": results}
    publish(checked(directory / "report.json"), result)
    return result


def audit_split(repo, archive, split, client, distributions):
    approved = load_approved_replay_inputs(
        split, config_dir=repo / "configs", data_dir=repo / "data"
    )
    start, end = approved.start.isoformat(), approved.end.isoformat()
    bounds = {"start": start, "end": end}
    spy, _, spy_source = context_snapshot(repo / "data", split, bounds)
    references = {
        "XLF": (
            approved.frame,
            {"snapshot_manifest_sha256": approved.approval["snapshot_manifests"][split]},
        ),
        "SPY": (spy, spy_source),
    }
    directory = checked(archive / split)
    if client is not None:
        directory.mkdir(parents=True, exist_ok=True)
    store = SnapshotReuse(directory, resume=True)
    symbols = {}
    for symbol, (approved_frame, source) in references.items():
        frames, evidence = {}, {}
        for variant in ADJUSTMENTS:
            request = bar_parameters(symbol, "sip", start, end, variant)
            frames[variant], evidence[variant] = snapshot_series(store, request, ROLES, client)
        raw = frames.pop("raw")
        raw_control = compare_bars(approved_frame, raw, start, end)
        regular = raw.loc[raw.regular_session]
        ex_dates = {
            item["ex_date"]
            for item in distributions[symbol]["matched_ex_dates"]
            if item["same_terms"]
        }
        symbols[symbol] = {
            "approved_raw_source": source,
            "fresh_raw_control": raw_control,
            "snapshot_evidence": evidence,
            "reconciled_distribution_ex_dates": sorted(ex_dates),
            "adjustments": {
                variant: compare_adjustment(regular, frame, start, end, ex_dates)
                for variant, frame in frames.items()
            },
        }
    return {"approved_dates": bounds, "symbols": symbols}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        repo = Path(__file__).resolve().parents[1]
        archive = checked(root / ARCHIVE)
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        distributions = distribution_audit(root, repo / "configs")
        if distributions["status"] != "verified":
            raise ValueError("Distribution reconciliation is unavailable")
        splits = {
            split: audit_split(
                repo, archive, split, client, distributions["splits"][split]["funds"]
            )
            for split in SPLITS
        }
        report = {
            "scope": "approved_sip_same_minute_adjustment_factors",
            "original_adjustment_publication_times": "unobserved",
            "final_validation_session_symbol_mapping_control": mapping_control(
                archive, splits["validation"]["approved_dates"]["end"], client
            ),
            "distribution_reconciliation": {
                "available_at_utc": distributions["available_at_utc"],
                "issuer": distributions["issuer"],
                "vendor": distributions["vendor"],
            },
            "splits": splits,
        }
        publish(checked(archive / "report.json"), report)
        print(json.dumps(report, sort_keys=True, allow_nan=False))
    except (OSError, RuntimeError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
