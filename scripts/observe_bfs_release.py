"""Capture the November C28 Census release and verify the HTML and PDF together."""

import argparse
import json
import re
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import audit_bfs_vintages as bfs
import scheduled_publisher_receipts as receipts
from bs4 import BeautifulSoup
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/c28-census-business-formation-observer-v1")
SOURCES = {"release-page": bfs.CURRENT, "release-pdf": bfs.CURRENT_PDF}


def plan(source):
    if (
        source.get("status") != "verified"
        or source.get("scope") != "c28_bfs_release_source_feasibility"
    ):
        raise ValueError("The verified Census business-formation source archive is required")
    upcoming = source["next_scheduled"]
    release = stamp(upcoming["scheduled_at_utc"])
    if (
        upcoming["reference_month"] != f"{bfs.UPCOMING:%Y-%m}"
        or release.astimezone(bfs.EASTERN).date().isoformat() != upcoming["release_date_et"]
        or stamp(source["available_at_utc"]) >= release
    ):
        raise ValueError("The November release requires a verified pre-release schedule")
    slots = {"scheduled-release": release, **receipts.release_slots(release)}
    return {
        **upcoming,
        "schedule_archive": source["archive"],
        "schedule_report_sha256": source["report_sha256"],
        "schedule_available_at_utc": source["available_at_utc"],
        "sources": SOURCES,
        "slots": receipts.slot_plan(slots),
    }, slots


def corroborate(page, pdf, month, release):
    clock = release.astimezone(bfs.EASTERN)
    bfs.validate_current(page, clock)
    values = bfs.parse_pdf(pdf, month, clock)
    soup = BeautifulSoup(page, "html.parser")
    labels = [" ".join(item.stripped_strings) for item in soup.select(".documentnumber")]
    prior = (month - timedelta(days=1)).replace(day=1)
    headline = re.compile(
        rf"Business Applications for {month:%B %Y}, adjusted for seasonal variation, were "
        rf"({bfs.COUNT}), (?:an? (increase|decrease) of (\d+\.\d) percent|virtually unchanged) "
        rf"(?:compared to|from) {prior:%B %Y}\."
    )
    records = headline.findall(" ".join(" ".join(soup.stripped_strings).split()))
    if labels != [values["release_number"]] or len(records) != 1:
        raise ValueError(
            "Census HTML release number or national headline does not identify the PDF edition"
        )
    ((count, direction, rate),) = records
    total = values["seasonally_adjusted_us"]["total"]
    if int(count.replace(",", "")) != total["current_count"]:
        raise ValueError("Census HTML application count disagrees with the PDF")
    change = total["published_monthly_change_percent"]
    if direction:
        signed = Decimal(rate) * (-1 if direction == "decrease" else 1)
        if change is None or signed != Decimal(change):
            raise ValueError("Census HTML application change disagrees with the PDF")
    elif change is not None and Decimal(change) != 0:
        raise ValueError("Census HTML says virtually unchanged but the PDF reports a change")
    return {"reference_month": f"{month:%Y-%m}", **values}


def capture(folder, started, binding):
    publish(checked(folder / "plan.json"), binding)
    receipts.capture(folder, SOURCES, started, request)


def reconstruct(folder, binding, start=None, *, month=bfs.UPCOMING, release=None):
    if json.loads(checked(folder / "plan.json").read_bytes()) != binding:
        raise ValueError("Capture was made under a different verified Census schedule")
    if release is None:
        release = stamp(binding["scheduled_at_utc"])
    return receipts.reconstruct(
        folder,
        SOURCES,
        lambda page, pdf: corroborate(page, pdf, month, release),
        bfs.UNREADABLE,
        start,
    )


