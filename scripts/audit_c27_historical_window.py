"""Measure historical minute coverage around quarterly household-credit releases."""

import argparse
import json
from datetime import date, timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from tempfile import mkdtemp

import audit_c26_iex_gap_receipts as gap_receipts
import audit_nyfed_household_debt_context as context
from audit_iex_opening_bar_versions import historical_request
from audit_productivity_opening_history import reconstruct_window
from check_sector_data_pilot import archived_response_bytes
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/c27-iex-release-window-v1")
ARCHIVES = {"iex": ARCHIVE, "sip": Path("data/quarantine/c27-sip-release-window-v1")}
SYMBOLS = ("XLF", "SPY")
MINUTE = timedelta(minutes=1)
HORIZONS = (5, 15, 30, 60)


def plan(source, *, feed="iex"):
    if source.get("scope") != "c27_household_credit_release_context":
        raise ValueError("A verified household-credit release context archive is required")
    releases = [
        (row["release_date_et"], stamp(row["household_credit_scheduled_at_utc"]))
        for row in source["editions"].values()
    ]
    return window_plan(
        releases,
        source,
        feed=feed,
        symbols=SYMBOLS,
        scope=f"c27_historical_{feed}_release_window_coverage",
    )


def window_plan(releases, source, *, feed, symbols, scope):
    if feed not in ARCHIVES:
        raise ValueError("Historical coverage supports IEX and SIP")
    dates = {}
    for day, release in sorted(releases, key=lambda row: row[0]):
        start = release - MINUTE
        end = release + HORIZONS[-1] * MINUTE
        sessions = schedule(day, day)
        in_session = any(row.open <= start and end <= row.close for row in sessions.itertuples())
        if day in dates:
            raise ValueError("Duplicate release date")
        dates[day] = {
            "scheduled_release_at_utc": release.isoformat(),
            "request": historical_request(
                start, symbols=symbols, minutes=HORIZONS[-1] + 1, feed=feed
            )
            if in_session
            else None,
        }
    return {
        "scope": scope,
        "context_report_sha256": source["report_sha256"],
        "context_available_at_utc": source["available_at_utc"],
        "symbols": list(symbols),
        "feed": feed,
        "post_release_minutes": list(HORIZONS),
        "availability_basis": "historical_rest_retrieval",
        "dates": dates,
    }


def coverage(release, bars, symbols):
    # Minute 0 ends at release. Minute 1 begins at release and completes a minute later.
    missing = {
        symbol: [
            minute
            for minute in range(HORIZONS[-1] + 1)
            if (symbol, release + (minute - 1) * MINUTE) not in bars
        ]
        for symbol in symbols
    }
    absent = set().union(*missing.values())
    return {
        "missing_minute_numbers_by_symbol": missing,
        "preceding_minute_paired": 0 not in absent,
        "post_release_paired_minutes": {
            str(minutes): minutes - sum(1 <= number <= minutes for number in absent)
            for minutes in HORIZONS
        },
    }


def reconstruct(folder, binding, started):
    if stamp(binding["context_available_at_utc"]) > started:
        raise ValueError("Historical collection precedes its release-date binding")
    days, latest = {}, started
    for day, row in binding["dates"].items():
        request = row["request"]
        if request is None:
            days[day] = {"status": "outside_exchange_session"}
            continue
        release = stamp(row["scheduled_release_at_utc"])
        if release + HORIZONS[-1] * MINUTE > started:
            raise ValueError("Historical collection started before the end of a release window")
        evidence, bars = reconstruct_window(folder / day, date.fromisoformat(day), request, latest)
        latest = stamp(evidence["page_handoffs_utc"][-1])
        days[day] = {**evidence, **coverage(release, bars, binding["symbols"])}
    eligible = [row for row in days.values() if row["status"] == "verified_history"]
    return {
        **binding,
        "last_page_handoff_utc": latest.isoformat(),
        "coverage": days,
        "eligible_session_count": len(eligible),
        "sessions_with_preceding_minute_pair": sum(
            row["preceding_minute_paired"] for row in eligible
        ),
        "sessions_complete_including_preceding_minute": {
            str(minutes): sum(
                row["preceding_minute_paired"]
                and row["post_release_paired_minutes"][str(minutes)] == minutes
                for row in eligible
            )
            for minutes in HORIZONS
        },
    }


def verify(folder, publication, binding):
    raw, available = publication
    metadata = json.loads(checked(folder / "started.json").read_bytes())
    started = stamp(metadata["started_at_utc"])
    report = json.loads(raw)
    if (
        not metadata["requests_version"]
        or json.loads(checked(folder / "plan.json").read_bytes()) != binding
        or report != reconstruct(folder, binding, started)
        or stamp(report["last_page_handoff_utc"]) > available
    ):
        raise ValueError("Release-window coverage disagrees with its receipts or clock")
    return {
        **report,
        "status": "verified_archive",
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "requests_version": metadata["requests_version"],
        "report_sha256": sha256(raw).hexdigest(),
    }


def collect(folder, binding):
    transport = version("requests")
    metadata_path = checked(folder / "started.json")
    if not metadata_path.exists():
        publish(
            metadata_path, {"started_at_utc": now_utc().isoformat(), "requests_version": transport}
        )
    metadata = json.loads(metadata_path.read_bytes())
    publish(checked(folder / "plan.json"), binding)
    path = checked(folder / "coverage.json")
    if (publication := read_timed_report(path, now_utc())) is None:
        if metadata["requests_version"] != transport:
            raise ValueError("Resume requires the recorded historical transport version")
        started = stamp(metadata["started_at_utc"])
        client = None
        for day, row in binding["dates"].items():
            if row["request"] is None:
                continue
            destination = checked(folder / day / "historical-bars.json")
            if not destination.exists() and client is None:
                client = HistoricalReceiptClient(Credentials.from_environment())
            archived_response_bytes(destination, "bars", row["request"], client)
        publish_timed_report(path, reconstruct(folder, binding, started))
        publication = read_timed_report(path, now_utc())
        if publication is None:
            raise ValueError("The retained coverage report did not become available")
    return verify(folder, publication, binding)


