"""Verify and summarize the prospective release-research receipts."""

import argparse
import json
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from hashlib import sha256
from pathlib import Path

import audit_bfs_vintages as bfs
import audit_eia_matched_receipts as oil_pair
import audit_productivity_opening_history as productivity_history
import audit_ui_claims_vintages as claims
import observe_bfs_release as bfs_publisher
import observe_c28_quote_snapshots as bfs_market
import observe_c29_cpi_release as cpi
import observe_eia_crude_inventory as crude
import observe_eia_gas_seasonal_context as gas_context
import observe_eia_natural_gas_quotes as gas_quotes
import observe_eia_natural_gas_storage as gas
import observe_eia_release_quotes as eia_quotes
import observe_g19_market as g19
import observe_iex_market_window as windows
import observe_marts_opening as marts_market
import observe_marts_release as marts
import observe_nfib_context as nfib
import observe_productivity_market as productivity_market
import observe_productivity_release as productivity
import observe_ui_claims_market as claims_market
import observe_wholesale_market as wholesale_market
import observe_wholesale_quote_snapshots as wholesale_rest
import observe_wholesale_release as wholesale
import scheduled_publisher_receipts as publisher_receipts
from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, stamp
from pypdf.errors import PyPdfError

from tradingbuddy.data.access import _check

ARCHIVE = Path("data/quarantine/release-research-coverage-v1")
COVERAGE_SCOPE = "prospective_release_research_coverage_v1"
AUDIT_START = time(16, 15)
AUDIT_END = time(16, 25)
REPORT_STAMP = "%Y%m%dT%H%M%S%fZ"
C28_DAY = date(2026, 12, 11)
C28_RELEASE = datetime.combine(C28_DAY, time(10), crude.EASTERN).astimezone(UTC)
C28_CENSUS_ARCHIVE = "tmpgfty0v47"
C28_CENSUS_SHA256 = "cd00ba9dda5dc2d813d3d195f61e82fee87715a9b4e10bc8542fdbe84153b245"
C28_PUBLISHER_DEADLINE = max(publisher_receipts.release_slots(C28_RELEASE).values()) + timedelta(
    minutes=2
)
C28_MARKET_DEADLINE = C28_PUBLISHER_DEADLINE + 2 * bfs_market.WINDOW
C29_PUBLISHER_DEADLINE = max(cpi.SLOTS.values()) + 2 * publisher_receipts.MINUTE
UNREADABLE = (
    ArithmeticError,
    IndexError,
    KeyError,
    OSError,
    PyPdfError,
    RuntimeError,
    TypeError,
    ValueError,
)


@dataclass(frozen=True)
class Check:
    case: str
    day: date
    name: str
    deadline: datetime
    read: Callable[[Path, datetime], dict]


def published_attempts(report, cutoff, deadline, *, match=None):
    attempts = report["attempts"]
    if isinstance(attempts, list):
        attempts = {row["archive"]: row for row in attempts}
    verified = [row for row in attempts.values() if row["status"] == "verified"]
    eligible = [row for row in verified if match is None or match in row]
    if eligible:
        status = "pair_verified" if match else "edition_verified"
    elif cutoff < deadline:
        status = "pending"
    else:
        status = "pair_unverified" if verified and match else "edition_unverified"
    keys = (
        "status",
        "available_at_utc",
        "last_source_received_at_utc",
        "published_by_deadline",
        "published_by_receipt_deadline",
        "receipt_sha256",
        "archive_sha256",
        "observation_sha256",
        "reason",
        "failures",
        "comparison_error",
    )
    summary = {
        "status": status,
        "verified_editions": len(verified),
        "first_verified_at_utc": min((row["available_at_utc"] for row in eligible), default=None),
        "attempts": {
            name: {key: row[key] for key in keys if key in row} for name, row in attempts.items()
        },
    }
    if match:
        summary["verified_pairs"] = len(eligible)
    return summary


def publisher_check(root, cutoff, *, relative, reader, deadline, match=None):
    return published_attempts(
        reader(checked(root / relative), cutoff), cutoff, deadline, match=match
    )


