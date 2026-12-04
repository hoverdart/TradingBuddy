"""Replay the employment observations at their original publication and quote clocks."""

import argparse
import json
from datetime import UTC, datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import audit_employment_quote_window as sip
import observe_employment_entry_quotes as entry
import observe_employment_iex_quotes as live
import observe_employment_news_copy as news_copy
import observe_employment_release as payroll
import observe_entry_cutoff_releases as publishers
import observe_nasdaq_halt_board as halt_board
import probe_alpaca_stream as opening_stream
import verify_alpaca_stream as opening_verifier
from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/employment-cutoff-audit-v1")
UNREADABLE = (OSError, ValueError, TypeError, KeyError, OverflowError, RuntimeError)


def stored_time(value):
    return utc(datetime.fromisoformat(value))


def snapshot(at, due, read):
    status = {"due_at_utc": due.isoformat()}
    if at < due:
        return {**status, "status": "pending"}
    try:
        evidence = read()
    except FileNotFoundError:
        evidence = None
    except UNREADABLE as error:
        return {**status, "status": "unverified", "detail": str(error)}
    if evidence is None:
        return {**status, "status": "not_observed"}
    return {**status, "status": "verified", **evidence}


def premarket_iex(directory, at):
    candidates = []
    for folder in sorted(safe_path(directory).iterdir()):
        if not live.ATTEMPT.fullmatch(folder.name):
            continue
        try:
            start = json.loads(safe_path(folder / live.CAPTURE_START_FILE).read_bytes())
        except FileNotFoundError:
            start = None
        else:
            if stored_time(start["started_at"]) > at:
                continue
            if start["session_date_et"] != sip.RELEASE.isoformat() or start["feed"] != "iex":
                raise ValueError(
                    "Premarket capture start receipt disagrees with the session or feed"
                )
            if start["mode"] not in {"preflight", "capture"}:
                raise ValueError(f"Unknown IEX attempt mode at {folder.name}")
        path = safe_path(folder / "manifest.json")
        try:
            raw = path.read_bytes()
        except FileNotFoundError as error:
            if start is not None and start["mode"] == "preflight":
                continue
            raise ValueError(f"IEX attempt {folder.name} has no completed manifest") from error
        metadata = json.loads(raw)
        finished = stored_time(metadata["finished_at"])
        if finished > at:
            continue
        mode = metadata["mode"]
        if mode not in {"preflight", "capture"}:
            raise ValueError(f"Unknown IEX attempt mode at {folder.name}")
        if start is not None and (
            mode != start["mode"]
            or stored_time(start["started_at"]) != stored_time(metadata["started_at"])
        ):
            raise ValueError("Premarket manifest start disagrees with its start receipt")
        if mode == "capture":
            candidates.append((folder, raw, finished))
    if len(candidates) > 1:
        raise ValueError("Multiple IEX market captures are visible at this audit cutoff")
    if not candidates:
        return None
    ((folder, raw, finished),) = candidates
    report = live.verify(safe_path(folder))
    if safe_path(folder / "manifest.json").read_bytes() != raw:
        raise ValueError("IEX manifest changed during the audit")
    return {
        "status": "verified" if report["transport_complete"] else "partial",
        "attempt": folder.name,
        "capture_finished_at_utc": finished.isoformat(),
        "manifest_sha256": sha256(raw).hexdigest(),
        "report": report,
    }


def historical_sip(directory, day, at):
    safe_path(directory / f"{day}.json").stat()
    report = sip.quote_window(directory, day)
    if stored_time(report["last_page_retrieved_at_utc"]) > at:
        return None
    return {"original_quote_receipt_times": "unobserved", "report": report}


def regular_iex(path, session, at):
    report = entry.replay(path, session, available_by=at)
    if report is None:
        return None
    if report["http_status"] != 200 or report["transport_error"] is not None:
        return {"status": "request_failed", "report": report}
    if not report["response_received_by_cutoff"]:
        return {"status": "late", "report": report}
    if blockers := entry.quote_blockers(report):
        return {"status": "incomplete_quotes", "quote_blockers": blockers, "report": report}
    return {"status": "verified", "report": report}


