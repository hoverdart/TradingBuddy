"""Measure raw historical opening coverage on all DOL-listed 2025 claims dates."""

import argparse
import json
import re
from collections import Counter
from datetime import date, timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp

import audit_c26_iex_gap_receipts as gap_receipts
import audit_productivity_opening_history as history
import audit_ui_claims_2025_archive as claims
from audit_iex_opening_bar_versions import historical_request
from check_sector_data_pilot import archived_response_bytes
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/c26-2025-iex-opening-coverage-v1")
ARCHIVES = {
    "iex": ARCHIVE,
    "sip": Path("data/quarantine/c26-2025-sip-opening-coverage-v1"),
}
SYMBOLS = history.market.SYMBOLS
MINUTE = timedelta(minutes=1)
OPENING_MINUTES = history.market.OPENING_MINUTES
CLAIMS_GROUPS = ("both_increased", "other_verified_pair")


def plan(source, *, feed="iex"):
    if source["status"] != "verified_archive":
        raise ValueError("A published DOL edition archive is required")
    if feed not in ARCHIVES:
        raise ValueError("Historical opening coverage supports IEX and SIP")
    calendar = schedule(f"{claims.YEAR}-01-01", f"{claims.YEAR}-12-31")
    sessions = {row.Index.date(): row for row in calendar.itertuples()}
    dates = {}
    for label, edition in sorted(source["editions"].items()):
        row = sessions.get(date.fromisoformat(label))
        calendar_status = "no_exchange_session"
        request = None
        if row is not None:
            opening = row.open.to_pydatetime()
            length = (row.close - row.open) // MINUTE
            calendar_status = "shortened_session" if length < 390 else "regular_session"
            if length >= OPENING_MINUTES:
                request = historical_request(
                    opening, symbols=SYMBOLS, minutes=OPENING_MINUTES, feed=feed
                )
        dates[label] = {
            "edition_status": edition["status"],
            "claims_pair_status": source["pairs"].get(label, {}).get("status", "no_prior_edition"),
            "calendar_status": calendar_status,
            "request": request,
        }
    return {
        "scope": f"c26_2025_historical_{feed}_opening_coverage",
        "claims_archive_sha256": source["report_sha256"],
        "claims_available_at_utc": source["available_at_utc"],
        "symbols": list(SYMBOLS),
        "feed": feed,
        "adjustment": "raw",
        "opening_minutes": OPENING_MINUTES,
        "availability_basis": "historical_rest_retrieval",
        "dates": dates,
    }


def coverage(opening, bars):
    missing = {symbol: [] for symbol in SYMBOLS}
    for minute in range(1, OPENING_MINUTES + 1):
        start = opening + (minute - 1) * MINUTE
        for symbol in SYMBOLS:
            if (symbol, start) not in bars:
                missing[symbol].append(minute)
    absent = set().union(*missing.values())
    return {
        "paired_minutes": OPENING_MINUTES - len(absent),
        "consecutive_paired_minutes_from_open": min(absent, default=OPENING_MINUTES + 1) - 1,
        "missing_minute_numbers_by_symbol": missing,
    }


def reconstruct(folder, binding, started):
    if stamp(binding["claims_available_at_utc"]) > started:
        raise ValueError("Historical collection precedes its edition-date binding")
    days, upper = {}, started
    for label, scope in binding["dates"].items():
        if scope["request"] is None:
            days[label] = {"status": "no_opening_window"}
            continue
        source, bars = history.reconstruct(
            checked(folder / label), date.fromisoformat(label), upper, feed=binding["feed"]
        )
        if source["request"] != scope["request"]:
            raise ValueError("Historical archive disagrees with the bound request")
        upper = stamp(source["page_handoffs_utc"][-1])
        days[label] = {**source, **coverage(stamp(source["request"]["start"]), bars)}
    included = [row for row in days.values() if row.get("paired_minutes") is not None]
    matched = [
        row
        for label, row in days.items()
        if binding["dates"][label]["claims_pair_status"] == "verified_pair"
        and row.get("paired_minutes") is not None
    ]
    return {
        **binding,
        "last_page_handoff_utc": upper.isoformat(),
        "coverage": days,
        "paired_minute_counts": dict(Counter(str(row["paired_minutes"]) for row in included)),
        "paired_minute_counts_with_verified_claims_pair": dict(
            Counter(str(row["paired_minutes"]) for row in matched)
        ),
    }


def started_at(folder):
    marker = json.loads(checked(folder / "started.json").read_bytes())
    if not marker["requests_version"]:
        raise ValueError("Historical archive lacks transport metadata")
    return stamp(marker["started_at_utc"]), marker["requests_version"]


def collect(folder, binding, started):
    client = HistoricalReceiptClient(Credentials.from_environment())
    for label, row in binding["dates"].items():
        if row["request"] is not None:
            path = checked(folder / label / "historical-bars.json")
            archived_response_bytes(path, "bars", row["request"], client)
    publish_timed_report(checked(folder / "coverage.json"), reconstruct(folder, binding, started))