def bar_grid_summary(grids):
    return {
        symbol: {
            "available_minutes": row["available_minutes"],
            "expected_minutes": row["expected_minutes"],
            "statuses": dict(Counter(item["status"] for item in row["minutes"])),
        }
        for symbol, row in grids.items()
    }


def market_summary(report, basis):
    keys = (
        "status",
        "feed",
        "available_at_utc",
        "subscribed_at_utc",
        "quote_updates",
        "bar_coverage",
        "capture_channels",
        "raw_frames_sha256",
        "manifest_sha256",
        "interruption",
        "reason",
    )
    result = {"timing_basis": basis, **{key: report[key] for key in keys if key in report}}
    for key in ("completed_bars_after_capture", "supplemental_completed_bars_after_capture"):
        if key in report:
            result[key] = bar_grid_summary(report[key])
    return result


def stream_check(root, cutoff, *, relative, slot, deadline=None, quote_only=False, symbols=None):
    attempt = checked(root / relative)
    if deadline is None:
        report, _ = windows.read_observation(attempt, slot, cutoff)
        return market_summary(report, "local_report_publication")
    if cutoff < deadline:
        return {"status": "pending", "timing_basis": "recorded_frame_receipts"}
    extra = {"symbols": symbols} if symbols else {}
    report, _ = eia_quotes.verify(
        attempt, slot, captured_by=cutoff, quote_only=quote_only, checkpoint_minutes=(), **extra
    )
    return market_summary(report, "recorded_frame_receipts")


def snapshots_summary(rows, symbols, *, quote_for):
    observed = [row for row in rows.values() if row["status"] == "observed"]
    statuses = dict(Counter(row["status"] for row in rows.values()))
    if rows and len(observed) == len(rows):
        status = "observed"
    elif observed:
        status = "partial"
    elif statuses.get("pending"):
        status = "pending"
    else:
        status = "unverified"
    return {
        "status": status,
        "planned_samples": len(rows),
        "sample_statuses": statuses,
        "quote_statuses": {
            symbol: dict(Counter(quote_for(row, symbol)["status"] for row in observed))
            for symbol in symbols
        },
        "latest_observed_at_utc": max((row["available_at_utc"] for row in observed), default=None),
        "samples": {
            name: {
                key: row[key]
                for key in (
                    "status",
                    "started_at_utc",
                    "available_at_utc",
                    "received_at_utc",
                    "body_sha256",
                    "response_sha256",
                    "published_by_deadline",
                    "reason",
                )
                if key in row
            }
            for name, row in rows.items()
        },
    }


def wholesale_snapshots(root, cutoff):
    folder = checked(
        root
        / wholesale.ARCHIVE
        / "release-mark-iex-snapshots"
        / "scheduled"
        / str(wholesale_market.SESSION)
    )
    market_open = wholesale_rest.opening()
    rows = {
        name: wholesale_rest.read_slot(checked(folder / name), start, market_open, cutoff)
        for name, start in wholesale_rest.SLOTS.items()
    }
    return snapshots_summary(
        rows,
        wholesale_rest.SYMBOLS,
        quote_for=lambda row, symbol: row["batch"]["symbols"][symbol],
    )


def c28_schedule(root, cutoff):
    folder = bfs.attempt(checked(root / bfs.ARCHIVE), C28_CENSUS_ARCHIVE)
    source = bfs.verify(folder, cutoff)
    if source["status"] == "not_observed":
        return None
    if source["report_sha256"] != C28_CENSUS_SHA256:
        raise ValueError("C28 schedule digest differs from the registered Census source")
    binding, slots = bfs_publisher.plan(source)
    if (
        stamp(binding["scheduled_at_utc"]) != C28_RELEASE
        or max(stamp(slot["receipt_deadline_utc"]) for slot in binding["slots"].values())
        != C28_PUBLISHER_DEADLINE
    ):
        raise ValueError("C28 Census publication clocks differ from the coverage registry")
    return binding, slots