def compare_regular_quotes(snapshots):
    """Pair only the two scheduled, independently verified IEX observations."""
    release_day, comparison_day = sip.RELEASE.isoformat(), entry.COMPARISON.isoformat()
    paired = {day: snapshots[day] for day in (release_day, comparison_day)}
    statuses = {day: snapshot["status"] for day, snapshot in paired.items()}
    result = {
        "scope": "iex_quote_age_and_spread",
        "release_session_date_et": release_day,
        "comparison_session_date_et": comparison_day,
        "status_by_session": statuses,
    }
    if any(status not in ("pending", "verified") for status in statuses.values()):
        return {**result, "status": "incomplete"}
    if "pending" in statuses.values():
        return {**result, "status": "pending"}

    release, comparison = (paired[day]["report"] for day in (release_day, comparison_day))
    differences = {}
    for symbol in sip.SYMBOLS:
        left, right = release["symbols"][symbol], comparison["symbols"][symbol]
        differences[symbol] = {
            field: float(Decimal(str(left[field])) - Decimal(str(right[field])))
            for field in ("age_ms_at_cutoff", "quoted_spread_bps")
        }
    return {
        **result,
        "status": "paired",
        "receipt_sha256_by_session": {
            day: snapshot["report"]["receipt_sha256"] for day, snapshot in paired.items()
        },
        "release_minus_comparison": differences,
    }


def opening_at_entry(root, session, at, opening, deadline):
    """Verify the completed capture before exposing its earlier model cutoff evidence."""
    minutes = opening_stream.MODEL_MINUTES
    parent = safe_path(opening_stream.opening_archive(root, session, minutes))
    candidates, unfinished = [], []
    for attempt in sorted(parent.glob(f"{opening_stream.FEED}-*")):
        state, raw = opening_verifier.opening_attempt_receipt(attempt, session, at)
        if state == "unfinished":
            unfinished.append(attempt.name)
        elif state == "complete":
            metadata = json.loads(raw)
            candidates.append((attempt, sha256(raw).hexdigest(), metadata["finished_at"]))
    if unfinished:
        return {"status": "unfinished", "attempts_without_manifest": unfinished}
    if len(candidates) > 1:
        raise ValueError("Multiple opening market captures are visible at this audit cutoff")
    if not candidates:
        return None
    ((attempt, manifest_hash, finished),) = candidates
    verified = opening_verifier.verify_attempt(attempt, session, opening, deadline, minutes=minutes)
    if verified["manifest_sha256"] != manifest_hash:
        raise ValueError("Opening manifest changed during the audit")
    reason, _ = opening_verifier.cutoff_outcome(verified)
    bar_cutoff = verified["model_input_cutoff"]
    status_capture = verified.get("trading_status_observations", {})
    status_at_cutoff = next(
        (
            checkpoint
            for checkpoint in status_capture.get("cutoffs", ())
            if checkpoint["as_of_utc"] == bar_cutoff["cutoff_at_utc"]
        ),
        None,
    )
    return {
        "status": verified["status"],
        "capture_finished_at_utc": finished,
        "attempt": attempt.name,
        "manifest_sha256": manifest_hash,
        "frames_sha256": verified["frames_sha256"],
        "opening_bar_cutoff_reason": reason,
        "model_input_cutoff": bar_cutoff,
        "live_cutoff_observation": verified.get("live_cutoff_observation"),
        "trading_status_received_by_cutoff": status_at_cutoff,
        "continuous_status_subscription": status_capture.get("continuous_subscription"),
    }


def payroll_at(directory, as_of):
    report = payroll.audit(directory, as_of)
    return {
        "as_of_utc": report["audited_at_utc"],
        "sources": {
            name: {
                "verified_responses": source["successful_responses"],
                "latest_response": source["latest_response"],
                "first_response_with_target": source["first_response_with_target"],
                "errors": source["errors"],
            }
            for name, source in report["sources"].items()
        },
    }


def entry_publication_context(root, at):
    sessions = {}
    for day in entry.SESSIONS:
        directory = safe_path(root / publishers.ARCHIVE / day.isoformat())
        entry_cutoff = entry.cutoff_for(day)
        sources = {}
        for name in publishers.source_names(day):
            release = publishers.SOURCES[name]
            cutoffs = {
                "at_scheduled_release": release.scheduled_at,
                "at_entry": entry_cutoff,
                "at_audit": at,
            }
            visible = {
                cutoff: publishers.audit_source(directory, name, cutoff)
                for cutoff in set(cutoffs.values())
                if cutoff <= at
            }
            sources[name] = {
                label: visible.get(cutoff, {"status": "pending", "as_of_utc": cutoff.isoformat()})
                for label, cutoff in cutoffs.items()
            }
        sessions[day.isoformat()] = sources
    return sessions