def verify(folder, binding, published):
    raw, available = published
    started, transport = started_at(folder)
    evidence = json.loads(raw)
    if (
        json.loads(checked(folder / "plan.json").read_bytes()) != binding
        or evidence != reconstruct(folder, binding, started)
        or stamp(evidence["last_page_handoff_utc"]) > available
    ):
        raise ValueError("Historical coverage disagrees with its receipts or clock")
    return {
        **evidence,
        "status": "verified_archive",
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "requests_version": transport,
        "report_sha256": sha256(raw).hexdigest(),
    }


def archive_folder(parent, name):
    if name is None or re.fullmatch(r"tmp[a-z0-9_]+", name) is None:
        raise ValueError("Provide a retained archive directory name")
    return checked(parent / name)


def check_gaps(parent, source, args, cutoff):
    folder = archive_folder(parent, args.archive)
    gap_root = checked(folder / "gap-checks")
    if args.mode == "verify-gaps":
        gap_folder = archive_folder(gap_root, args.gap_archive)
        gap_publication = read_timed_report(checked(gap_folder / "gap-coverage.json"), cutoff)
        if gap_publication is None:
            return {"status": "not_observed"}
    published = read_timed_report(checked(folder / "coverage.json"), cutoff)
    if published is None:
        raise ValueError("Publish the original IEX opening coverage before rechecking gaps")
    coverage = verify(folder, plan(claims.verify(source, cutoff)), published)
    if args.mode == "collect-gaps":
        return gap_receipts.collect(gap_root, coverage)
    return gap_receipts.verify(gap_folder, coverage, gap_publication)


def compare_coverage(iex, sip):
    if (
        (iex["feed"], sip["feed"]) != ("iex", "sip")
        or iex["claims_archive_sha256"] != sip["claims_archive_sha256"]
        or iex["symbols"] != sip["symbols"]
        or iex["adjustment"] != sip["adjustment"]
        or iex["opening_minutes"] != sip["opening_minutes"]
        or iex["dates"].keys() != sip["dates"].keys()
    ):
        raise ValueError("Expected verified IEX and SIP coverage on the same claims calendar")
    differences = {}
    for label, row in iex["dates"].items():
        other = sip["dates"][label]
        request = row["request"]
        expected = request if request is None else {**request, "feed": "sip"}
        if other != {**row, "request": expected}:
            raise ValueError(f"Historical opening scope differs on {label}")
        if request is None:
            continue
        missing = {}
        for symbol in iex["symbols"]:
            left = set(iex["coverage"][label]["missing_minute_numbers_by_symbol"][symbol])
            right = set(sip["coverage"][label]["missing_minute_numbers_by_symbol"][symbol])
            if left or right:
                missing[symbol] = {
                    "missing_in_iex_only": sorted(left - right),
                    "missing_in_sip_only": sorted(right - left),
                    "missing_in_both_feeds": sorted(left & right),
                }
        if missing:
            differences[label] = missing
    return {
        "status": "compared",
        "scope": "c26_2025_separate_historical_feed_coverage",
        "claims_archive_sha256": iex["claims_archive_sha256"],
        "release_dates": len(iex["dates"]),
        "feeds": {
            report["feed"]: {
                key: report[key]
                for key in (
                    "archive",
                    "report_sha256",
                    "available_at_utc",
                    "paired_minute_counts",
                    "paired_minute_counts_with_verified_claims_pair",
                )
            }
            for report in (iex, sip)
        },
        "minutes_with_missing_bars": differences,
    }


def claims_group_counts(rows):
    totals = dict.fromkeys(CLAIMS_GROUPS, 0)
    by_quarter = {f"Q{number}": dict.fromkeys(CLAIMS_GROUPS, 0) for number in range(1, 5)}
    for day, row in rows:
        group = row["claims_group"]
        quarter = f"Q{(date.fromisoformat(day).month - 1) // 3 + 1}"
        totals[group] += 1
        by_quarter[quarter][group] += 1
    return {"totals": totals, "by_quarter": by_quarter}