def c28_publisher_status(root, cutoff):
    schedule = c28_schedule(root, cutoff)
    if schedule is None:
        return {"status": "pending" if cutoff < C28_RELEASE else "schedule_unverified"}
    binding, slots = schedule
    folder = checked(root / bfs_publisher.ARCHIVE / "scheduled" / str(C28_DAY))
    report = bfs_publisher.readout(folder, binding, slots, cutoff)
    return {
        **published_attempts(report, cutoff, C28_PUBLISHER_DEADLINE),
        "schedule_report_sha256": binding["schedule_report_sha256"],
    }


def c28_market_status(root, cutoff):
    schedule = c28_schedule(root, cutoff)
    if schedule is None:
        return {"status": "pending" if cutoff < C28_RELEASE else "schedule_unverified"}
    binding = bfs_market.plan(schedule[0])
    if (
        max(stamp(slot["receipt_deadline_utc"]) for slot in binding["slots"].values())
        != C28_MARKET_DEADLINE
    ):
        raise ValueError("C28 quote receipt clock differs from the coverage registry")
    folder = checked(root / bfs_market.ARCHIVE / "scheduled" / str(C28_DAY))
    rows = bfs_market.replay_snapshots(folder, binding, cutoff)
    summary = snapshots_summary(
        rows, bfs_market.SYMBOLS, quote_for=lambda row, symbol: row["symbols"][symbol]
    )
    receipt_fields = ("requested_at_utc", "http_status", "receipt_sha256")
    for name, row in rows.items():
        summary["samples"][name].update({key: row[key] for key in receipt_fields if key in row})
    return {
        **summary,
        "feed": binding["request"]["feed"],
        "schedule_report_sha256": binding["schedule_report_sha256"],
    }


def c29_publisher_status(root, cutoff):
    baseline = cpi.load_baseline(root, cutoff)
    if baseline is None:
        return {"status": "pending" if cutoff < cpi.RELEASE else "baseline_unverified"}

    folder = checked(root / cpi.ARCHIVE / "scheduled" / str(cpi.RELEASE_DAY))
    attempts = {}
    for name, start in cpi.SLOTS.items():
        try:
            attempts.update(
                publisher_receipts.replay(
                    folder,
                    cutoff,
                    {name: start},
                    lambda slot, start: cpi.reconstruct(slot, start, baseline),
                )
            )
        except UNREADABLE as error:
            attempts[name] = {"status": "invalid_archive", "reason": str(error)}

    summary = published_attempts({"attempts": attempts}, cutoff, C29_PUBLISHER_DEADLINE)
    on_time = [
        row["available_at_utc"]
        for row in attempts.values()
        if row["status"] == "verified" and row["published_by_deadline"]
    ]
    if not on_time and summary["verified_editions"]:
        summary["status"] = "edition_verified_late"
    elif not on_time and any(row["status"] == "invalid_archive" for row in attempts.values()):
        summary["status"] = "invalid_archive"
    return {
        **summary,
        "reference_month": cpi.REFERENCE_MONTH,
        "baseline_sha256": baseline["sha256"],
        "baseline_available_at_utc": baseline["available_at_utc"],
        "verified_on_time_editions": len(on_time),
        "first_on_time_at_utc": min(on_time, default=None),
    }


def productivity_snapshots(root, cutoff):
    folder = checked(
        root
        / productivity.ARCHIVE
        / "iex-opening-snapshots"
        / "scheduled"
        / str(productivity_market.SESSION)
    )
    rows = {
        name: productivity_market.read_slot(folder, name, sample, cutoff)
        for _, samples in productivity_market.calendar_windows().values()
        for name, sample in samples.items()
    }
    return {
        **snapshots_summary(
            rows,
            productivity_market.SYMBOLS,
            quote_for=lambda row, symbol: row["symbols"][symbol].get(
                "quote", row["symbols"][symbol]
            ),
        ),
        "opening_minute_bars": productivity_market.opening_summary(rows),
    }


def claims_snapshots(root, cutoff, *, day, windows):
    archive = checked(root / claims.ARCHIVE)
    folder = checked(archive / "iex-opening-snapshots" / "scheduled" / str(day))
    report = claims_market.readout(archive, folder, day, cutoff, windows)
    return {
        **snapshots_summary(
            report["snapshots"],
            productivity_market.SYMBOLS,
            quote_for=lambda row, symbol: row["symbols"][symbol].get(
                "quote", row["symbols"][symbol]
            ),
        ),
        **{
            key: report[key]
            for key in (
                "calendar_context",
                "opening_cutoff_utc",
                "opening_minute_bars",
                "paired_opening_minute_bars",
                "opening_inputs_at_cutoff",
            )
        },
    }


