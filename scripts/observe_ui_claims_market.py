"""Pair December claims receipts with point-in-time IWM and SPY IEX snapshots."""

import argparse
import json
from datetime import date, timedelta
from pathlib import Path

import audit_ui_claims_vintages as claims
import observe_productivity_market as market
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check

CONTEXT = {
    date(2026, 12, 24): "shortened_holiday_session",
    date(2026, 12, 31): "year_end_session",
}
WEEK = timedelta(days=7)
UNREADABLE = (*claims.UNREADABLE, RuntimeError)


def plan(day, windows):
    return {
        **market.plan(
            windows,
            session=day,
            mark=claims.scheduled_at(day),
            scope="c26_claims_and_iex_snapshots_v1",
        ),
        "calendar_context": CONTEXT[day],
        "prior_claims_release_date_et": str(day - WEEK),
    }


def verified_attempts(archive, day, cutoff):
    return {
        name: row
        for name, row in claims.scheduled_attempts(archive, day, cutoff).items()
        if row["status"] == "verified"
    }


def source_pairs(archive, day, cutoff):
    prior_day = day - WEEK
    try:
        previous = verified_attempts(archive, prior_day, cutoff)
        current = verified_attempts(archive, day, cutoff)
    except UNREADABLE as error:
        return {"status": "invalid_archive", "reason": str(error), "pairs": {}}
    if not previous:
        return {"status": "prior_edition_not_observed", "pairs": {}}
    prior_name, prior = min(previous.items(), key=lambda item: stamp(item[1]["available_at_utc"]))
    pairs = {}
    for name, edition in current.items():
        try:
            (pair,) = claims.reconcile_editions([prior, edition])
        except ValueError as error:
            pairs[name] = {"status": "unmatched_revision", "reason": str(error)}
            continue
        available = max(stamp(prior["available_at_utc"]), stamp(edition["available_at_utc"]))
        pairs[name] = {
            **pair,
            "status": "verified_pair",
            "available_at_utc": available.isoformat(),
            "prior_attempt": prior_name,
            "prior_receipt_sha256": prior["receipt_sha256"],
            "current_receipt_sha256": edition["receipt_sha256"],
        }
    return {"status": "checked" if current else "current_edition_not_observed", "pairs": pairs}


def readout(archive, folder, day, cutoff, windows):
    sources = source_pairs(archive, day, cutoff)
    snapshots = {}
    for _, slots in windows.values():
        for name, sample in slots.items():
            try:
                row = market.read_slot(folder, name, sample, cutoff, session=day)
            except UNREADABLE as error:
                row = {"status": "invalid_archive", "reason": str(error)}
            if row["status"] == "observed":
                available = stamp(row["available_at_utc"])
                row["claims_pairs_visible_at_publication"] = [
                    attempt
                    for attempt, pair in sources["pairs"].items()
                    if pair["status"] == "verified_pair"
                    and stamp(pair["available_at_utc"]) <= available
                ]
            snapshots[name] = row
    opening_cutoff = (
        windows["opening"][1][f"m{market.OPENING_MINUTES:02d}_first"].bar_start + market.MINUTE
    )
    opening_at_cutoff = None
    if cutoff >= opening_cutoff:
        opening_at_cutoff = market.opening_summary(
            {
                name: row
                if row["status"] == "observed" and stamp(row["available_at_utc"]) <= opening_cutoff
                else {}
                for name, row in snapshots.items()
            }
        )
    return {
        **plan(day, windows),
        "as_of_utc": cutoff.isoformat(),
        "claims": sources,
        "snapshots": snapshots,
        "opening_minute_bars": market.opening_summary(snapshots),
        "opening_cutoff_utc": opening_cutoff.isoformat(),
        "opening_minute_bars_at_cutoff": opening_at_cutoff,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "preflight", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat, choices=tuple(CONTEXT))
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > clock):
        parser.error("Only status accepts a past cutoff")
    local_day = clock.astimezone(claims.EASTERN).date()
    day = args.session or (local_day if args.mode == "run-due" else min(CONTEXT))
    try:
        archive = checked(_check(args.root, collection=True) / claims.ARCHIVE)
        root = checked(archive / "iex-opening-snapshots")
        if day not in CONTEXT:
            report = {"status": "outside_capture_window"}
        elif args.mode == "preflight":
            report = market.preflight(root)
        else:
            windows = market.calendar_windows(day, claims.scheduled_at(day))
            folder = checked(root / "scheduled" / str(day))
            if args.mode == "plan":
                report = plan(day, windows)
            elif args.mode == "run-due" and not market.run_due(folder, clock, windows, session=day):
                report = {"status": "outside_capture_window"}
            else:
                report = readout(archive, folder, day, args.as_of or now_utc(), windows)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(args.mode == "preflight" and report["status"] != "observed")


if __name__ == "__main__":
    raise SystemExit(main())
