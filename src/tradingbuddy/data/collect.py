"""Collection orchestration; writes proposals only, never approves splits or symbols."""

import argparse
import hashlib
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import pandas as pd

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check, load_collection
from tradingbuddy.data.alpaca import Credentials, FetchError, HistoricalClient, MissingCredentials
from tradingbuddy.data.calendar import collection_window, sampled_sessions, schedule
from tradingbuddy.data.screen import (
    bar_screen_inputs,
    listing_verified,
    propose_splits,
    quote_spread_summary,
    screen_candidates,
)
from tradingbuddy.data.snapshots import fetch_snapshot, verify_snapshot, write_json
from tradingbuddy.data.validate import (
    adjustment_consistency,
    reconcile_splits,
    validate_bars,
    validate_quotes,
)
from tradingbuddy.reports import collection_markdown


class SnapshotReuse:
    """Reuse only completed snapshots for the exact original request and role."""

    def __init__(self, root: Path, *, resume: bool) -> None:
        self.root = root
        self.index: dict[str, Path] = {}
        if resume:
            for manifest_path in root.glob("*/manifest.json"):
                safe_manifest = _check(manifest_path, collection=True)
                if not safe_manifest.is_relative_to(root):
                    raise ValueError("Snapshot manifest outside collection")
                manifest = json.loads(safe_manifest.read_text())
                if manifest.get("status") != "complete":
                    continue
                key = self.key(
                    manifest["kind"], manifest["request_parameters"], manifest.get("roles", [])
                )
                if key in self.index:
                    raise ValueError(f"Duplicate completed snapshot request: {manifest_path}")
                self.index[key] = manifest_path.parent

    @staticmethod
    def key(kind: str, params: dict[str, Any], roles: list[str]) -> str:
        return json.dumps([kind, params, sorted(roles)], sort_keys=True)

    def get(
        self,
        client: HistoricalClient,
        kind: str,
        params: dict[str, Any],
        *,
        roles: list[str] | None = None,
    ) -> Path:
        key = self.key(kind, params, roles or [])
        if key in self.index:
            return self.index[key]  # read_snapshot verifies before loading.
        path = fetch_snapshot(client, self.root, kind, params, roles=roles)
        self.index[key] = path
        print(f"Collected {kind} for {params['symbols']} ({params.get('feed', '-')})", flush=True)
        return path


def bar_parameters(
    symbol: str, feed: str, start: str, end: str, adjustment: str = "raw"
) -> dict[str, Any]:
    sessions = schedule(start, end)
    return {
        "symbols": symbol,
        "feed": feed,
        "timeframe": "1Min",
        "adjustment": adjustment,
        "start": sessions.iloc[0].open.isoformat(),
        "end": (sessions.iloc[-1].close - pd.Timedelta(nanoseconds=1)).isoformat(),
        "asof": "-",
        "sort": "asc",
        "limit": 10000,
    }


def entitlement_probe(client: HistoricalClient, root: Path, day: str) -> dict[str, Any]:
    params = bar_parameters("SPY", "sip", day, day)
    params["end"] = (pd.Timestamp(params["start"]) + pd.Timedelta(minutes=5)).isoformat()
    try:
        snapshot = fetch_snapshot(client, root, "bars", params, roles=["entitlement_probe"])
    except FetchError as error:
        if not error.entitlement_refusal:
            raise
        return {
            "research_feed": "iex",
            "sip_status": "denied",
            "http_status": error.status,
            "code": error.code,
            "refusal": error.message,
            "response_hash": error.body_hash,
        }
    manifest = verify_snapshot(snapshot)
    if not manifest["record_count"]:
        raise ValueError("SIP probe returned zero rows; entitlement remains inconclusive")
    return {
        "research_feed": "sip",
        "sip_status": "historical_sample_accessible",
        "snapshot": str(snapshot),
        "note": "Does not establish real-time SIP or quote entitlement",
    }


def read_snapshot(path: Path) -> pd.DataFrame:
    manifest = verify_snapshot(path)
    frame = load_collection(path / "normalized")
    if len(frame) != manifest["record_count"]:
        raise ValueError("Snapshot record count mismatch")
    return frame