def claims_pair_status(root, cutoff, *, day, deadline):
    report = claims_market.source_pairs(checked(root / claims.ARCHIVE), day, cutoff)
    if report["status"] == "invalid_archive":
        return report
    verified = [report["pairs"][name] for name in claims_market.visible_pair_names(report, cutoff)]
    conflicts = claims_market.visible_conflicts(report, cutoff)
    if conflicts:
        status = "pair_unverified"
    else:
        status = (
            "pair_verified" if verified else "pending" if cutoff < deadline else "pair_unverified"
        )
    keys = (
        "status",
        "available_at_utc",
        "prior_attempt",
        "prior_receipt_sha256",
        "current_receipt_sha256",
        "reason",
    )
    return {
        "status": status,
        "source_status": report["status"],
        "verified_pairs": len(verified),
        "first_verified_at_utc": min((pair["available_at_utc"] for pair in verified), default=None),
        **({"conflicts": conflicts} if conflicts else {}),
        "pairs": {
            name: {key: pair[key] for key in keys if key in pair}
            for name, pair in report["pairs"].items()
        },
    }


def productivity_history_status(root, cutoff):
    report = productivity_history.audit(checked(root / productivity.ARCHIVE), cutoff)
    vintages = report["historical_vintages"]
    verified = sum(row["status"] == "verified_history" for row in vintages.values())
    if verified == len(vintages):
        status = "verified_history"
    elif verified:
        status = "partial"
    elif any(row["status"] == "pending" for row in vintages.values()):
        status = "pending"
    else:
        status = "unverified"
    keys = (
        "status",
        "available_at_utc",
        "published_by_deadline",
        "archive_sha256",
        "record_counts",
        "http_body_receipts_utc",
        "reason",
    )
    return {
        "status": status,
        "vintages": {
            name: {key: row[key] for key in keys if key in row} for name, row in vintages.items()
        },
        "snapshot_comparisons": {
            name: {symbol: row["snapshot_comparisons"] for symbol, row in summaries.items()}
            for name, summaries in report.get("snapshot_comparisons", {}).items()
        },
        **{key: report[key] for key in ("history_to_history", "snapshot_archive") if key in report},
    }


def nfib_status(root, cutoff, deadline):
    report = nfib.replay(checked(root / productivity.ARCHIVE / nfib.RELATIVE), cutoff)
    jobs = report["earlier_jobs"]
    return {
        **published_attempts(report, cutoff, deadline),
        "earlier_jobs_available_at_utc": jobs["available_at_utc"] if jobs else None,
    }


def crude_matched(root, cutoff, day):
    (pair,) = oil_pair.audit(root, cutoff, release_date=day)["pairs"]
    publisher = pair["publisher"]
    return {
        "status": pair["status"],
        "publisher_status": publisher["status"],
        "publisher_available_at_utc": publisher.get("receipt", {}).get("available_at_utc"),
        "market_statuses": {role: row["status"] for role, row in pair["market_archives"].items()},
        "gaps": pair.get("gaps", []),
    }


def gas_matched(root, cutoff):
    slots = gas_quotes.plan()
    if cutoff < stamp(slots["release"]["end_utc"]) + gas_quotes.stream.GRACE:
        return {"status": "pending"}
    report = gas_quotes.audit(root, slots, cutoff)
    matched = report["publisher_matched"]
    return {
        "status": matched["status"],
        "publisher_available_at_utc": matched.get("publisher_available_at_utc"),
        "market_statuses": {role: row["status"] for role, row in report["sessions"].items()},
        "matched_checkpoints": {
            role: {
                lag: {
                    "cutoff_utc": row["cutoff_utc"],
                    "quote_statuses": {
                        symbol: quote["status"] for symbol, quote in row["quotes"].items()
                    },
                }
                for lag, row in checkpoints.items()
            }
            for role, checkpoints in matched.get("windows", {}).items()
        },
    }