def compare_coverage(iex, sip, *, scope="c27_separate_historical_release_window_feeds"):
    differences = {}
    for day, row in iex["coverage"].items():
        if row["status"] == "outside_exchange_session":
            continue
        other = sip["coverage"][day]
        missing = {}
        for symbol in iex["symbols"]:
            left = set(row["missing_minute_numbers_by_symbol"][symbol])
            right = set(other["missing_minute_numbers_by_symbol"][symbol])
            if left or right:
                missing[symbol] = {
                    "missing_in_iex_only": sorted(left - right),
                    "missing_in_sip_only": sorted(right - left),
                    "missing_in_both_feeds": sorted(left & right),
                }
        if missing:
            differences[day] = missing
    return {
        "status": "compared",
        "scope": scope,
        "context_report_sha256": iex["context_report_sha256"],
        "available_at_utc": max(
            stamp(report["available_at_utc"]) for report in (iex, sip)
        ).isoformat(),
        "release_dates": len(iex["dates"]),
        "feeds": {
            report["feed"]: {
                key: report[key]
                for key in (
                    "archive",
                    "available_at_utc",
                    "report_sha256",
                    "eligible_session_count",
                    "sessions_with_preceding_minute_pair",
                    "sessions_complete_including_preceding_minute",
                )
            }
            for report in (iex, sip)
        },
        "minutes_with_missing_bars": differences,
    }


def compare(root, release, calendar, names, cutoff):
    retained = []
    for feed, name in names.items():
        folder = context.attempt(checked(root / ARCHIVES[feed]), name)
        publication = read_timed_report(checked(folder / "coverage.json"), cutoff)
        if publication is None:
            return {"status": "not_observed"}
        retained.append((feed, folder, publication))
    source = context.verify(calendar, release, min(receipt[1] for _, _, receipt in retained))
    reports = [
        verify(folder, publication, plan(source, feed=feed))
        for feed, folder, publication in retained
    ]
    return compare_coverage(*reports)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("plan", "collect", "verify", "compare", "collect-gaps", "verify-gaps")
    )
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--household-archive", required=True)
    parser.add_argument("--context-archive", required=True)
    parser.add_argument("--archive")
    parser.add_argument("--feed", choices=ARCHIVES)
    parser.add_argument("--iex-archive")
    parser.add_argument("--sip-archive")
    parser.add_argument("--gap-archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (
        args.mode not in {"verify", "compare", "verify-gaps"} or args.as_of > clock
    ):
        parser.error("Only read-only modes accept a past cutoff")
    if args.mode == "compare" and (args.feed is not None or args.archive is not None):
        parser.error("Compare requires the two feed-specific archive flags")
    if args.mode != "compare" and (args.iex_archive is not None or args.sip_archive is not None):
        parser.error("Use the feed-specific archive flags with compare")
    if args.gap_archive is not None and args.mode != "verify-gaps":
        parser.error("Use the gap archive flag with verify-gaps")
    cutoff = args.as_of or clock
    feed = args.feed or "iex"
    gap_mode = args.mode in {"collect-gaps", "verify-gaps"}
    if gap_mode and feed != "iex":
        parser.error("Exact-minute gap checks require the IEX archive")
    try:
        root = _check(args.root, collection=True)
        release = context.attempt(checked(root / context.household.ARCHIVE), args.household_archive)
        calendar = context.attempt(checked(root / context.ARCHIVE), args.context_archive)
        if args.mode == "compare":
            names = {"iex": args.iex_archive, "sip": args.sip_archive}
            report = compare(root, release, calendar, names, cutoff)
            print(json.dumps(report, indent=2, sort_keys=True))
            return
        parent = checked(root / ARCHIVES[feed])
        uses_retained_coverage = args.mode == "verify" or gap_mode
        folder = (
            context.attempt(parent, args.archive)
            if args.archive or uses_retained_coverage
            else None
        )
        if gap_mode:
            gap_root = checked(folder / "gap-checks")
            if args.mode == "verify-gaps":
                gap_folder = context.attempt(gap_root, args.gap_archive)
                gap_publication = read_timed_report(
                    checked(gap_folder / "gap-coverage.json"), cutoff
                )
                if gap_publication is None:
                    print(json.dumps({"status": "not_observed"}))
                    return
        if uses_retained_coverage:
            publication = read_timed_report(checked(folder / "coverage.json"), cutoff)
            if publication is None:
                if gap_mode:
                    raise ValueError("Publish the original IEX coverage before rechecking gaps")
                print(json.dumps({"status": "not_observed"}))
                return
            source_cutoff = publication[1]
        else:
            source_cutoff = cutoff
        binding = plan(context.verify(calendar, release, source_cutoff), feed=feed)
        if uses_retained_coverage:
            report = verify(folder, publication, binding)
            if args.mode == "collect-gaps":
                report = gap_receipts.collect(checked(gap_root / "preflight"), report)
            elif args.mode == "verify-gaps":
                report = gap_receipts.verify(gap_folder, report, gap_publication)
        elif args.mode == "collect":
            if folder is None:
                preflight = checked(parent / "preflight")
                preflight.mkdir(mode=0o700, parents=True, exist_ok=True)
                folder = Path(mkdtemp(dir=preflight))
            elif not folder.is_dir():
                raise ValueError("The named historical archive does not exist")
            report = collect(folder, binding)
        else:
            report = binding
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