def audit(
    root,
    as_of,
    *,
    include_dol_copy=False,
    compare_entry_quotes=False,
    include_market_context=False,
    include_entry_publications=False,
):
    at = utc(as_of)
    mark = sip.anchor(sip.RELEASE)
    release_end = mark + sip.WINDOW
    regular_cutoff = entry.cutoff_for(sip.RELEASE)
    publication = safe_path(root / payroll.ARCHIVE / sip.RELEASE.isoformat())
    iex = safe_path(root / live.ARCHIVE / sip.RELEASE.isoformat())
    historical = safe_path(root / sip.ARCHIVE)
    reference = sip.reference_session()
    publication_cutoffs = {
        "at_scheduled_release": mark,
        "at_end_of_release_window": release_end,
        "at_regular_entry": regular_cutoff,
        "at_audit": at,
    }
    report = {
        "scope": "employment_availability_and_quote_coverage",
        "audit_as_of_utc": at.isoformat(),
        "employment_session_date_et": sip.RELEASE.isoformat(),
        "scheduled_release_at_utc": mark.isoformat(),
        "actual_bls_news_release_receipt": "unverified",
        "payroll_local_receipts": {
            name: payroll_at(publication, cutoff)
            if cutoff <= at
            else {"status": "pending", "as_of_utc": cutoff.isoformat()}
            for name, cutoff in publication_cutoffs.items()
        },
        "premarket_live_iex": snapshot(
            at, release_end + live.GRACE, lambda: premarket_iex(iex, at)
        ),
        "premarket_historical_sip": {
            name: snapshot(
                at,
                sip.anchor(day) + sip.WINDOW + sip.HISTORICAL_DELAY,
                lambda day=day: historical_sip(historical, day, at),
            )
            for name, day in {"reference": reference, "release_date": sip.RELEASE}.items()
        },
        "regular_entry_iex": {
            day.isoformat(): snapshot(
                at,
                entry.cutoff_for(day),
                lambda day=day: regular_iex(
                    root / entry.ARCHIVE / day.isoformat() / "capture.json", day, at
                ),
            )
            for day in entry.SESSIONS
        },
    }
    if include_dol_copy:
        copies = safe_path(root / news_copy.ARCHIVE / sip.RELEASE.isoformat())
        report["dol_post_release_copy"] = {
            name: news_copy.audit(copies, cutoff)
            if cutoff <= at
            else {"status": "pending", "as_of_utc": cutoff.isoformat()}
            for name, cutoff in publication_cutoffs.items()
        }
    if compare_entry_quotes:
        report["regular_entry_comparison"] = compare_regular_quotes(report["regular_entry_iex"])
    if include_entry_publications:
        report["entry_publications"] = entry_publication_context(root, at)
    if include_market_context:
        opening, deadline = opening_stream.opening_bounds(
            sip.RELEASE, minutes=opening_stream.MODEL_MINUTES
        )
        if opening + opening_stream.MODEL_MINUTES * opening_stream.MINUTE != regular_cutoff:
            raise ValueError("Employment and opening stream cutoffs disagree")
        board = safe_path(root / halt_board.ARCHIVE)
        report["market_context"] = {
            "public_halt_notices": {
                name: halt_board.audit(board, cutoff)
                if cutoff <= at
                else {"status": "pending", "as_of_utc": cutoff.isoformat()}
                for name, cutoff in publication_cutoffs.items()
            },
            "opening_iex_at_regular_entry": snapshot(
                at, deadline, lambda: opening_at_entry(root, sip.RELEASE, at, opening, deadline)
            ),
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stored_time, help="Reconstruct a UTC audit cutoff")
    parser.add_argument("--retain", action="store_true", help="Write an immutable audit report")
    parser.add_argument("--include-dol-copy", action="store_true")
    parser.add_argument("--compare-entry-quotes", action="store_true")
    parser.add_argument("--include-market-context", action="store_true")
    parser.add_argument("--include-entry-publications", action="store_true")
    args = parser.parse_args()
    now = datetime.now(UTC)
    at = args.as_of or now
    try:
        if at > now:
            raise ValueError("The audit cutoff is in the future")
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        report = audit(
            root,
            at,
            include_dol_copy=args.include_dol_copy,
            compare_entry_quotes=args.compare_entry_quotes,
            include_market_context=args.include_market_context,
            include_entry_publications=args.include_entry_publications,
        )
        if args.retain:
            suffix = "-with-dol-copy" if args.include_dol_copy else ""
            if args.compare_entry_quotes:
                suffix += "-with-entry-comparison"
            if args.include_market_context:
                suffix += "-with-market-context"
            if args.include_entry_publications:
                suffix += "-with-entry-publications"
            publish(safe_path(root / ARCHIVE / f"{at:%Y%m%dT%H%M%S%fZ}{suffix}.json"), report)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