def seasonal_status(root, cutoff, name):
    report = gas_context.replay(checked(root / gas_context.ARCHIVE / str(gas.RELEASE)), cutoff)
    row = report["attempts"][name]
    first = report["first_complete_before_release"]
    keys = ("status", "available_at_utc", "available_before_release", "reason")
    return {
        **{key: row[key] for key in keys if key in row},
        "first_complete_before_release_at_utc": first["available_at_utc"] if first else None,
    }


def scheduled_checks():
    """Bind the registered cases to their native receipt verifiers."""
    checks = []

    def add_publisher(case, day, name, relative, deadline, reader, *, match=None):
        checks.append(
            Check(
                case,
                day,
                name,
                deadline,
                partial(
                    publisher_check,
                    relative=relative,
                    reader=reader,
                    deadline=deadline,
                    match=match,
                ),
            )
        )

    def add_stream(case, relative, slot, *, symbols=None, deadline=None, quote_only=False):
        day = date.fromisoformat(slot["session_date_et"])
        checks.append(
            Check(
                case,
                day,
                f"iex_{slot.get('role', 'release')}",
                deadline or stamp(slot["capture_deadline_utc"]),
                partial(
                    stream_check,
                    relative=relative,
                    slot=slot,
                    deadline=deadline,
                    quote_only=quote_only,
                    symbols=symbols,
                ),
            )
        )

    for day, slot in eia_quotes.plan().items():
        end = eia_quotes.planned_capture_end(slot).to_pydatetime() + eia_quotes.BAR_GRACE
        if slot["role"] == "release":
            add_publisher(
                "C20",
                day,
                "eia_crude",
                crude.ARCHIVE / "scheduled" / str(day),
                crude.scheduled_at(day) + timedelta(minutes=crude.CAPTURE_MINUTES),
                lambda folder, cutoff, day=day: crude.replay(folder, day, cutoff),
            )
            checks.append(Check("C20", day, "matched_inputs", end, partial(crude_matched, day=day)))
        add_stream("C20", eia_quotes.ARCHIVE / str(day), slot, deadline=end)

    gas_slots = gas_quotes.plan()
    for slot in gas_slots.values():
        day = date.fromisoformat(slot["session_date_et"])
        end = stamp(slot["end_utc"]) + gas_quotes.stream.GRACE
        add_stream(
            "C21",
            gas_quotes.ARCHIVE / str(day),
            slot,
            symbols=gas_quotes.SYMBOLS,
            deadline=end,
            quote_only=True,
        )
    add_publisher(
        "C21",
        gas.RELEASE,
        "eia_gas",
        gas.ARCHIVE / "scheduled" / str(gas.RELEASE),
        max(gas.SLOTS.values()) + timedelta(minutes=2),
        gas.replay,
    )
    gas_end = stamp(gas_slots["release"]["end_utc"]) + gas_quotes.stream.GRACE
    checks.append(Check("C21", gas.RELEASE, "matched_quotes", gas_end, gas_matched))
    for name, start in gas_context.SLOTS.items():
        day = start.astimezone(crude.EASTERN).date()
        checks.append(
            Check(
                "C21",
                day,
                f"seasonal_{name}",
                start + gas_context.LAUNCH_WINDOW,
                partial(seasonal_status, name=name),
            )
        )

    for case, module, publisher, market_folder in (
        ("C22", marts_market, marts, "opening-iex"),
        ("C23", g19, g19.publisher, "late-session-iex"),
        ("C24", wholesale_market, wholesale, "post-release-iex"),
    ):
        day = module.SESSION
        root = publisher.ARCHIVE
        reader = publisher.replay
        match = None
        if case == "C24":
            reader = read_wholesale_publisher
            match = "revision"
        add_publisher(
            case,
            day,
            "publisher",
            root / "scheduled" / str(day),
            max(publisher.SLOTS.values()) + timedelta(minutes=2),
            reader,
            match=match,
        )
        add_stream(case, root / market_folder / "scheduled" / str(day), module.plan())

    checks.append(
        Check(
            "C24",
            wholesale_market.SESSION,
            "iex_release_samples",
            max(wholesale_rest.SLOTS.values()) + wholesale_rest.WINDOW,
            wholesale_snapshots,
        )
    )
    day = productivity_market.SESSION
    add_publisher(
        "C25",
        day,
        "bls_productivity",
        productivity.ARCHIVE,
        max(productivity.SLOTS.values()) + timedelta(minutes=2),
        read_productivity_publisher,
        match="revision_percentage_points",
    )
    nfib_deadline = max(nfib.FULL_SLOTS.values()) + timedelta(minutes=2)
    checks.append(
        Check("C25", day, "nfib", nfib_deadline, partial(nfib_status, deadline=nfib_deadline))
    )
    snapshots_end = max(
        sample.deadline
        for _, samples in productivity_market.calendar_windows().values()
        for sample in samples.values()
    )
    checks.append(Check("C25", day, "iex_opening_samples", snapshots_end, productivity_snapshots))
    history_end = max(productivity_history.SLOTS.values()) + productivity_history.WINDOW
    checks.append(
        Check("C25", day, "iex_opening_history", history_end, productivity_history_status)
    )
    for day in claims.PILOT_DATES:
        mark = claims.scheduled_at(day)
        edition_end = max(publisher_receipts.release_slots(mark).values()) + timedelta(minutes=2)
        add_publisher(
            "C26",
            day,
            "dol_claims",
            claims.ARCHIVE,
            edition_end,
            lambda archive, cutoff, day=day: {
                "attempts": claims.scheduled_attempts(archive, day, cutoff)
            },
        )
        if day not in claims_market.CONTEXT:
            continue
        windows = productivity_market.calendar_windows(day, mark)
        snapshots_end = max(
            sample.deadline for _, slots in windows.values() for sample in slots.values()
        )
        checks.extend(
            (
                Check(
                    "C26",
                    day,
                    "matched_claims_editions",
                    edition_end,
                    partial(claims_pair_status, day=day, deadline=edition_end),
                ),
                Check(
                    "C26",
                    day,
                    "iex_opening_samples",
                    snapshots_end,
                    partial(claims_snapshots, day=day, windows=windows),
                ),
            )
        )
    checks.extend(
        (
            Check(
                "C28",
                C28_DAY,
                "census_business_formation",
                C28_PUBLISHER_DEADLINE,
                c28_publisher_status,
            ),
            Check("C28", C28_DAY, "iex_release_samples", C28_MARKET_DEADLINE, c28_market_status),
            Check(
                "C29", cpi.RELEASE_DAY, "bls_cpi_api", C29_PUBLISHER_DEADLINE, c29_publisher_status
            ),
        )
    )
    return sorted(checks, key=lambda item: (item.day, item.case, item.name))


