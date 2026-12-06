"""Measure separately archived IEX and SIP coverage around C28 release clocks."""

import argparse
import json
from pathlib import Path
from tempfile import mkdtemp

import audit_bfs_vintages as bfs
import audit_c26_iex_gap_receipts as gap_receipts
import audit_c27_historical_window as market
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check

ARCHIVES = {
    "iex": Path("data/quarantine/c28-iex-release-window-v1"),
    "sip": Path("data/quarantine/c28-sip-release-window-v1"),
}
SYMBOLS = ("IWM", "SPY")


def plan(source, *, feed):
    if (
        source.get("status") != "verified"
        or source.get("scope") != "c28_bfs_release_source_feasibility"
    ):
        raise ValueError("A verified Census business-formation source archive is required")
    editions = source["editions"]
    if set(editions) != {f"{month:%Y-%m}" for month in bfs.MONTHS}:
        raise ValueError("Historical coverage requires all ten verified Census editions")
    releases = [
        (row["release_date_et"], stamp(row["scheduled_at_utc"])) for row in editions.values()
    ]
    return {
        **market.window_plan(
            releases,
            source,
            feed=feed,
            symbols=SYMBOLS,
            scope=f"c28_historical_{feed}_release_window_coverage",
        ),
        "reference_month_by_release_date": {
            row["release_date_et"]: month for month, row in editions.items()
        },
        "annual_update_months": sorted(
            month for month, row in editions.items() if row["annual_update_printed"]
        ),
    }


def retained_report(folder, cutoff):
    return read_timed_report(checked(folder / "coverage.json"), cutoff)


def compare(root, source, names, cutoff):
    inputs = []
    for feed, name in names.items():
        folder = bfs.attempt(checked(root / ARCHIVES[feed]), name)
        publication = retained_report(folder, cutoff)
        if publication is None:
            return {"status": "not_observed"}
        inputs.append((feed, folder, publication))
    edition_source = bfs.verify(source, min(publication[1] for _, _, publication in inputs))
    reports = [
        market.verify(folder, publication, plan(edition_source, feed=feed))
        for feed, folder, publication in inputs
    ]
    return market.compare_coverage(*reports, scope="c28_separate_historical_release_window_feeds")


def audit_gaps(folder, source, gap_name, cutoff):
    parent = checked(folder / "gap-checks")
    if gap_name is not None:
        gap_folder = bfs.attempt(parent, gap_name)
        gap_publication = read_timed_report(checked(gap_folder / "gap-coverage.json"), cutoff)
        if gap_publication is None:
            return {"status": "not_observed"}
    publication = retained_report(folder, cutoff)
    if publication is None:
        raise ValueError("Publish the original IEX coverage before rechecking its gaps")
    binding = plan(bfs.verify(source, publication[1]), feed="iex")
    coverage = market.verify(folder, publication, binding)
    if gap_name is None:
        return gap_receipts.collect(checked(parent / "preflight"), coverage)
    return gap_receipts.verify(gap_folder, coverage, gap_publication)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("plan", "collect", "verify", "compare", "collect-gaps", "verify-gaps")
    )
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--source-archive", required=True)
    parser.add_argument("--feed", choices=ARCHIVES)
    parser.add_argument("--archive")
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
    if (args.gap_archive is not None) != (args.mode == "verify-gaps"):
        parser.error("--gap-archive is required for verify-gaps only")
    gap_mode = args.mode in {"collect-gaps", "verify-gaps"}
    if gap_mode and args.feed != "iex":
        parser.error("Exact-minute gap checks require the IEX archive")
    if args.mode == "compare":
        if args.feed or args.archive or not (args.iex_archive and args.sip_archive):
            parser.error("Compare requires the two feed-specific archive flags")
    elif not args.feed or args.iex_archive or args.sip_archive:
        parser.error("Select one explicit feed with --feed")
    cutoff = args.as_of or clock
    try:
        root = _check(args.root, collection=True)
        source = bfs.attempt(checked(root / bfs.ARCHIVE), args.source_archive)
        if args.mode == "compare":
            names = {"iex": args.iex_archive, "sip": args.sip_archive}
            report = compare(root, source, names, cutoff)
        elif gap_mode:
            folder = bfs.attempt(checked(root / ARCHIVES[args.feed]), args.archive)
            report = audit_gaps(folder, source, args.gap_archive, cutoff)
        elif args.mode == "verify":
            folder = bfs.attempt(checked(root / ARCHIVES[args.feed]), args.archive)
            publication = retained_report(folder, cutoff)
            report = {"status": "not_observed"}
            if publication is not None:
                binding = plan(bfs.verify(source, publication[1]), feed=args.feed)
                report = market.verify(folder, publication, binding)
        else:
            binding = plan(bfs.verify(source, cutoff), feed=args.feed)
            report = binding
            if args.mode == "collect":
                parent = checked(root / ARCHIVES[args.feed])
                if args.archive is None:
                    preflight = checked(parent / "preflight")
                    preflight.mkdir(mode=0o700, parents=True, exist_ok=True)
                    folder = Path(mkdtemp(dir=preflight))
                else:
                    folder = bfs.attempt(parent, args.archive)
                    if not folder.is_dir():
                        raise ValueError("The named historical archive does not exist")
                report = market.collect(folder, binding)
    except (*bfs.UNREADABLE, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
