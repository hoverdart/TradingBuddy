"""Measure separate historical IEX and SIP quote coverage at the C28 releases."""

import argparse
import json
from pathlib import Path
from tempfile import mkdtemp

import audit_bfs_vintages as bfs
import audit_c27_release_quotes as quotes
import audit_c28_historical_window as bars
from opening_receipt_publication import checked, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check

ARCHIVES = {
    "iex": Path("data/quarantine/c28-iex-release-quotes-v1"),
    "sip": Path("data/quarantine/c28-sip-release-quotes-v1"),
}


def plan(source, feed):
    cohort = bars.plan(source, feed=feed)
    return {
        **quotes.quote_plan(cohort, scope="c28_historical_release_quote_coverage_v1"),
        "reference_month_by_release_date": cohort["reference_month_by_release_date"],
        "annual_update_months": cohort["annual_update_months"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "collect", "verify"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--source-archive", required=True)
    parser.add_argument("--feed", choices=ARCHIVES, required=True)
    parser.add_argument("--archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "verify" or clock < args.as_of):
        parser.error("Only verify accepts a past cutoff")
    if args.mode == "plan" and args.archive is not None:
        parser.error("Plan requires only the source archive")
    try:
        root = _check(args.root, collection=True)
        parent = checked(root / ARCHIVES[args.feed])
        folder = (
            bfs.attempt(parent, args.archive) if args.archive or args.mode == "verify" else None
        )
        source_clock = clock
        if args.mode == "verify":
            publication = read_timed_report(checked(folder / "coverage.json"), args.as_of or clock)
            if publication is None:
                print(json.dumps({"status": "not_observed"}))
                return
            source_clock = publication[1]
        source = bfs.attempt(checked(root / bfs.ARCHIVE), args.source_archive)
        binding = plan(bfs.verify(source, source_clock), args.feed)
        if args.mode == "verify":
            report = quotes.verify(folder, publication, binding)
        elif args.mode == "collect":
            if folder is None:
                preflight = checked(parent / "preflight")
                preflight.mkdir(mode=0o700, parents=True, exist_ok=True)
                folder = Path(mkdtemp(dir=preflight))
            elif not folder.is_dir():
                raise ValueError("The named historical archive does not exist")
            report = quotes.collect(folder, binding, checked(folder / "coverage.json"))
        else:
            report = binding
    except (*bfs.UNREADABLE, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