def read_wholesale_publisher(folder, cutoff):
    baseline = checked(folder.parents[1] / "baselines" / wholesale.EDITION)
    return wholesale.replay(folder, baseline, cutoff)


def read_productivity_publisher(archive, cutoff):
    return productivity.replay(
        archive, checked(archive / "scheduled" / str(productivity.REVISED)), cutoff
    )


def audit(root, checks, cutoff):
    results = []
    for check in checks:
        try:
            evidence = check.read(root, cutoff)
        except UNREADABLE as error:
            evidence = {"status": "invalid_archive", "reason": str(error)}
        results.append(
            {
                "case": check.case,
                "session_date_et": str(check.day),
                "component": check.name,
                "capture_deadline_utc": check.deadline.isoformat(),
                **evidence,
            }
        )
    return {
        "scope": COVERAGE_SCOPE,
        "as_of_utc": cutoff.isoformat(),
        "checks": results,
    }


def audit_clock(day, at=AUDIT_START):
    return datetime.combine(day, at, crude.EASTERN).astimezone(UTC)


def publication_record(path, *, cutoff, started, deadline, expected):
    receipt = read_timed_report(path, cutoff)
    if receipt is None:
        return None
    raw, available = receipt
    report = json.loads(raw)
    if (
        available < started
        or report["scope"] != COVERAGE_SCOPE
        or stamp(report["as_of_utc"]) != started
    ):
        raise ValueError("Coverage report disagrees with its collection or publication clock")
    recorded = Counter(
        (row["case"], row["session_date_et"], row["component"], row["capture_deadline_utc"])
        for row in report["checks"]
    )
    if recorded != expected:
        raise ValueError("Coverage report does not match the registered session checks")
    return {
        "status": "published_on_time" if available < deadline else "published_late",
        "published_at_utc": available.isoformat(),
        "report_sha256": sha256(raw).hexdigest(),
        "check_statuses": dict(Counter(row["status"] for row in report["checks"])),
    }


