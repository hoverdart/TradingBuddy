"""Measure market-data conditions at each second of verified IEX captures."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from compare_iex_opening_quotes import (
    PREFLIGHT,
    PREFLIGHT_DEADLINE,
    PREFLIGHT_SESSION,
    PREFLIGHT_START,
    verified_quote_capture,
)
from opening_quote_clock import quote_clock
from opening_receipt_publication import checked, now_utc, publish_timed_report, read_timed_report
from probe_alpaca_stream import (
    H1_ENTRY_MINUTES,
    MODEL_MINUTES,
    RESEARCH_MINUTES,
    SYMBOLS,
    opening_bounds,
)
from public_http_receipt import stamp
from verify_alpaca_stream import opening_capture, safe_read

SCOPE = "iex_quote_market_conditions_v1"
ARCHIVE = Path("data/quarantine") / "iex-quote-market-conditions-v1"
LATER_START = datetime(2026, 12, 4, 17, 42, tzinfo=UTC)
LATER_PREFLIGHT = Path("data/quarantine/iex-quote-policy-preflight/20261204T174200Z")
PAPER_QUOTE_REFERENCE = {
    "commit": "0d553cae7d4ad773fdbf13dec4c94e9b1c5aab49",
    "source": "drills/recovery.py",
    "max_age_ns": 2_000_000_000,
    "max_spread_bps": 10,
}


def paper_report(measurements, market_digest):
    return {
        "scope": "iex_paper_drill_quote_limit_comparison_v1",
        "quote_market_conditions_sha256": market_digest,
        "reference": PAPER_QUOTE_REFERENCE,
        "live_limit_status": "unreviewed",
        "windows": {
            name: {
                "quote_frames_sha256": row["quote_frames_sha256"],
                "comparison": row["paper_quote_comparison"],
            }
            for name, row in measurements.items()
        },
    }


def distribution(values):
    ordered = sorted(values)
    count = len(ordered)
    if not count:
        return {"count": 0}
    return {
        "count": count,
        "p50": str(ordered[(50 * count + 99) // 100 - 1]),
        "p95": str(ordered[(95 * count + 99) // 100 - 1]),
        "max": str(ordered[-1]),
    }


def summarize(cutoffs):
    result = {}
    for symbol in SYMBOLS:
        all_states = [row["symbols"][symbol] for row in cutoffs]
        usable = [item for item in all_states if item["status"] == "two_sided_quote"]
        result[symbol] = {
            "second_boundaries": len(all_states),
            "book_states": dict(Counter(item["status"] for item in all_states)),
            "event_age_ns": distribution(item["event_age_ns"] for item in usable),
            "spread_bps": distribution(Decimal(item["spread_bps"]) for item in usable),
        }
    return result


def paper_quote_outcome(state):
    if state["status"] != "two_sided_quote":
        return "no_usable_book"
    bid, ask = Decimal(state["bid"]), Decimal(state["ask"])
    stale = state["event_age_ns"] > PAPER_QUOTE_REFERENCE["max_age_ns"]
    wide = (ask - bid) * 20_000 > (ask + bid) * PAPER_QUOTE_REFERENCE["max_spread_bps"]
    return {
        (False, False): "within_quote_limits",
        (False, True): "spread_only",
        (True, False): "age_only",
        (True, True): "age_and_spread",
    }[stale, wide]


def paper_quote_counts(cutoffs):
    return {
        symbol: dict(Counter(paper_quote_outcome(row["symbols"][symbol]) for row in cutoffs))
        for symbol in SYMBOLS
    }


def capture_conditions(
    archive, session, opening, deadline, minutes, *, preflight_receipt=False, compare_paper=False
):
    frames, verification, finished, verification_sha = verified_quote_capture(
        archive, session, opening, deadline, minutes, preflight=preflight_receipt
    )
    raw = safe_read(archive / "manifest.json")
    if sha256(raw).hexdigest() != verification["manifest_sha256"]:
        raise ValueError("Capture manifest changed during market-condition verification")
    manifest = json.loads(raw)
    quote_proof = verification["quote_observations"]
    sampled = quote_clock(
        frames,
        opening=opening,
        minutes=minutes,
        started=stamp(manifest["started_at"]),
        finished=min(deadline, finished),
        subscriptions=[stamp(item) for item in manifest["subscriptions_at"]],
        continuous=True,
        allowed_channels={"b", "q", "s", "u"},
        mixed_frames=(),
        expected_frame_count=manifest["quote_frame_count"],
        sample_by_second=True,
    )
    cutoffs = sampled["cutoffs"]
    at_minute = [
        {
            "boundary_utc": row["boundary_utc"],
            "symbols": {
                symbol: {
                    key: value
                    for key, value in state.items()
                    if key not in {"bid", "ask", "spread_bps"}
                }
                for symbol, state in row["symbols"].items()
            },
        }
        for row in cutoffs[59::60]
    ]
    if sampled["status"] != "verified" or at_minute != quote_proof["cutoffs"]:
        raise ValueError(
            "Second-by-second visibility disagrees with the original minute verification"
        )

    result = {
        "feed": verification["feed"],
        "session_date_et": session.isoformat(),
        "measured_start_utc": opening.isoformat(),
        "measured_end_utc": (opening + timedelta(minutes=minutes)).isoformat(),
        "capture_finished_at_utc": finished.isoformat(),
        "manifest_sha256": verification["manifest_sha256"],
        "verification_sha256": verification_sha,
        "quote_frames_sha256": quote_proof["frames_sha256"],
        "quote_frames": sampled["quote_frames"],
        "symbols": summarize(cutoffs),
    }
    if minutes == RESEARCH_MINUTES:
        result["after_opening_range"] = summarize(cutoffs[MODEL_MINUTES * 60 :])
        result["h1_entry_boundary"] = cutoffs[H1_ENTRY_MINUTES * 60 - 1]
    if compare_paper:
        comparison = {"whole_window": paper_quote_counts(cutoffs)}
        if minutes == RESEARCH_MINUTES:
            comparison["after_opening_range"] = paper_quote_counts(cutoffs[MODEL_MINUTES * 60 :])
            boundary = result["h1_entry_boundary"]
            comparison["h1_entry_boundary"] = {
                "boundary_utc": boundary["boundary_utc"],
                "symbols": {
                    symbol: paper_quote_outcome(state)
                    for symbol, state in boundary["symbols"].items()
                },
            }
        result["paper_quote_comparison"] = comparison
    return result


def preflights(root, *, compare_paper=False):
    return {
        "earlier_regular_session": capture_conditions(
            checked(root / PREFLIGHT),
            PREFLIGHT_SESSION,
            PREFLIGHT_START.to_pydatetime(),
            PREFLIGHT_DEADLINE.to_pydatetime(),
            1,
            preflight_receipt=True,
            compare_paper=compare_paper,
        ),
        "later_regular_session": capture_conditions(
            checked(root / LATER_PREFLIGHT),
            PREFLIGHT_SESSION,
            LATER_START,
            LATER_START + timedelta(minutes=5, seconds=45),
            5,
            compare_paper=compare_paper,
        ),
    }


def opening_conditions(root, session, minutes, as_of, *, compare_paper=False):
    opening, deadline = opening_bounds(session, minutes=minutes)
    archive, manifest, blocker = opening_capture(root, session, as_of, minutes)
    if blocker:
        raise ValueError(f"Opening capture unavailable: {blocker}")
    publication = read_timed_report(archive / "verification.json", as_of)
    if publication is None:
        raise ValueError("Opening verification has not been published")
    verification, available = publication
    measurements = capture_conditions(
        archive, session, opening, deadline, minutes, compare_paper=compare_paper
    )
    if (
        measurements["manifest_sha256"] != sha256(manifest).hexdigest()
        or measurements["verification_sha256"] != sha256(verification).hexdigest()
        or available < stamp(measurements["capture_finished_at_utc"])
    ):
        raise ValueError("Opening verification no longer matches its published capture")
    return {**measurements, "verification_available_at_utc": available.isoformat()}, archive


def paper_quote_view(root, session, as_of):
    archive, _, blocker = opening_capture(root, session, as_of, RESEARCH_MINUTES)
    if blocker:
        return {"status": "not_observed", "reason": blocker}
    baseline = read_timed_report(archive / "quote-market-conditions.json", as_of)
    comparison = read_timed_report(archive / "quote-market-conditions-paper-quote.json", as_of)
    if baseline is None or comparison is None:
        return {"status": "not_observed", "reason": "paper_quote_comparison_not_published"}
    market_raw, market_time = baseline
    raw, published = comparison
    measurements, selected = opening_conditions(
        root, session, RESEARCH_MINUTES, as_of, compare_paper=True
    )
    replay = paper_report({"opening_session": measurements}, sha256(market_raw).hexdigest())
    if (
        selected != archive
        or published < market_time
        or market_time < stamp(measurements["verification_available_at_utc"])
        or json.loads(raw) != replay
        or json.loads(market_raw)["windows"]["opening_session"]
        != {name: value for name, value in measurements.items() if name != "paper_quote_comparison"}
    ):
        raise ValueError("Paper quote comparison disagrees with its archived opening inputs")
    return {
        "status": "verified",
        "basis": "post_capture_local_frame_receipts",
        "live_limit_status": replay["live_limit_status"],
        "receipt_sha256": sha256(raw).hexdigest(),
        "published_at_utc": published.isoformat(),
        "h1_entry_boundary": measurements["paper_quote_comparison"]["h1_entry_boundary"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preflights", action="store_true")
    mode.add_argument("--session", type=date.fromisoformat)
    parser.add_argument("--minutes", choices=(MODEL_MINUTES, RESEARCH_MINUTES), type=int)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--compare-paper-quote-limits", action="store_true")
    args = parser.parse_args()
    if args.preflights and args.minutes is not None:
        parser.error("--minutes requires --session")
    try:
        root = checked(args.root)
        if args.preflights:
            measurements = preflights(root, compare_paper=args.compare_paper_quote_limits)
            destination = checked(root / ARCHIVE / "regular-dec04.json")
            destination.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        else:
            measured, archive = opening_conditions(
                root,
                args.session,
                args.minutes or MODEL_MINUTES,
                now_utc(),
                compare_paper=args.compare_paper_quote_limits,
            )
            measurements = {"opening_session": measured}
            destination = archive / "quote-market-conditions.json"
        report = {
            "scope": SCOPE,
            "basis": "local_stream_receipt_clock_from_completed_archive",
            "sampling": "latest_visible_full_book_at_each_utc_second_end",
            "quantiles": "nearest_rank",
            "windows": {
                name: {key: value for key, value in row.items() if key != "paper_quote_comparison"}
                for name, row in measurements.items()
            },
        }
        publish_timed_report(destination, report)
        if args.compare_paper_quote_limits:
            comparison_path = checked(destination.with_name(destination.stem + "-paper-quote.json"))
            report = paper_report(measurements, sha256(safe_read(destination)).hexdigest())
            publish_timed_report(comparison_path, report)
    except (OSError, TypeError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
