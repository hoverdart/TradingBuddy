"""Compare archived IEX quote receipts at the scheduled FOMC clocks."""

import argparse
import json
from datetime import date
from pathlib import Path

import observe_fomc_publication as publication
import observe_fomc_quote_window as quotes
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import now_utc, stamp
from verify_alpaca_stream import safe_read

from tradingbuddy.data.access import _check

READ_ERRORS = (OSError, KeyError, RuntimeError, TypeError, ValueError)
SIDES = ("before", "after")


def quote_window(root, plan, session, as_of, *, comparison):
    ready = stamp(plan["window_end_utc"]) + quotes.stream.GRACE
    window = {**plan, "observation_through_utc": ready.isoformat()}
    if as_of < ready:
        return {**window, "status": "pending"}

    checkpoint = plan["checkpoint"]
    attempt = root / quotes.ARCHIVE / plan["session_date_et"] / checkpoint
    try:
        try:
            manifest = json.loads(safe_read(attempt / "stream" / "manifest.json"))
        except FileNotFoundError:
            return {**window, "status": "no_completed_receipt"}
        finished = stamp(manifest["finished_at"])
        if finished > as_of:
            return {**window, "status": "no_completed_receipt"}
        report = quotes.verify(root, attempt, session, checkpoint, comparison=comparison)
        if stamp(report["scheduled_mark_utc"]) != stamp(plan["scheduled_mark_utc"]):
            raise ValueError("Archived quote clock differs from the verified calendar plan")
        evidence = {
            **window,
            "finished_at_utc": finished.isoformat(),
            "frames_sha256": report["frames_sha256"],
            "calendar_receipt_sha256": report["calendar_binding"]["calendar_receipt_sha256"],
        }
        if not report["transport_complete"]:
            return {**evidence, "status": "incomplete", "interruption": report["interruption"]}
        cadence = report["receipt_cadence"]["symbols"]
        symbols = {
            symbol: {
                side: {
                    **row["received_by_event_second_end"][side],
                    "longest_receipt_gap_ms": cadence[symbol][side]["longest_gap_milliseconds"],
                    "median_two_sided_quote_age_at_receipt_ms": cadence[symbol][side][
                        "median_two_sided_quote_age_at_receipt_ms"
                    ],
                }
                for side in SIDES
            }
            for symbol, row in report["symbols"].items()
        }
    except READ_ERRORS as error:
        return {**window, "status": "unverifiable", "reason": str(error)}
    return {**evidence, "status": "verified", "symbols": symbols}


def publication_window(root, session, checkpoint, mark, as_of):
    start, end = mark - publication.BEFORE, mark + publication.AFTER
    window = {
        "first_scheduled_poll_utc": start.isoformat(),
        "last_scheduled_poll_utc": end.isoformat(),
        "actual_event_start": "unmeasured",
    }
    try:
        folder = quotes.checked_path(root / publication.ARCHIVE / session.isoformat() / checkpoint)
        report = publication.audit(folder, session, checkpoint, as_of)
    except READ_ERRORS as error:
        return {**window, "status": "unverifiable", "reason": str(error)}

    first = report["first_target_page_receipt"]
    scheduled = sum(
        start <= stamp(item["requested_at_utc"]) < end + publication.POLL_INTERVAL
        for item in report["observations"]
    )
    if first is not None:
        status = "target_observed"
    elif as_of <= end:
        status = "pending"
    else:
        status = "target_not_observed" if scheduled else "no_scheduled_receipts"
    return {
        **window,
        "status": status,
        "url": report["url"],
        "scheduled_poll_receipts": scheduled,
        "first_target_page_receipt": first,
        "last_non_target_page_receipt_before_first": report[
            "last_non_target_page_receipt_before_first"
        ],
        "latest_page_receipt": report["latest_page_receipt"],
        "invalid_attempts": report["invalid_attempts"],
    }


def spread_change(sides):
    before, after = (sides[side]["median_by_second_bps"] for side in SIDES)
    return round(after - before, 6) if before is not None and after is not None else None


def compare_windows(meeting, comparison):
    if meeting["status"] != "verified" or comparison["status"] != "verified":
        return {"status": "awaiting_verified_windows"}
    matched_clock = quotes.clock_on_session(
        date.fromisoformat(comparison["session_date_et"]), stamp(meeting["scheduled_mark_utc"])
    )
    if matched_clock != stamp(comparison["scheduled_mark_utc"]):
        return {"status": "clock_mismatch"}
    changes = {}
    for symbol in meeting["symbols"]:
        event_change = spread_change(meeting["symbols"][symbol])
        matched_change = spread_change(comparison["symbols"][symbol])
        changes[symbol] = {
            "meeting_after_minus_before_spread_bps": event_change,
            "comparison_after_minus_before_spread_bps": matched_change,
            "meeting_minus_comparison_change_bps": round(event_change - matched_change, 6)
            if event_change is not None and matched_change is not None
            else None,
        }
    return {"status": "verified_windows", "symbols": changes}


def audit(root, session, as_of):
    checkpoints = {}
    for checkpoint in quotes.SLOTS:
        meeting_plan = quotes.plan(root, session, checkpoint, as_of)
        comparison_plan = quotes.plan(root, session, checkpoint, as_of, comparison=True)
        meeting = quote_window(root, meeting_plan, session, as_of, comparison=False)
        comparison = quote_window(root, comparison_plan, session, as_of, comparison=True)
        checkpoints[checkpoint] = {
            "meeting_quotes": meeting,
            "comparison_quotes": comparison,
            "meeting_publication": publication_window(
                root, session, checkpoint, stamp(meeting_plan["scheduled_mark_utc"]), as_of
            ),
            "spread_comparison": compare_windows(meeting, comparison),
        }
        if checkpoint == "statement":
            mark = stamp(meeting_plan["scheduled_mark_utc"])
            companions = (
                publication.COMPANIONS
                if meeting_plan["reference_economic_projections_planned"]
                else ("implementation_note",)
            )
            checkpoints[checkpoint]["companion_publications"] = {
                name: publication_window(root, session, name, mark, as_of) for name in companions
            }
    return {
        "scope": "descriptive_fomc_iex_quote_and_public_page_receipts",
        "as_of_utc": as_of.isoformat(),
        "reference_fomc_session_et": session.isoformat(),
        "comparison_session_et": quotes.observation_day(session, True).isoformat(),
        "feed": "iex",
        "checkpoints": checkpoints,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp, help="UTC receipt cutoff for replay")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        now = now_utc()
        if args.as_of is not None and args.as_of > now:
            raise ValueError("The receipt cutoff cannot be in the future")
        report = audit(root, args.session, args.as_of or now)
    except READ_ERRORS as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