def session_publications(root, day, checks, cutoff):
    opens, deadline = audit_clock(day), audit_clock(day, at=AUDIT_END)
    result = {
        "session_date_et": str(day),
        "scheduled_at_utc": opens.isoformat(),
        "publication_deadline_utc": deadline.isoformat(),
        "attempts": {},
    }
    if cutoff < opens:
        return {**result, "status": "pending"}
    folder = checked(root / ARCHIVE / str(day))
    expected = Counter(
        (check.case, str(check.day), check.name, check.deadline.isoformat()) for check in checks
    )
    attempts = result["attempts"]
    suffix = ".publication.json"
    for marker in sorted(folder.glob(f"*{suffix}")):
        name = marker.name.removesuffix(suffix)
        try:
            started = datetime.strptime(name, REPORT_STAMP).replace(tzinfo=UTC)
        except ValueError:
            continue
        if started.strftime(REPORT_STAMP) != name or started > cutoff:
            continue
        path = folder / f"{name}.json"
        try:
            record = publication_record(
                path, cutoff=cutoff, started=started, deadline=deadline, expected=expected
            )
            if record is None:
                continue
            if not opens <= started < deadline:
                raise ValueError("Coverage report started outside the registered audit window")
        except UNREADABLE as error:
            record = {"status": "invalid_archive", "reason": str(error)}
        attempts[path.name] = record
    statuses = {attempt["status"] for attempt in attempts.values()}
    fallback = "pending" if cutoff < deadline else "unpublished"
    result["status"] = next(
        (
            status
            for status in ("published_on_time", "published_late", "invalid_archive")
            if status in statuses
        ),
        fallback,
    )
    return result


def publication_status(root, checks, cutoff):
    by_day = {}
    for check in checks:
        by_day.setdefault(check.day, []).append(check)
    return {
        "scope": "prospective_release_research_publications_v1",
        "as_of_utc": cutoff.isoformat(),
        "sessions": [
            session_publications(root, day, by_day[day], cutoff) for day in sorted(by_day)
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "status", "publications", "run-due"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--session", type=date.fromisoformat)
    args = parser.parse_args()
    clock = now_utc()
    read_only = args.mode in ("status", "publications")
    if args.as_of is not None and (not read_only or args.as_of > clock):
        parser.error("Only status and publications accept a past --as-of clock")
    if args.session is not None and not read_only:
        parser.error("Only status and publications accept a --session filter")
    try:
        root = _check(args.root, collection=True)
        checks = scheduled_checks()
        days = sorted({check.day for check in checks})
        if args.mode == "plan":
            report = {"scheduled_audits_utc": [audit_clock(day).isoformat() for day in days]}
        elif read_only:
            checks = [check for check in checks if args.session in (None, check.day)]
            if not checks:
                parser.error("The requested date has no release research capture")
            reader = audit if args.mode == "status" else publication_status
            report = reader(root, checks, args.as_of or clock)
        else:
            local = clock.astimezone(crude.EASTERN)
            if local.date() not in days or not AUDIT_START <= local.time() < AUDIT_END:
                print(json.dumps({"status": "outside_audit_window"}))
                return 0
            report = audit(root, [check for check in checks if check.day == local.date()], clock)
            path = checked(
                root / ARCHIVE / local.date().isoformat() / f"{clock:{REPORT_STAMP}}.json"
            )
            publish_timed_report(path, report)
            report = {
                "status": "coverage_recorded",
                "archive": str(path.relative_to(root)),
                "check_statuses": dict(Counter(row["status"] for row in report["checks"])),
            }
        print(json.dumps(report, indent=2, allow_nan=False))
        return 0
    except UNREADABLE as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