def collect(
    client: HistoricalClient,
    data_root: Path,
    config: dict[str, Any],
    *,
    now: datetime,
    full: bool = True,
    evidence: dict[str, Any] | None = None,
    resume_root: Path | None = None,
) -> Path:
    _check(data_root, collection=True)
    if resume_root is not None:
        if not full:
            raise ValueError("Resume requires --full")
        root = resume_root.expanduser().resolve()
        quarantine = (data_root / "quarantine").resolve()
        if not root.is_relative_to(quarantine) or not root.is_dir():
            raise ValueError("Resume path must be an existing quarantine collection")
        if (root / "collection_report.json").exists():
            raise ValueError("Completed collections cannot be resumed")
        calendar_path = root / "calendar.parquet"
        safe_calendar = _check(calendar_path, collection=True)
        if not safe_calendar.is_relative_to(root) or not safe_calendar.is_file():
            raise ValueError("Resume collection has no calendar")
        dates = pd.read_parquet(safe_calendar, columns=["session_date"])["session_date"]
        if dates.empty or not dates.is_monotonic_increasing or dates.duplicated().any():
            raise ValueError("Resume calendar is invalid")
        start, end = str(dates.iloc[0].date()), str(dates.iloc[-1].date())
        if not dates.reset_index(drop=True).equals(
            schedule(start, end).reset_index(names="session_date")["session_date"]
        ):
            raise ValueError("Resume calendar does not match exchange sessions")
    else:
        start, end = collection_window(now, config["collection"]["months"])
        if not full:
            start = end
        root = data_root / "quarantine" / f"collection-{uuid4().hex}"
        root.mkdir(parents=True, exist_ok=False)
    symbols = config["candidates"] + config["context"] if full else [config["candidates"][0], "SPY"]
    snapshots = SnapshotReuse(root, resume=resume_root is not None)
    summary: dict[str, Any] = {
        "status": "incomplete",
        "start": start,
        "end": end,
        "symbols": symbols,
        "screen_config": config,
        "snapshots": [],
        "limitations": [],
        "quality": {},
        "created_at": now.astimezone(UTC).isoformat(),
        "scope": "collection_only",
        "resumed_from": str(root) if resume_root is not None else None,
    }
    if resume_root is not None:
        summary["resume_note"] = (
            "The original process ended before writing its report. Existing snapshot manifests "
            "retain request and version metadata, but its code commit is not recorded."
        )
    summary["screen_config_hash"] = hashlib.sha256(
        json.dumps(config, sort_keys=True).encode()
    ).hexdigest()
    summary["code_commit"] = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    try:
        if resume_root is not None:
            entitlement_path = _check(root / "ENTITLEMENTS.md", collection=True)
            if not entitlement_path.is_relative_to(root):
                raise ValueError("Entitlement record outside collection")
            record = entitlement_path.read_text()
            entitlements = json.loads(record.split("```json\n", 1)[1].split("\n```", 1)[0])
            if entitlements.get("research_feed") not in {"sip", "iex"}:
                raise ValueError("Invalid saved entitlement record")
            if entitlements["research_feed"] == "sip":
                probe = Path(entitlements["snapshot"]).resolve()
                if not probe.is_relative_to(root):
                    raise ValueError("Entitlement snapshot outside collection")
                verify_snapshot(probe)
        else:
            entitlements = entitlement_probe(client, root, end)
        summary["entitlements"] = entitlements
        # Each run's immutable entitlement evidence lives beside its dataset.
        if resume_root is None:
            (root / "ENTITLEMENTS.md").write_text(
                "# Historical entitlement probe\n\n```json\n"
                + json.dumps(entitlements, indent=2)
                + "\n```\n"
            )
        research = entitlements["research_feed"]
        feed_roles = {research: ["research"]}
        feed_roles.setdefault("iex", []).append("iex_comparison")
        sessions = schedule(start, end)
        if resume_root is None:
            sessions.reset_index(names="session_date").to_parquet(
                root / "calendar.parquet", index=False
            )
        from tradingbuddy.data.snapshots import sha256

        summary["calendar_checksum"] = sha256(root / "calendar.parquet")
        days = sampled_sessions(start, end, config["collection"]["quotes_every_nth_session"])
        summary["sampled_quote_sessions"] = days
        bars, quote_paths, action_frames, common = {}, {}, {}, None
        for symbol in symbols:
            for feed, roles in feed_roles.items():
                for adjustment in config["collection"]["adjustments"]:
                    path = snapshots.get(
                        client,
                        "bars",
                        bar_parameters(symbol, feed, start, end, adjustment),
                        roles=roles,
                    )
                    summary["snapshots"].append(str(path))
                    frame = read_snapshot(path)
                    # Retain extended hours in storage; explicitly exclude them from RTH checks.
                    regular = frame[frame.regular_session].copy()
                    quality = validate_bars(regular, start, end)
                    quality["extended_hours_rows_retained_not_screened"] = len(frame) - len(regular)
                    summary["quality"][f"{symbol}/{feed}/{adjustment}"] = quality
                    bars[symbol, feed, adjustment] = regular
                raw = bars[symbol, feed, "raw"]
                summary["quality"][f"{symbol}/{feed}/adjustments"] = adjustment_consistency(
                    raw, bars[symbol, feed, "all"]
                )
                if feed == research:
                    observed_days = set(raw.session_date)
                    common = observed_days if common is None else common.intersection(observed_days)
            # Query through retrieval day for actions affecting adjusted historical bars.
            params = {
                "symbols": symbol,
                "start": start,
                "end": now.date().isoformat(),
                "limit": 1000,
                "sort": "asc",
                "data_quality": "all",
            }
            try:
                path = snapshots.get(client, "corporate_actions", params)
            except FetchError as error:
                if error.status != 403:
                    raise
                summary["limitations"].append(
                    f"Corporate actions unavailable for {symbol}: {error}"
                )
            else:
                summary["snapshots"].append(str(path))
                action_frames[symbol] = read_snapshot(path)
                for feed in feed_roles:
                    split_bars = bars[symbol, feed, "split"]
                    if split_bars.empty:
                        summary["quality"][f"{symbol}/{feed}/splits"] = {
                            "status": "blocked",
                            "reason": "No regular-session split-adjusted bars to reconcile",
                        }
                        continue
                    # A resumed run can reuse bars retrieved before a later split.
                    first_page_time = pd.to_datetime(split_bars.retrieval_time.min(), utc=True)
                    adjustment_as_of = (
                        first_page_time.tz_convert("America/New_York").date().isoformat()
                    )
                    summary["quality"][f"{symbol}/{feed}/splits"] = reconcile_splits(
                        bars[symbol, feed, "raw"],
                        split_bars,
                        action_frames[symbol],
                        adjustment_as_of=adjustment_as_of,
                    )
        splits = propose_splits(sorted(common or []))
        summary["proposed_splits"] = splits
        # Finish the coverage inputs before starting the much larger quote batch.
        for symbol in symbols:
            if symbol not in config["candidates"]:
                continue
            for feed, roles in feed_roles.items():
                quote_paths[symbol, feed] = []
                for day in days:
                    params = bar_parameters(symbol, feed, day, day)
                    params.pop("adjustment")
                    params.pop("timeframe")
                    try:
                        path = snapshots.get(client, "quotes", params, roles=roles)
                    except FetchError as error:
                        if error.status != 403:
                            raise
                        summary["limitations"].append(
                            f"Quotes unavailable for {symbol}/{feed}: {error}"
                        )
                        break
                    summary["snapshots"].append(str(path))
                    quote_paths[symbol, feed].append(path / "normalized")
                    frame = read_snapshot(path)
                    summary["quality"][f"{symbol}/{feed}/quotes/{day}"] = validate_quotes(
                        frame[frame.regular_session], day, day
                    )
        inputs = {}
        if splits["status"] == "provisional":
            exploration = splits["periods"]["exploration"]
            for symbol in config["candidates"]:
                if (symbol, research, "raw") not in bars:
                    continue
                spread = quote_spread_summary(
                    quote_paths[symbol, research], exploration["start"], exploration["end"], days
                )
                quality = summary["quality"][f"{symbol}/{research}/raw"]
                quotes_ok = all(
                    report["quality_pass"]
                    for key, report in summary["quality"].items()
                    if key.startswith(f"{symbol}/{research}/quotes/")
                )
                bars_ok = all(
                    summary["quality"][f"{symbol}/{research}/{adjustment}"]["quality_pass"]
                    for adjustment in config["collection"]["adjustments"]
                )
                adjusted = summary["quality"][f"{symbol}/{research}/adjustments"]
                split_check = summary["quality"].get(f"{symbol}/{research}/splits")
                adjustments_ok = adjusted.get("status") == "checked" and not any(
                    adjusted.get(key, 0)
                    for key in (
                        "unmatched_timestamps",
                        "invalid_factors",
                        "inconsistent_ohlc_factors",
                    )
                )
                split_ok = (
                    None
                    if split_check is None or split_check["status"] != "checked"
                    else not any(
                        split_check.get(key, 0)
                        for key in (
                            "unmatched_timestamps",
                            "price_factor_mismatches",
                            "volume_factor_mismatches",
                        )
                    )
                )
                inputs[symbol] = {
                    **bar_screen_inputs(bars[symbol, research, "raw"], exploration, end),
                    **spread,
                    "research_coverage_fraction": quality["coverage_fraction"],
                    "iex_missing_fraction": 1
                    - summary["quality"][f"{symbol}/iex/raw"]["coverage_fraction"],
                    "listing_verified": listing_verified(
                        (evidence or {}).get(symbol, {}), start, end, now.date().isoformat()
                    ),
                    "quality_pass": False
                    if not (bars_ok and quotes_ok and adjustments_ok)
                    else split_ok,
                    "quote_sample_complete": not spread["missing_sample_days"]
                    and spread["valid_quotes"] > 0,
                }
        summary["screen"] = screen_candidates(inputs, config)
        summary["status"] = "collected_proposals_require_review"
        summary["limitations"].extend(
            [
                "Historical available_at is a bar-end assumption, not measured receipt latency",
                "Corporate actions and pending changes require external verification",
                "No symbol or date selection was written to experiment_v0.yaml",
            ]
        )
    except Exception as error:
        summary["failure"] = {"type": type(error).__name__, "message": str(error)}
        raise
    finally:
        report_base = "collection_report"
        if summary["status"] == "incomplete":
            report_base = f"attempt-{uuid4().hex}"
        write_json(root / f"{report_base}.json", summary)
        with (root / f"{report_base}.md").open("x") as stream:
            stream.write(collection_markdown(summary))
    return root


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--full", action="store_true", help="Collect ~24 months; default is one-session sample"
    )
    parser.add_argument("--data-root", type=Path, default=Path("data"))
    parser.add_argument(
        "--screen-config", type=Path, default=Path("configs/instrument_screen_v0.yaml")
    )
    parser.add_argument("--listing-evidence", type=Path)
    parser.add_argument("--resume", type=Path, help="Resume an interrupted --full collection")
    args = parser.parse_args()
    try:
        credentials = Credentials.from_environment()
    except MissingCredentials as error:
        print(
            json.dumps(
                {
                    "status": "blocked_missing_credentials",
                    "needed": str(error),
                    "entitlements": "not evaluated",
                    "coverage": "not evaluated",
                    "quality": "not evaluated",
                    "screen": "not evaluated",
                    "splits": "not evaluated",
                },
                indent=2,
            )
        )
        return 2
    evidence = read_config(args.listing_evidence) if args.listing_evidence else None
    try:
        path = collect(
            HistoricalClient(credentials),
            args.data_root,
            read_config(args.screen_config),
            now=datetime.now(UTC),
            full=args.full,
            evidence=evidence,
            resume_root=args.resume,
        )
    except (FetchError, ValueError) as error:
        print(f"Collection stopped: {error}")
        return 1
    print(f"Collection report: {path / 'collection_report.json'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