def cohort_report(source, iex, sip, comparison):
    """Count eligible inputs for the existing claims condition without running a strategy."""
    if source["report_sha256"] != comparison["claims_archive_sha256"]:
        raise ValueError("Opening bars refer to a different DOL edition archive")
    rows = {}
    for label, scope in iex["dates"].items():
        matched = scope["claims_pair_status"] == "verified_pair"
        changes = (
            {
                series: source["edition_facts"][label][series]["published_weekly_change"]
                for series in claims.SERIES
            }
            if matched
            else {}
        )
        group = None
        if matched:
            group = (
                "both_increased"
                if all(change > 0 for change in changes.values())
                else "other_verified_pair"
            )
        complete = {
            report["feed"]: report["coverage"][label].get("paired_minutes") == OPENING_MINUTES
            for report in (iex, sip)
        }
        rows[label] = {
            "claims_group": group,
            "claims_pair_status": scope["claims_pair_status"],
            "calendar_status": scope["calendar_status"],
            "published_weekly_changes": changes,
            "full_paired_opening": complete,
        }
    matched = [(label, row) for label, row in rows.items() if row["claims_group"] is not None]
    regular = [
        (label, row) for label, row in matched if row["calendar_status"] == "regular_session"
    ]
    complete = {
        feed: claims_group_counts(
            (label, row) for label, row in regular if row["full_paired_opening"][feed]
        )
        for feed in ARCHIVES
    }
    return {
        "status": "input_coverage_measured",
        "scope": "c26_2025_claims_condition_input_coverage",
        "claims_archive_sha256": source["report_sha256"],
        "source_reports": comparison["feeds"],
        "availability_basis": "historical_rest_retrieval",
        "original_opening_availability": "unverified",
        "simultaneous_release_screen": "unverified",
        "verified_pairs": claims_group_counts(matched),
        "regular_session_verified_pairs": claims_group_counts(regular),
        "full_regular_openings_by_feed": complete,
        "full_regular_openings_in_both_feeds": claims_group_counts(
            (label, row) for label, row in regular if all(row["full_paired_opening"].values())
        ),
        "dates": rows,
    }


def compare_archives(root, source, args, cutoff, *, cohort=False):
    published = []
    for feed, name in (("iex", args.iex_archive), ("sip", args.sip_archive)):
        folder = archive_folder(checked(root / ARCHIVES[feed]), name)
        receipt = read_timed_report(checked(folder / "coverage.json"), cutoff)
        if receipt is None:
            return {"status": "not_observed"}
        published.append((feed, folder, receipt))
    edition_archive = claims.verify(source, cutoff, include_facts=cohort)
    reports = [
        verify(folder, plan(edition_archive, feed=feed), receipt)
        for feed, folder, receipt in published
    ]
    comparison = compare_coverage(*reports)
    return cohort_report(edition_archive, *reports, comparison) if cohort else comparison


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode",
        choices=("plan", "collect", "verify", "collect-gaps", "verify-gaps", "compare", "cohort"),
    )
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--claims-archive", required=True)
    parser.add_argument("--archive")
    parser.add_argument("--feed", choices=ARCHIVES, default="iex")
    parser.add_argument("--gap-archive")
    parser.add_argument("--iex-archive")
    parser.add_argument("--sip-archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (
        args.mode not in {"verify", "verify-gaps", "compare", "cohort"} or args.as_of > clock
    ):
        parser.error("Only read-only modes accept a past cutoff")
    if args.gap_archive is not None and args.mode != "verify-gaps":
        parser.error("Only verify-gaps accepts a gap archive name")
    if args.mode in {"collect-gaps", "verify-gaps"} and args.feed != "iex":
        parser.error("Exact-minute IEX gap checks require the IEX archive")
    if args.mode not in {"compare", "cohort"} and (
        args.iex_archive is not None or args.sip_archive is not None
    ):
        parser.error("Use the feed-specific archive flags with compare or cohort")
    cutoff = args.as_of or clock
    try:
        root = _check(args.root, collection=True)
        parent = checked(root / ARCHIVES[args.feed])
        source = archive_folder(checked(root / claims.ARCHIVE), args.claims_archive)
        if args.mode in {"compare", "cohort"}:
            report = compare_archives(root, source, args, cutoff, cohort=args.mode == "cohort")
        elif args.mode in {"collect-gaps", "verify-gaps"}:
            report = check_gaps(parent, source, args, cutoff)
        elif args.mode == "verify":
            folder = archive_folder(parent, args.archive)
            published = read_timed_report(checked(folder / "coverage.json"), cutoff)
            if published is None:
                report = {"status": "not_observed"}
            else:
                binding = plan(claims.verify(source, cutoff), feed=args.feed)
                report = verify(folder, binding, published)
        else:
            binding = plan(claims.verify(source, cutoff), feed=args.feed)
            report = binding
            if args.mode == "collect":
                if args.archive is None:
                    parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                    folder = Path(mkdtemp(dir=parent))
                    publish(
                        checked(folder / "started.json"),
                        {
                            "started_at_utc": now_utc().isoformat(),
                            "requests_version": version("requests"),
                        },
                    )
                else:
                    folder = archive_folder(parent, args.archive)
                started, transport = started_at(folder)
                publish(checked(folder / "plan.json"), binding)
                path = checked(folder / "coverage.json")
                publication = read_timed_report(path, now_utc())
                if publication is None:
                    if transport != version("requests"):
                        raise ValueError(
                            "Resume requires the recorded historical transport version"
                        )
                    collect(folder, binding, started)
                    publication = read_timed_report(path, now_utc())
                report = verify(folder, binding, publication)
    except (*claims.UNREADABLE, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))
    return int(report.get("status") == "not_observed")


if __name__ == "__main__":
    raise SystemExit(main())
