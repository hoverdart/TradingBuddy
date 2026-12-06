"""Retain prospective IEX market receipts around the verified C27 release."""

import argparse
import asyncio
import json
from datetime import date
from pathlib import Path

import observe_c27_release as publisher
import observe_eia_release_quotes as release_market
import observe_employment_iex_quotes as stream
import pandas as pd
from audit_c27_historical_window import HORIZONS, MINUTE, SYMBOLS
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/c27-release-iex-observer-v1")
CHECKPOINTS = (0, 1, *HORIZONS)


def plan(advisory):
    if advisory.get("status") != "verified" or advisory.get("announcement_status") != "announced":
        return None
    mark = stamp(advisory["scheduled_at_utc"])
    first, end = mark - MINUTE, mark + HORIZONS[-1] * MINUTE
    if stamp(advisory["available_at_utc"]) >= first:
        return None
    day = advisory["release_date_et"]
    session = schedule(day, day)
    if not any(row.open <= first and end <= row.close for row in session.itertuples()):
        raise ValueError("The C27 market window must fit in the regular equity session")
    return {
        "session_date_et": day,
        "mark_utc": mark.isoformat(),
        "launch_utc": (first - stream.START_LEAD).isoformat(),
        "start_utc": first.isoformat(),
        "end_utc": end.isoformat(),
    }


def publisher_alignment(archive, advisory, slot, evidence):
    start, end = (pd.Timestamp(slot[key]) for key in ("start_utc", "end_utc"))
    result = publisher.observe(archive, advisory, end.to_pydatetime())
    verified = [row for row in result["attempts"].values() if row["status"] == "verified"]
    if not verified:
        return {"status": "publisher_unobserved_in_window"}
    first = min(verified, key=lambda row: stamp(row["available_at_utc"]))
    cutoff = pd.Timestamp(first["available_at_utc"])
    return {
        "status": "publisher_observed_in_window",
        "publisher_receipt_sha256": first["receipt_sha256"],
        **release_market.market_checkpoint(evidence, start, end, cutoff, symbols=SYMBOLS),
    }


def reconstruct(publisher_archive, attempt, slot):
    binding = json.loads(checked(attempt / "advisory-binding.json").read_bytes())
    bound_at = stamp(binding["bound_at_utc"])
    advisory = publisher.read_advisory(
        publisher.attempt(publisher_archive, binding["advisory_archive"]), bound_at
    )
    if (
        not stamp(slot["launch_utc"]) <= bound_at < stamp(slot["start_utc"])
        or binding["slot"] != slot
        or plan(advisory) != slot
        or advisory["report_sha256"] != binding["advisory_report_sha256"]
    ):
        raise ValueError("Market capture does not bind to a timely, verified C27 schedule")
    raw = checked(attempt / "stream")
    manifest = json.loads(checked(raw / "manifest.json").read_bytes())
    if stamp(manifest["started_at"]) < bound_at or (
        manifest.get("requested_bars") != list(SYMBOLS)
        or manifest.get("requested_updated_bars") != list(SYMBOLS)
    ):
        raise ValueError("C27 market capture started before binding or omitted a bar channel")
    report, evidence = release_market.verify(
        raw,
        slot,
        symbols=SYMBOLS,
        checkpoint_minutes=CHECKPOINTS,
        allow_supplemental=False,
    )
    return {
        "scope": "c27_prospective_market_receipts_v1",
        **report,
        "advisory_binding": binding,
        "capture_finished_at_utc": manifest["finished_at"],
        "publisher_alignment": (
            {"status": "market_window_unverified"}
            if evidence is None
            else publisher_alignment(publisher_archive, advisory, slot, evidence)
        ),
    }


def read_report(archive, attempt, slot, cutoff):
    publication = read_timed_report(checked(attempt / "observation.json"), cutoff)
    if publication is None:
        return {"status": "not_observed", "slot": slot}
    raw, available = publication
    result = json.loads(raw)
    if (
        result != reconstruct(archive, attempt, slot)
        or stamp(result["capture_finished_at_utc"]) > available
    ):
        raise ValueError("C27 market report disagrees with its receipts or publication clock")
    return {**result, "available_at_utc": available.isoformat()}


def publish_report(archive, attempt, slot):
    result = reconstruct(archive, attempt, slot)
    if stamp(result["capture_finished_at_utc"]) > now_utc():
        raise ValueError("The C27 market capture is dated after the reporting clock")
    path = checked(attempt / "observation.json")
    publish_timed_report(path, result)
    publication = read_timed_report(path, now_utc())
    if publication is None:
        raise ValueError("The C27 market receipt report did not become available")
    return {**result, "available_at_utc": publication[1].isoformat()}


def run_due(archive, attempt, slot, clock):
    if attempt.exists():
        report = read_report(archive, attempt, slot, clock)
        if (
            report["status"] == "not_observed"
            and checked(attempt / "stream/manifest.json").is_file()
        ):
            return publish_report(archive, attempt, slot)
        return report
    first, end = (stamp(slot[key]) for key in ("start_utc", "end_utc"))
    if not stamp(slot["launch_utc"]) <= clock < first:
        return {"status": "outside_capture_window", "slot": slot}
    advisory = publisher.discover(archive, clock)
    bound_at = now_utc()
    if plan(advisory) != slot or bound_at >= first:
        return {
            "status": "schedule_unconfirmed_at_launch",
            "slot": slot,
            "refreshed_advisory": advisory,
        }
    credentials = Credentials.from_environment()
    try:
        attempt.mkdir(mode=0o700, parents=True)
    except FileExistsError:
        return read_report(archive, attempt, slot, now_utc())
    publish(
        checked(attempt / "advisory-binding.json"),
        {
            "slot": slot,
            "advisory_archive": advisory["archive"],
            "advisory_report_sha256": advisory["report_sha256"],
            "bound_at_utc": bound_at.isoformat(),
        },
    )
    asyncio.run(
        stream.capture_quote_window(
            checked(attempt / "stream"),
            credentials,
            date.fromisoformat(slot["session_date_et"]),
            first,
            end,
            symbols=SYMBOLS,
            include_bars=True,
            grace=release_market.BAR_GRACE,
        )
    )
    return publish_report(archive, attempt, slot)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--advisory-archive", required=True)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (args.mode == "run-due" or args.as_of > clock):
        parser.error("Only read-only modes accept a past cutoff")
    cutoff = args.as_of or clock
    try:
        root = _check(args.root, collection=True)
        archives = checked(root / publisher.ARCHIVE)
        advisory = publisher.read_advisory(
            publisher.attempt(archives, args.advisory_archive), cutoff
        )
        slot = plan(advisory)
        if slot is None:
            report = {"status": "awaiting_verified_schedule", "advisory": advisory}
        elif args.mode == "plan":
            report = {"status": "scheduled", "slot": slot, "advisory": advisory}
        else:
            mark = stamp(slot["mark_utc"])
            attempt = checked(root / ARCHIVE / slot["session_date_et"] / f"{mark:%H%M}Z")
            if args.mode == "run-due":
                report = run_due(archives, attempt, slot, now_utc())
            else:
                report = read_report(archives, attempt, slot, cutoff)
    except (OSError, ValueError, RuntimeError, TypeError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))


if __name__ == "__main__":
    main()