def run_due(folder, binding, slots, clock):
    captured = []
    for name, start in slots.items():
        if start > clock:
            break
        slot = checked(folder / name)
        if start <= now_utc() < start + receipts.MINUTE:
            try:
                slot.mkdir(mode=0o700, parents=True)
            except FileExistsError:
                pass
            else:
                started = now_utc()
                if start <= started < start + receipts.MINUTE:
                    capture(slot, started, binding)
                    captured.append(name)
        report_path = checked(slot / "observation.json")
        if read_timed_report(report_path, now_utc()) is not None:
            continue
        if not all(receipts.receipt_path(slot, name).is_file() for name in SOURCES):
            continue
        report = reconstruct(slot, binding, start)
        if stamp(report["last_source_received_at_utc"]) > now_utc():
            raise ValueError("Census capture cannot be published before its original receipts")
        publish_timed_report(report_path, report)
    return captured


def readout(folder, binding, slots, cutoff):
    attempts = receipts.replay(
        folder, cutoff, slots, lambda slot, start: reconstruct(slot, binding, start)
    )
    verified = [row for row in attempts.values() if row["status"] == "verified"]
    first = min(verified, key=lambda row: stamp(row["available_at_utc"]), default=None)
    return {
        **binding,
        "as_of_utc": cutoff.isoformat(),
        "attempts": attempts,
        "first_verified": first,
    }


def control_parameters(source):
    label = f"{bfs.MONTHS[-1]:%Y-%m}"
    control = source["editions"][label]
    return control, stamp(control["scheduled_at_utc"])


def verify_preflight(folder, source, binding, cutoff):
    publication = read_timed_report(checked(folder / "observation.json"), cutoff)
    if publication is None:
        return {"status": "not_observed"}
    raw, available = publication
    report = json.loads(raw)
    control, release = control_parameters(source)
    if (
        report != reconstruct(folder, binding, month=bfs.MONTHS[-1], release=release)
        or stamp(report["last_source_received_at_utc"]) > available
    ):
        raise ValueError("Census preflight disagrees with its receipts or publication clock")
    if report["status"] == "verified" and any(
        report[key] != control[key] for key in ("release_number", "seasonally_adjusted_us")
    ):
        raise ValueError("October preflight disagrees with the verified source archive")
    return {
        **report,
        "archive": folder.name,
        "available_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
        "schedule_report_sha256": binding["schedule_report_sha256"],
    }


def preflight(archive, source, binding, clock):
    _, release = control_parameters(source)
    report = receipts.preflight(
        archive,
        clock,
        lambda folder, started: capture(folder, started, binding),
        lambda folder: reconstruct(folder, binding, month=bfs.MONTHS[-1], release=release),
    )
    return verify_preflight(bfs.attempt(archive, report["archive"]), source, binding, now_utc())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "mode", choices=("plan", "preflight", "verify-preflight", "run-due", "status")
    )
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--source-archive", required=True)
    parser.add_argument("--control-archive")
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    clock = now_utc()
    if args.as_of is not None and (
        args.mode not in {"plan", "status", "verify-preflight"} or args.as_of > clock
    ):
        parser.error("Only read-only modes accept a past cutoff")
    if (args.control_archive is not None) != (args.mode == "verify-preflight"):
        parser.error("--control-archive is required for verify-preflight only")
    cutoff = args.as_of or clock
    try:
        root = _check(args.root, collection=True)
        source = bfs.verify(bfs.attempt(checked(root / bfs.ARCHIVE), args.source_archive), cutoff)
        binding, slots = plan(source)
        archive = checked(root / ARCHIVE)
        folder = checked(archive / "scheduled" / binding["release_date_et"])
        if args.mode == "plan":
            report = binding
        elif args.mode == "preflight":
            report = preflight(archive, source, binding, now_utc())
        elif args.mode == "verify-preflight":
            report = verify_preflight(
                bfs.attempt(archive, args.control_archive), source, binding, cutoff
            )
        elif args.mode == "run-due":
            captures = run_due(folder, binding, slots, now_utc())
            report = {**readout(folder, binding, slots, now_utc()), "started_slots": captures}
        else:
            report = readout(folder, binding, slots, cutoff)
    except bfs.UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return int(args.mode in {"preflight", "verify-preflight"} and report["status"] != "verified")


if __name__ == "__main__":
    raise SystemExit(main())
