"""Measure historical quote coverage and spreads around C27 release clocks."""

import argparse
import json
from datetime import timedelta
from hashlib import sha256
from importlib.metadata import version
from pathlib import Path
from statistics import median
from tempfile import mkdtemp

import audit_nyfed_household_debt_context as context
import pandas as pd
from audit_c27_historical_window import plan as bar_plan
from audit_fomc_historical_quotes import WINDOW, window_metrics
from compare_iex_opening_quotes import history_rows
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.alpaca_receipts import HistoricalReceiptClient
from tradingbuddy.research.registration import publish

ARCHIVES = {
    "iex": Path("data/quarantine/c27-iex-release-quotes-v1"),
    "sip": Path("data/quarantine/c27-sip-release-quotes-v1"),
}
HISTORICAL_DELAY = {"iex": timedelta(0), "sip": timedelta(minutes=15)}


def plan(source, feed):
    return quote_plan(bar_plan(source, feed=feed), scope="c27_historical_release_quote_coverage_v1")


def quote_plan(cohort, *, scope):
    dates = {}
    for day, row in cohort["dates"].items():
        if row["request"] is not None:
            mark = stamp(row["scheduled_release_at_utc"])
            dates[day] = {
                "scheduled_release_at_utc": mark.isoformat(),
                "start_utc_inclusive": (mark - WINDOW).isoformat(),
                "end_utc_exclusive": (mark + WINDOW).isoformat(),
            }
    return {
        "scope": scope,
        "context_report_sha256": cohort["context_report_sha256"],
        "context_available_at_utc": cohort["context_available_at_utc"],
        "feed": cohort["feed"],
        "symbols": list(cohort["symbols"]),
        "dates": dates,
    }


def summarize(windows, requested_symbols):
    summary = {}
    for side in ("before", "after"):
        symbols = {}
        for symbol in requested_symbols:
            samples = [row["symbols"][symbol][side]["spread_sampling"] for row in windows.values()]
            counts = [row["sampled_seconds"] for row in samples]
            spreads = [row["median_by_second_bps"] for row in samples if row["sampled_seconds"]]
            symbols[symbol] = {
                "windows_with_spread_samples": len(spreads),
                "minimum_sampled_seconds": min(counts, default=None),
                "maximum_sampled_seconds": max(counts, default=None),
                "median_of_window_spread_medians_bps": round(median(spreads), 6)
                if spreads
                else None,
            }
        summary[side] = {
            "sessions_with_both_latest_books_two_sided": sum(
                all(
                    row["symbols"][symbol][side]["latest_event"]["status"] == "two_sided_quote"
                    for symbol in requested_symbols
                )
                for row in windows.values()
            ),
            "symbols": symbols,
        }
    return summary


def audit(folder, binding, started, client=None):
    if stamp(binding["context_available_at_utc"]) > started:
        raise ValueError("Quote collection precedes its verified release context")
    feed = binding["feed"]
    requested_symbols = binding["symbols"]
    windows, last = {}, pd.Timestamp(started)
    for day, row in binding["dates"].items():
        start, mark, end = (
            pd.Timestamp(row[key])
            for key in ("start_utc_inclusive", "scheduled_release_at_utc", "end_utc_exclusive")
        )
        ready = end + HISTORICAL_DELAY[feed]
        if ready >= started:
            raise ValueError("Quote collection requires a completed historical window")
        symbols = {}
        for symbol in requested_symbols:
            path = checked(folder / day / f"{symbol}.json")
            rows, evidence = history_rows(path, symbol, start, end, last, client, feed=feed)
            if "http_body_receipts_utc" not in evidence:
                raise ValueError("Historical quote body receipt clocks are missing")
            last = pd.Timestamp(evidence["page_receipts_utc"][-1])
            symbols[symbol] = {**window_metrics(rows, mark, feed=feed), "archive": evidence}
        windows[day] = {**row, "symbols": symbols}
    return {
        **binding,
        "clock": "market_event_time_only",
        "original_quote_receipt_times": "unobserved",
        "last_page_handoff_at_utc": last.isoformat(),
        "windows": windows,
        "summary": summarize(windows, requested_symbols),
    }


def verify(folder, publication, binding):
    raw, available = publication
    metadata = json.loads(checked(folder / "plan.json").read_bytes())
    report = json.loads(raw)
    if (
        metadata["plan"] != binding
        or not metadata["requests_version"]
        or report != audit(folder, binding, stamp(metadata["started_at_utc"]))
        or stamp(report["last_page_handoff_at_utc"]) > available
    ):
        raise ValueError("Quote coverage disagrees with its plan, receipts, or publication clock")
    return {
        **report,
        "status": "verified_archive",
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
        "requests_version": metadata["requests_version"],
    }


def collect(folder, binding, path):
    metadata_path = checked(folder / "plan.json")
    transport = version("requests")
    if not metadata_path.exists():
        publish(
            metadata_path,
            {
                "plan": binding,
                "started_at_utc": now_utc().isoformat(),
                "requests_version": transport,
            },
        )
    metadata = json.loads(metadata_path.read_bytes())
    if metadata["plan"] != binding:
        raise ValueError("The retained quote archive has a different collection plan")
    if (publication := read_timed_report(path, now_utc())) is None:
        if metadata["requests_version"] != transport:
            raise ValueError("Resume requires the recorded historical transport version")
        client = HistoricalReceiptClient(Credentials.from_environment())
        report = audit(folder, binding, stamp(metadata["started_at_utc"]), client)
        publish_timed_report(path, report)
        publication = read_timed_report(path, now_utc())
        if publication is None:
            raise ValueError("The retained quote report did not become available")
    return verify(folder, publication, binding)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "collect", "verify"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--household-archive", required=True)
    parser.add_argument("--context-archive", required=True)
    parser.add_argument("--feed", choices=ARCHIVES, required=True)
    parser.add_argument("--archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode != "verify" or clock < args.as_of):
        parser.error("Only verify accepts a past cutoff")
    try:
        root = _check(args.root, collection=True)
        parent = checked(root / ARCHIVES[args.feed])
        folder = (
            context.attempt(parent, args.archive) if args.archive or args.mode == "verify" else None
        )
        available = clock
        if args.mode == "verify":
            publication = read_timed_report(checked(folder / "coverage.json"), args.as_of or clock)
            if publication is None:
                print(json.dumps({"status": "not_observed"}))
                return
            available = publication[1]
        release = context.attempt(checked(root / context.household.ARCHIVE), args.household_archive)
        calendar = context.attempt(checked(root / context.ARCHIVE), args.context_archive)
        binding = plan(context.verify(calendar, release, available), args.feed)
        if args.mode == "verify":
            report = verify(folder, publication, binding)
        elif args.mode == "collect":
            if folder is None:
                preflight = checked(parent / "preflight")
                preflight.mkdir(mode=0o700, parents=True, exist_ok=True)
                folder = Path(mkdtemp(dir=preflight))
            elif not folder.is_dir():
                raise ValueError("The named historical archive does not exist")
            report = collect(folder, binding, checked(folder / "coverage.json"))
        else:
            report = binding
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
