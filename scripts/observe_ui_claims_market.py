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
SERIES = ("initial_claims", "continuing_claims")
PRIOR_FIELDS = ("week_ending", "advance")
CURRENT_FIELDS = (*PRIOR_FIELDS, "previous_advance", "previous_revised", "published_weekly_change")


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
        if row["status"] == "verified" and stamp(row["available_at_utc"]) <= cutoff
    }


def edition_conflicts(side, attempts, fields):
    ordered = sorted(attempts.items(), key=lambda item: stamp(item[1]["available_at_utc"]))
    if not ordered:
        return []
    first_name, first = ordered[0]
    conflicts = []
    for series in SERIES:
        for field in fields:
            initial = first[series][field]
            for name, edition in ordered[1:]:
                value = edition[series][field]
                if value != initial:
                    conflicts.append(
                        {
                            "edition_role": side,
                            "series": series,
                            "field": field,
                            "attempt_values": {first_name: initial, name: value},
                            "available_at_utc": edition["available_at_utc"],
                        }
                    )
                    break
    return conflicts


def pair_fields(pair, day, prior_day, name, prior_name, edition, prior):
    for series in SERIES:
        row = edition[series]
        original = prior[series]
        pair[series].update(
            {
                "week_ending": row["week_ending"],
                "prior_week_ending": original["week_ending"],
                "advance": row["advance"],
                "previous_advance": original["advance"],
                "previous_revised": row["previous_revised"],
                "published_weekly_change": row["published_weekly_change"],
                "citations": {
                    field: f"{day}/{name}#{series}/{field}"
                    for field in ("advance", "previous_revised", "published_weekly_change")
                }
                | {"previous_advance": f"{prior_day}/{prior_name}#{series}/advance"},
            }
        )


def source_pairs(archive, day, cutoff):
    prior_day = day - WEEK
    try:
        previous = verified_attempts(archive, prior_day, cutoff)
        current = verified_attempts(archive, day, cutoff)
    except UNREADABLE as error:
        return {"status": "invalid_archive", "reason": str(error), "pairs": {}}
    conflicts = [
        *edition_conflicts("prior", previous, PRIOR_FIELDS),
        *edition_conflicts("current", current, CURRENT_FIELDS),
    ]
    if not previous:
        return {"status": "prior_edition_not_observed", "pairs": {}, "conflicts": conflicts}
    prior_name, prior = min(previous.items(), key=lambda item: stamp(item[1]["available_at_utc"]))
    pairs = {}
    for name, edition in current.items():
        try:
            (pair,) = claims.reconcile_editions([prior, edition])
            pair_fields(pair, day, prior_day, name, prior_name, edition, prior)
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
    status = (
        "conflicting_editions"
        if conflicts
        else "checked"
        if current
        else "current_edition_not_observed"
    )
    return {"status": status, "pairs": pairs, "conflicts": conflicts}


def visible_conflicts(sources, cutoff):
    return [row for row in sources.get("conflicts", []) if stamp(row["available_at_utc"]) <= cutoff]


def visible_pair_names(sources, cutoff):
    if visible_conflicts(sources, cutoff):
        return []
    return [
        name
        for name, pair in sources["pairs"].items()
        if pair["status"] == "verified_pair" and stamp(pair["available_at_utc"]) <= cutoff
    ]


def paired_opening_coverage(snapshots):
    """Summarize synchronized minute inputs and surface changed bar versions."""
    missing = {symbol: [] for symbol in market.SYMBOLS}
    changed = {symbol: [] for symbol in market.SYMBOLS}
    paired, usable = 0, []
    for minute in range(1, market.OPENING_MINUTES + 1):
        observed, conflict = True, False
        for symbol in market.SYMBOLS:
            hashes = set(market.opening_bar_hashes(snapshots, symbol, minute).values()) - {None}
            if not hashes:
                missing[symbol].append(minute)
                observed = False
            elif len(hashes) > 1:
                changed[symbol].append(minute)
                conflict = True
        if observed:
            paired += 1
            if not conflict:
                usable.append(minute)
    prefix = next(
        (expected - 1 for expected, actual in enumerate(usable, 1) if expected != actual),
        len(usable),
    )
    return {
        "expected_minutes": market.OPENING_MINUTES,
        "paired_minutes": paired,
        "paired_minutes_without_observed_changes": len(usable),
        "consecutive_paired_minutes_from_open_without_observed_changes": prefix,
        "missing_minute_numbers_by_symbol": missing,
        "changed_minute_numbers_by_symbol": changed,
    }


def readout(archive, folder, day, cutoff, windows):
    sources = source_pairs(archive, day, cutoff)
    snapshots = {}
    for _, slots in windows.values():
        for name, sample in slots.items():
            row = market.read_slot(folder, name, sample, cutoff, session=day)
            if row["status"] == "observed":
                available = stamp(row["available_at_utc"])
                published_sources = (
                    source_pairs(archive, day, available)
                    if sources["status"] == "invalid_archive" and available < cutoff
                    else sources
                )
                row["claims_pairs_visible_at_publication"] = visible_pair_names(
                    published_sources, available
                )
            snapshots[name] = row
    opening_cutoff = (
        windows["opening"][1][f"m{market.OPENING_MINUTES:02d}_first"].bar_start + market.MINUTE
    )
    opening_at_cutoff = None
    opening_inputs = None
    if cutoff >= opening_cutoff:
        visible = {
            name: row
            if row["status"] == "observed" and stamp(row["available_at_utc"]) <= opening_cutoff
            else {}
            for name, row in snapshots.items()
        }
        opening_at_cutoff = market.opening_summary(visible)
        opening_sources = (
            sources if cutoff == opening_cutoff else source_pairs(archive, day, opening_cutoff)
        )
        visible_names = visible_pair_names(opening_sources, opening_cutoff)
        opening_inputs = {
            "claims_status": opening_sources["status"],
            "verified_claims_pairs": visible_names,
            "claims_evidence": {name: opening_sources["pairs"][name] for name in visible_names},
            "claims_conflicts": visible_conflicts(opening_sources, opening_cutoff),
            "paired_minute_bars": paired_opening_coverage(visible),
        }
    return {
        **plan(day, windows),
        "as_of_utc": cutoff.isoformat(),
        "claims": sources,
        "snapshots": snapshots,
        "opening_minute_bars": market.opening_summary(snapshots),
        "paired_opening_minute_bars": paired_opening_coverage(snapshots),
        "opening_cutoff_utc": opening_cutoff.isoformat(),
        "opening_minute_bars_at_cutoff": opening_at_cutoff,
        "opening_inputs_at_cutoff": opening_inputs,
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
