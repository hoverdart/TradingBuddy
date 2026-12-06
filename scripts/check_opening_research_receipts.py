"""Check the scheduled opening research receipts without contacting market feeds."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import audit_delayed_sip_bar_versions as bar_history
import audit_iex_quote_market_conditions as quote_conditions
import audit_opening_auction_timeline as auction
import compare_iex_opening_quotes as quote_history
import observe_h1_paper_account as h1_paper_account
import observe_opening_h1_quote_visibility as h1_visibility
import observe_opening_shadow_decision as h1_shadow
import probe_iex_premarket_status as premarket_status
import replay_delayed_sip_candles as candle_replay
import verify_alpaca_stream as opening_stream
from check_forward_coverage import DEFAULT_ROOT
from opening_context_receipts import opening_context_status, read_saved_report, verify_saved_context
from opening_quote_handoff import quote_handoff
from opening_receipt_publication import publish_timed_report, read_timed_report
from opening_reference_windows import (
    MINUTE,
    OPENING_RANGE_MINUTES,
    h1_input_windows,
    reference_windows,
    wick_input_windows,
)
from probe_alpaca_stream import (
    H1_ENTRY_MINUTES,
    MODEL_MINUTES,
    QUOTE_FRAMES_FILE,
    RESEARCH_MINUTES,
    SYMBOLS,
    opening_bounds,
)
from probe_alpaca_stream import opening_archive as opening_archive
from verify_alpaca_stream import opening_capture

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

EXTENDED_SESSION = date(2026, 12, 11)
SESSIONS = tuple(date(2026, 12, day) for day in range(7, 12))
STATUS_ARCHIVE = Path("data/quarantine/opening-research-receipts")
ATTEMPT_ARCHIVE = Path("data/quarantine/opening-research-report-attempts")
ATTEMPT_START = "opening_research_report_started_v1"
ATTEMPT_COMPLETE = "opening_research_report_completed_v1"
STAMP = "%Y%m%dT%H%M%S%fZ"
QUOTE_CONNECTION_DELAY = timedelta(minutes=13)
H1_RECONCILIATION_OFFSET = timedelta(minutes=49)
H1_SECTION = "h1_shadow_reconciliation"
H1_VISIBILITY_SECTION = "h1_independent_quote_visibility"
H1_READOUT_SECTION = "h1_cutoff_evidence_readout"
# The historical bar section landed in c4c8cdb. The first retained context report
# was checked on December 5 at this clock, before its add-context commit.
HISTORICAL_SIP_BARS_START = datetime(2026, 12, 4, 20, 21, 45, tzinfo=UTC)
OPENING_CONTEXT_START = datetime(2026, 12, 5, 9, 22, 56, 93013, tzinfo=UTC)


def checked_path(path):
    if _check(path, collection=True) != path:
        raise ValueError("Opening research evidence path contains a symlink")
    return path


def scheduled(check, scheduled_at, checked_at):
    if checked_at < scheduled_at:
        result = {"status": "pending"}
    else:
        try:
            result = check()
        except auction.UNREADABLE as error:
            result = {"status": "unverified", "reason": str(error)}
    return {"scheduled_at_utc": scheduled_at.isoformat(), **result}


def h1_reconciliation(root, session, scheduled_at, checked_at):
    directory = checked_path(
        root / h1_shadow.H1_ENTRY.archive / session.isoformat() / "reconciliation"
    )
    candidates = []
    for path in directory.glob("*.json"):
        try:
            audit_clock = datetime.strptime(path.stem, STAMP).replace(tzinfo=UTC)
        except ValueError:
            continue
        if audit_clock.strftime(STAMP) == path.stem and scheduled_at <= audit_clock <= checked_at:
            scheduled_minute = audit_clock < scheduled_at + MINUTE
            candidates.append((scheduled_minute, audit_clock, path))
    for on_schedule, audit_clock, path in sorted(candidates, reverse=True):
        publication = read_timed_report(path, checked_at)
        if publication is None:
            continue
        raw, available = publication
        if available < audit_clock:
            raise ValueError("H1 reconciliation publication precedes its check clock")
        stored = json.loads(raw)
        legacy = stored.get("scope") == h1_shadow.H1_LEGACY_AUDIT_SCOPE
        replayed = h1_shadow.reconcile_h1(root, session, audit_clock, legacy=legacy)
        if stored != replayed:
            raise ValueError("Retained H1 reconciliation disagrees with its archived evidence")
        decision = replayed["decision"]
        return {
            "status": replayed["status"] if on_schedule else "requires_review",
            **(
                {"reason": "reconciliation_started_after_scheduled_minute"}
                if not on_schedule
                else {}
            ),
            "source_audit_status": replayed["status"],
            "source_audit_checked_at_utc": audit_clock.isoformat(),
            "source_audit_available_at_utc": available.isoformat(),
            "source_audit_sha256": sha256(raw).hexdigest(),
            "capture_status": replayed["capture"]["status"],
            "archive_verification": replayed["capture"].get("archive_verification"),
            "decision_status": decision["status"],
            "deadline_status": decision.get("deadline_status"),
            "no_trade_reason": decision.get("no_trade_reason"),
            **({} if legacy else {"handoff": replayed["handoff"]}),
        }
    return {"status": "not_observed", "reason": "h1_reconciliation_not_published"}


def opening_reference_receipts(
    verified,
    observations,
    opening,
    minutes,
    *,
    missing_bars_only,
    include_wick_inputs=False,
    h1_observer_deadline=None,
):
    checked_separately = {"missing_duplicate_or_early_bar"}
    if missing_bars_only:
        checked_separately.add("capture_incomplete_or_interrupted")
    blockers = [item for item in verified["blockers"] if item not in checked_separately]
    if blockers:
        return {"status": "unverified", "capture_blockers": blockers}

    commits = verified.get("frame_commit_receipts")
    by_frame = {}
    for item in commits or ():
        key = item["frame_sha256"], opening_stream.parse_utc(item["received_at_utc"])
        by_frame.setdefault(key, opening_stream.parse_utc(item["committed_at_utc"]))

    received, committed = ({symbol: {} for symbol in SYMBOLS} for _ in range(2))
    xlf_positive_volume = set()
    for item in observations:
        symbol, stamp = item.symbol, item.bar.start
        if stamp in received[symbol] or item.received_time < item.bar.end:
            return {"status": "unverified", "reason": "duplicate_or_early_initial_bar"}
        received[symbol][stamp] = item.available_at
        if include_wick_inputs and symbol == "XLF" and item.bar.volume > 0:
            xlf_positive_volume.add(stamp)
        if commits is not None:
            key = item.vendor_response_hash, item.received_time
            if key not in by_frame:
                return {"status": "unverified", "reason": "missing_initial_bar_commit"}
            committed[symbol][stamp] = max(item.available_at, by_frame[key])

    expected = [opening + offset * MINUTE for offset in range(minutes)]
    cutoffs = range(OPENING_RANGE_MINUTES + 1, minutes + 1)

    def coverage(by_symbol):
        xlf, spy = by_symbol["XLF"], by_symbol["SPY"]
        paired = {stamp: max(xlf[stamp], spy[stamp]) for stamp in xlf.keys() & spy.keys()}
        return {
            label: reference_windows(expected, clocks, cutoffs)
            for label, clocks in {**by_symbol, "paired": paired}.items()
        }

    report = {
        "status": "verified",
        "bar_version": "first_published",
        "at_local_receipt": coverage(received),
        "frame_commit_evidence": "not_observed" if commits is None else "verified",
        **({"at_disk_commit": coverage(committed)} if commits is not None else {}),
    }
    if include_wick_inputs:
        report["h2_xlf_inputs"] = {
            "at_local_receipt": wick_input_windows(expected, received["XLF"], xlf_positive_volume),
            **(
                {
                    "at_disk_commit": wick_input_windows(
                        expected, committed["XLF"], xlf_positive_volume
                    )
                }
                if commits is not None
                else {}
            ),
        }
    if h1_observer_deadline is not None:
        report["h1_xlf_inputs"] = {
            "at_local_receipt": h1_input_windows(expected, received["XLF"], h1_observer_deadline),
            **(
                {
                    "at_disk_commit": h1_input_windows(
                        expected, committed["XLF"], h1_observer_deadline
                    )
                }
                if commits is not None
                else {}
            ),
        }
    return report


def iex_opening(
    root,
    session,
    checked_at,
    opening,
    deadline,
    minutes=MODEL_MINUTES,
    *,
    include_wick_inputs=False,
    include_h1_inputs=False,
    include_h1_quote_handoff=False,
):
    attempt, manifest, blocker = opening_capture(root, session, checked_at, minutes)
    if blocker:
        status = "incomplete" if attempt else "not_observed"
        return {"status": status, "reason": blocker}
    publication = read_timed_report(attempt / "verification.json", checked_at)
    if publication is None:
        return {"status": "not_observed", "reason": "verification_not_observed"}
    raw, available = publication
    finished = opening_stream.parse_utc(json.loads(manifest)["finished_at"])
    if available < finished:
        raise ValueError("IEX verification publication precedes capture completion")
    verified, observations = opening_stream.read_attempt(
        attempt, session, opening, deadline, minutes=minutes
    )
    if json.loads(raw) != verified or sha256(manifest).hexdigest() != verified["manifest_sha256"]:
        raise ValueError("Retained IEX verification disagrees with capture replay")
    source = json.loads(manifest)
    quotes = verified.get("quote_observations", {"status": "not_observed"})
    result = {
        "status": quotes["status"],
        "capture_finished_at_utc": finished.isoformat(),
        "manifest_sha256": verified["manifest_sha256"],
        "verification_sha256": sha256(raw).hexdigest(),
        "verification_available_at_utc": available.isoformat(),
    }
    if minutes == MODEL_MINUTES:
        result["bar_cutoff_outcome"], _ = opening_stream.cutoff_outcome(verified)
    else:
        observer_deadline = (
            opening_bounds(session, minutes=H1_ENTRY_MINUTES)[1] if include_h1_inputs else None
        )
        result["bar_capture_status"] = verified["status"]
        references = opening_reference_receipts(
            verified,
            observations,
            opening,
            minutes,
            missing_bars_only=bool(source["missing"]) and not source["interruptions"],
            include_wick_inputs=include_wick_inputs,
            h1_observer_deadline=observer_deadline,
        )
        result["opening_reference_coverage"] = references
        if quotes["status"] == "verified":
            result["quote_boundary_coverage"] = verified["quote_boundary_coverage"]
        if include_h1_quote_handoff:
            result["h1_input_quote_handoff"] = h1_input_quote_handoff(
                attempt, source, quotes, references, observer_deadline
            )
    if quotes["status"] == "verified":
        result.update(
            quote_frames_sha256=quotes["frames_sha256"],
            expected_boundaries=minutes,
            both_symbols_two_sided=quotes["both_symbols_two_sided"],
            both_symbols_two_sided_from_completed_minute=quotes[
                "both_symbols_two_sided_from_completed_minute"
            ],
        )
    elif reason := quotes.get("reason"):
        result["reason"] = reason
    return result


def h1_input_quote_handoff(attempt, manifest, quotes, references, observer_deadline):
    if quotes["status"] != "verified":
        return {"status": "quote_archive_unverified"}
    first = references.get("h1_xlf_inputs", {}).get("at_disk_commit", {}).get(str(H1_ENTRY_MINUTES))
    complete = first["first_complete_inputs_at_utc"] if first is not None else None
    raw = opening_stream.safe_read(attempt / QUOTE_FRAMES_FILE) if complete is not None else b""
    if complete is not None and sha256(raw).hexdigest() != quotes["frames_sha256"]:
        raise ValueError("Opening quote archive changed during the H1 handoff audit")
    parse = opening_stream.parse_utc
    return quote_handoff(
        raw,
        parse(complete) if complete is not None else None,
        observer_deadline,
        [parse(item) for item in manifest["subscriptions_at"]],
        [parse(item) for item in manifest.get("status_interruptions_at", ())],
    )


def boundary_status_counts(rows):
    return dict(Counter(row["symbols"][symbol]["status"] for row in rows for symbol in SYMBOLS))


def iex_quote_connections(root, session, checked_at, opening, deadline, minutes, stream):
    attempt, manifest, blocker = opening_capture(root, session, checked_at, minutes)
    if blocker:
        return {"status": "incomplete" if attempt else "not_observed", "reason": blocker}
    publication = read_timed_report(attempt / "quote-connection-audit.json", checked_at)
    if publication is None:
        return {"status": "not_observed", "reason": "quote_connection_audit_not_observed"}
    raw, available = publication
    finished = opening_stream.parse_utc(json.loads(manifest)["finished_at"])
    if available < finished:
        raise ValueError("Quote connection audit publication precedes its capture")
    retained = json.loads(raw)
    capture = sha256(manifest).hexdigest()
    if retained["manifest_sha256"] != capture or stream.get("manifest_sha256", capture) != capture:
        raise ValueError(
            "IEX quote connection audit and opening verification identify different captures"
        )
    replayed = opening_stream.quote_connection_audit(
        attempt, session, opening, deadline, minutes=minutes
    )
    if retained != replayed:
        raise ValueError("Retained IEX quote connection audit disagrees with capture replay")
    quotes = replayed["quote_observations"]
    report = {
        "status": quotes["status"],
        "manifest_sha256": capture,
        "audit_available_at_utc": available.isoformat(),
        "audit_sha256": sha256(raw).hexdigest(),
    }
    if reason := quotes.get("reason"):
        report["reason"] = reason
    if "cutoffs" in quotes:
        report.update(
            continuous_subscription_from_open=quotes["continuous_subscription_from_open"],
            both_symbols_two_sided=quotes["both_symbols_two_sided"],
            boundary_connection_states=dict(
                Counter(row["connection_state"] for row in quotes["cutoffs"])
            ),
        )
    return report


def iex_history(root, session, checked_at, opening, deadline, stream, minutes=MODEL_MINUTES):
    if stream["status"] != "verified":
        return {"status": "incomplete", "reason": "opening_quote_verification_unavailable"}
    attempt, _, blocker = opening_capture(root, session, checked_at, minutes)
    if blocker:
        raise ValueError("IEX opening attempt changed during the receipt check")
    publication = read_timed_report(attempt / "quote-history-reconciliation.json", checked_at)
    if publication is None:
        return {"status": "not_observed", "reason": "historical_reconciliation_not_observed"}
    raw, available = publication
    retained = json.loads(raw)
    latest_page = max(
        max(
            opening_stream.parse_utc(stamp)
            for stamp in retained["historical_receipts"][symbol]["page_receipts_utc"]
        )
        for symbol in SYMBOLS
    )
    if available < latest_page:
        raise ValueError("IEX historical comparison publication precedes its historical pages")
    if available < opening_stream.parse_utc(stream["verification_available_at_utc"]):
        raise ValueError("IEX historical comparison publication precedes stream verification")
    if retained["stream_verification_sha256"] != stream["verification_sha256"]:
        raise ValueError("IEX quote verification changed during the receipt check")
    replay = quote_history.compare(
        attempt, session, opening, deadline, minutes, None, preflight=False
    )
    if replay != retained:
        raise ValueError("Retained IEX quote reconciliation disagrees with replay")
    cutoffs = replay["cutoffs"]
    result = {
        "status": "verified",
        "reconciliation_sha256": sha256(raw).hexdigest(),
        "reconciliation_available_at_utc": available.isoformat(),
        "last_historical_page_received_at_utc": latest_page.isoformat(),
        "boundary_status_counts": boundary_status_counts(cutoffs),
    }
    body_receipts = [
        replay["historical_receipts"][symbol].get("http_body_receipts_utc") for symbol in SYMBOLS
    ]
    if all(body_receipts):
        latest_body = max(
            opening_stream.parse_utc(stamp) for receipts in body_receipts for stamp in receipts
        )
        result["last_historical_http_body_received_at_utc"] = latest_body.isoformat()
    if minutes == RESEARCH_MINUTES:
        result["boundary_status_counts_by_window"] = {
            "opening_range": boundary_status_counts(cutoffs[:MODEL_MINUTES]),
            "after_opening_range": boundary_status_counts(cutoffs[MODEL_MINUTES:]),
        }
    return result


def delayed_reference(root, session, checked_at, *, with_closes=False):
    minutes = auction.stream.REFERENCE_MINUTES
    subdirectory = (
        f"comparison-{auction.stream.COMPARISON_MINUTES}m"
        if with_closes
        else f"reference-{minutes[-1]}m"
    )
    parent = checked_path(root / auction.ARCHIVE / subdirectory / session.isoformat())
    archives = []
    for path in parent.glob("*.json"):
        try:
            available = datetime.strptime(path.stem, STAMP).replace(tzinfo=UTC)
        except ValueError:
            continue
        if available <= checked_at and path.stem == available.strftime(STAMP):
            archives.append((available, path))
    if not archives:
        return {"status": "not_observed", "reason": "reference_audit_not_observed"}
    available, path = max(archives)
    raw = opening_stream.safe_read(path)
    retained = json.loads(raw)
    parse_utc = opening_stream.parse_utc
    audited_at = parse_utc(retained["as_of_utc"])
    if parse_utc(retained.pop("audit_available_at_utc")) != available or audited_at > available:
        raise ValueError("Retained delayed SIP audit has inconsistent receipt clocks")
    if (
        auction.audit_reference_clocks(root, session, audited_at, with_closes=with_closes)
        != retained
    ):
        raise ValueError("Retained delayed SIP audit disagrees with replay")
    checkpoints = {}
    for length in minutes:
        row = retained["checkpoints"][str(length)]
        checkpoint = {"status": row["status"]}
        if evidence := row.get("auction"):
            checkpoint["auction_status"] = evidence["status"]
        if row["status"] == "compared":
            checkpoint["symbols"] = {
                symbol: {
                    "auction_identity": evidence["auction_trade_identity"]["status"],
                    **evidence["trade_receipt_coverage"],
                }
                for symbol, evidence in row["symbols"].items()
            }
        checkpoints[str(length)] = checkpoint
    complete = all(
        row["status"] == "compared"
        and all(
            row["symbols"][symbol]["auction_identity"] == "matched"
            and not row["symbols"][symbol]["missing_minute_starts_utc"]
            for symbol in SYMBOLS
        )
        for row in checkpoints.values()
    )
    capture_status = retained["stream_capture"]["status"]
    if complete:
        status = "verified"
    elif capture_status == "unverified":
        status = "unverified"
    else:
        status = "incomplete"
    result = {
        "status": status,
        "audit_available_at_utc": available.isoformat(),
        "audit_sha256": sha256(raw).hexdigest(),
        "capture_status": capture_status,
        "checkpoints": checkpoints,
    }
    if with_closes and "manifest_sha256" in retained["stream_capture"]:
        result["capture_manifest_sha256"] = retained["stream_capture"]["manifest_sha256"]
    return result


def delayed_candles(root, session, checked_at, reference):
    visible = auction.visible_stream_attempt(
        root, session, checked_at, auction.stream.COMPARISON_MINUTES
    )
    if visible is None:
        return {"status": "not_observed", "reason": "delayed_comparison_capture_not_observed"}
    attempt, manifest_sha256 = visible
    publication = read_timed_report(attempt / "candle-replay.json", checked_at)
    if publication is None:
        return {"status": "not_observed", "reason": "candle_replay_not_observed"}
    raw, available = publication
    retained = json.loads(raw)
    if available < opening_stream.parse_utc(retained["capture_finished_at_utc"]):
        raise ValueError("Delayed candle replay publication precedes capture completion")
    expected = reference.get("capture_manifest_sha256")
    if expected is not None and expected != manifest_sha256:
        raise ValueError("Delayed reference and candle receipts identify different captures")
    result = candle_replay.replay_attempt(attempt, preflight=False)
    if result != retained or result["manifest_sha256"] != manifest_sha256:
        raise ValueError("Retained delayed SIP candles disagree with replay")
    windows = result["windows"]

    def complete(phase):
        return all(
            row["cutoffs"][phase]["symbols"][symbol]["status"] == "ready"
            for row in windows
            for symbol in SYMBOLS
        )

    if complete("scheduled_close"):
        status = "verified"
    elif complete("capture_deadline"):
        status = "late"
    else:
        status = "incomplete"
    return {
        "status": status,
        "manifest_sha256": manifest_sha256,
        "candle_replay_sha256": sha256(raw).hexdigest(),
        "candle_replay_available_at_utc": available.isoformat(),
        "windows": windows,
    }


def delayed_history(root, session, checked_at, reference, candles):
    visible = auction.visible_stream_attempt(
        root, session, checked_at, auction.stream.COMPARISON_MINUTES
    )
    if visible is None:
        return {"status": "not_observed", "reason": "delayed_comparison_capture_not_observed"}
    attempt, manifest_sha256 = visible
    publication = read_timed_report(attempt / "sip-bar-comparison.json", checked_at)
    if publication is None:
        return {"status": "not_observed", "reason": "historical_sip_comparison_not_observed"}
    raw, available = publication
    retained = json.loads(raw)
    latest_page = max(
        opening_stream.parse_utc(stamp) for stamp in retained["archive"]["page_receipts_utc"]
    )
    capture_finished = opening_stream.parse_utc(retained["capture_finished_at_utc"])
    if available < max(capture_finished, latest_page):
        raise ValueError("Delayed SIP historical comparison publication precedes its inputs")
    linked = reference.get("capture_manifest_sha256"), candles.get("manifest_sha256")
    if retained["manifest_sha256"] != manifest_sha256 or any(
        identity is not None and identity != manifest_sha256 for identity in linked
    ):
        raise ValueError(
            "Delayed SIP reference, candle, and historical receipts identify different captures"
        )
    result = bar_history.audit(attempt, None, preflight=False, session=session)
    if result != retained:
        raise ValueError("Retained historical SIP bar comparison disagrees with replay")
    bodies = result["archive"].get("http_body_receipts_utc")
    return {
        "status": "verified",
        "comparison_sha256": sha256(raw).hexdigest(),
        "comparison_available_at_utc": available.isoformat(),
        "manifest_sha256": manifest_sha256,
        "last_historical_page_received_at_utc": latest_page.isoformat(),
        **({"last_historical_http_body_received_at_utc": bodies[-1]} if bodies else {}),
        "symbols": {
            symbol: {
                "expected_minutes": evidence["expected_minutes"],
                "coverage": evidence["coverage"],
            }
            for symbol, evidence in result["symbols"].items()
        },
    }


def h1_readout(root, session, checked_at, cutoff, row):
    _, premarket_due = premarket_status.observation_window(session)
    opened, observer_deadline = opening_bounds(session, minutes=H1_ENTRY_MINUTES)
    premarket = scheduled(
        lambda: premarket_status.view(root, session, checked_at, cutoff), premarket_due, checked_at
    )
    reference = scheduled(
        lambda: quote_conditions.paper_quote_view(root, session, checked_at),
        opened + timedelta(minutes=51),
        checked_at,
    )
    account = row["h1_paper_account_observation"]
    decision = row[H1_SECTION]
    visibility = row[H1_VISIBILITY_SECTION]
    bar_inputs = (
        row["c2_iex_opening_quotes"]
        .get("opening_reference_coverage", {})
        .get("h1_xlf_inputs", {})
        .get("at_disk_commit", {})
        .get(str(H1_ENTRY_MINUTES), {})
    )
    observations = (premarket, reference, account, decision, visibility)
    status = "requires_review"
    if any(item["status"] == "pending" for item in observations):
        status = "pending"
    elif (
        premarket["status"] == "observed"
        and reference["status"] == "verified"
        and account["status"] == "observed_by_cutoff"
        and decision["status"] in {"reproduced", "abstention_reproduced"}
        and visibility["status"] == "verified_on_time"
        and bar_inputs
    ):
        status = "verified"
    return {
        "status": status,
        "decision_cutoff_utc": cutoff.isoformat(),
        "independent_quote_deadline_utc": observer_deadline.isoformat(),
        "decision_result": decision["status"],
        "no_trade_reason": decision.get("no_trade_reason"),
        "first_complete_xlf_bar_commit_utc": bar_inputs.get("first_complete_inputs_at_utc"),
        "xlf_bar_inputs_available_by_cutoff": bar_inputs.get("inputs_available_at_cutoff"),
        "independent_quote_readback_status": visibility["status"],
        "paper_account_observation_status": account["status"],
        "cash_account_eligibility": account.get("cash_account_eligibility", "unverified"),
        "premarket_subscription": premarket,
        "post_capture_paper_quote_reference": reference,
    }


def session_status(
    root,
    session,
    checked_at,
    *,
    include_quote_connections=False,
    include_wick_inputs=False,
    include_h1_reconciliation=False,
    include_h1_inputs=False,
    include_h1_quote_handoff=False,
    include_h1_quote_visibility=False,
    include_h1_paper_account=False,
    include_h1_readout=False,
):
    extended = session == EXTENDED_SESSION
    minutes = RESEARCH_MINUTES if extended else MODEL_MINUTES
    opening, deadline = opening_bounds(session, minutes=minutes)
    stream = scheduled(
        lambda: iex_opening(
            root,
            session,
            checked_at,
            opening,
            deadline,
            minutes,
            include_wick_inputs=include_wick_inputs,
            include_h1_inputs=include_h1_inputs,
            include_h1_quote_handoff=include_h1_quote_handoff,
        ),
        opening + timedelta(minutes=minutes + 3),
        checked_at,
    )
    reference = scheduled(
        lambda: delayed_reference(root, session, checked_at, with_closes=extended),
        opening + timedelta(minutes=35),
        checked_at,
    )
    report = {"session_date_et": session.isoformat()}
    if checked_at >= OPENING_CONTEXT_START:
        report["opening_context"] = opening_context_status(root, session, checked_at)
    report.update(
        {
            "c1_delayed_sip_reference": reference,
            "c2_iex_opening_quotes": stream,
            "c2_iex_historical_quotes": scheduled(
                lambda: iex_history(root, session, checked_at, opening, deadline, stream, minutes),
                opening + timedelta(minutes=76 if extended else 59),
                checked_at,
            ),
        }
    )
    if include_quote_connections:
        report["c2_iex_quote_connections"] = scheduled(
            lambda: iex_quote_connections(
                root, session, checked_at, opening, deadline, minutes, stream
            ),
            opening + timedelta(minutes=minutes) + QUOTE_CONNECTION_DELAY,
            checked_at,
        )
    if extended:
        if include_h1_reconciliation:
            due = opening + H1_RECONCILIATION_OFFSET
            report[H1_SECTION] = scheduled(
                lambda: h1_reconciliation(root, session, due, checked_at), due, checked_at
            )
        if include_h1_quote_visibility:
            due = opening + H1_RECONCILIATION_OFFSET
            report[H1_VISIBILITY_SECTION] = scheduled(
                lambda: h1_visibility.reconcile(root, session, checked_at), due, checked_at
            )
        if include_h1_paper_account:
            _, cutoff = h1_paper_account.observation_window(session)
            report["h1_paper_account_observation"] = scheduled(
                lambda: h1_paper_account.view(root, session, checked_at), cutoff, checked_at
            )
        if include_h1_readout:
            _, cutoff = h1_paper_account.observation_window(session)
            report[H1_READOUT_SECTION] = h1_readout(root, session, checked_at, cutoff, report)
        candles = scheduled(
            lambda: delayed_candles(root, session, checked_at, reference),
            opening + timedelta(minutes=37),
            checked_at,
        )
        report["c1_delayed_sip_candles"] = candles
        if checked_at >= HISTORICAL_SIP_BARS_START:
            report["c1_delayed_sip_historical_bars"] = scheduled(
                lambda: delayed_history(root, session, checked_at, reference, candles),
                opening + timedelta(minutes=39),
                checked_at,
            )
    return report


def verify_saved_report(path, root, now):
    saved, metadata = read_saved_report(path, now, SESSIONS)
    return replay_saved_report(saved, metadata, root)


def replay_saved_report(saved, metadata, root):
    checked = opening_stream.parse_utc(metadata["checked_at_utc"])
    verified = {}
    for session, row in saved.items():
        replayed = session_status(
            root,
            session,
            checked,
            include_quote_connections=metadata.get("include_quote_connections", False),
            include_wick_inputs=metadata.get("include_wick_inputs", False),
            include_h1_reconciliation=metadata.get("include_h1_reconciliation", False),
            include_h1_inputs=metadata.get("include_h1_inputs", False),
            include_h1_quote_handoff=metadata.get("include_h1_quote_handoff", False),
            include_h1_quote_visibility=metadata.get("include_h1_quote_visibility", False),
            **(
                {"include_h1_paper_account": True}
                if metadata.get("include_h1_paper_account")
                else {}
            ),
            **({"include_h1_readout": True} if metadata.get("include_h1_readout") else {}),
        )
        if row != replayed:
            absent = object()
            changed = sorted(
                key
                for key in row.keys() | replayed.keys()
                if row.get(key, absent) != replayed.get(key, absent)
            )
            raise ValueError(
                f"Opening receipt does not reproduce for {session}: {', '.join(changed)}"
            )
        verified[session.isoformat()] = [name for name in replayed if name != "session_date_et"]
    return {"scope": "verified_opening_research_receipt", **metadata, "verified_sections": verified}


def report_exit(report):
    return (
        3
        if any(
            row.get(H1_SECTION, {}).get("status", "pending")
            not in {"pending", "reproduced", "abstention_reproduced"}
            or row.get(H1_READOUT_SECTION, {}).get("status", "pending")
            not in {"pending", "verified"}
            for row in report["sessions"]
        )
        else 0
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, choices=SESSIONS)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    parser.add_argument(
        "--record-attempt", action="store_true", help="Publish start and completion receipts"
    )
    parser.add_argument(
        "--include-quote-connections",
        action="store_true",
        help="Check the independently published quote connection audit",
    )
    parser.add_argument(
        "--include-wick-inputs",
        action="store_true",
        help="Check when H2's XLF bar inputs were received and committed in the extended capture",
    )
    parser.add_argument(
        "--include-h1-reconciliation",
        action="store_true",
        help="Check the separately published H1 decision audit and its deadline result",
    )
    parser.add_argument(
        "--include-h1-inputs",
        action="store_true",
        help="Check the frozen H1 bar inputs at each extended opening cutoff",
    )
    parser.add_argument(
        "--include-h1-quote-handoff",
        action="store_true",
        help="Check the first XLF quote received after the initial H1 bar commits",
    )
    parser.add_argument(
        "--include-h1-quote-visibility",
        action="store_true",
        help="Reconcile the independent quote reader's saved observation",
    )
    parser.add_argument("--include-h1-paper-account", action="store_true")
    parser.add_argument("--include-h1-readout", action="store_true")
    verification = parser.add_mutually_exclusive_group()
    verification.add_argument(
        "--verify-context", type=Path, help="Replay only the candidate context in a retained report"
    )
    verification.add_argument(
        "--verify-report", type=Path, help="Replay the entire retained report"
    )
    args = parser.parse_args()
    if args.include_h1_quote_handoff and not args.include_h1_inputs:
        parser.error("The H1 quote handoff requires the H1 input audit")
    if args.record_attempt and not (args.session and args.retain):
        parser.error("Attempt recording requires one retained session report")
    if args.include_h1_readout and not all(
        (
            args.include_h1_inputs,
            args.include_h1_reconciliation,
            args.include_h1_quote_visibility,
            args.include_h1_paper_account,
        )
    ):
        parser.error(
            "The H1 readout requires bar inputs, reconciliation, quote reader and paper account"
        )
    if (args.verify_context or args.verify_report) and (
        args.session
        or args.retain
        or args.include_quote_connections
        or args.include_wick_inputs
        or args.include_h1_reconciliation
        or args.include_h1_inputs
        or args.include_h1_quote_handoff
        or args.include_h1_quote_visibility
        or args.include_h1_paper_account
        or args.include_h1_readout
    ):
        parser.error(
            "Report verification uses the retained scope and accepts no new report options"
        )
    checked_at = datetime.now(UTC)
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing opening research archive")
        if args.verify_context or args.verify_report:
            verified = (
                verify_saved_report(args.verify_report, root, checked_at)
                if args.verify_report
                else verify_saved_context(args.verify_context, root, checked_at, SESSIONS)
            )
            print(json.dumps(verified, sort_keys=True))
            return
        sessions = (args.session,) if args.session else SESSIONS
        attempt = None
        if args.record_attempt:
            attempt = root / ATTEMPT_ARCHIVE / args.session.isoformat() / f"{checked_at:{STAMP}}"
            publish_timed_report(
                attempt / "started.json",
                {
                    "scope": ATTEMPT_START,
                    "session_date_et": args.session.isoformat(),
                    "checked_at_utc": checked_at.isoformat(),
                },
            )
        report = {
            "scope": "scheduled_opening_research_input_receipts",
            "checked_at_utc": checked_at.isoformat(),
            **({"include_quote_connections": True} if args.include_quote_connections else {}),
            **({"include_wick_inputs": True} if args.include_wick_inputs else {}),
            **({"include_h1_reconciliation": True} if args.include_h1_reconciliation else {}),
            **({"include_h1_inputs": True} if args.include_h1_inputs else {}),
            **({"include_h1_quote_handoff": True} if args.include_h1_quote_handoff else {}),
            **({"include_h1_quote_visibility": True} if args.include_h1_quote_visibility else {}),
            **({"include_h1_paper_account": True} if args.include_h1_paper_account else {}),
            **({"include_h1_readout": True} if args.include_h1_readout else {}),
            "sessions": [
                session_status(
                    root,
                    session,
                    checked_at,
                    include_quote_connections=args.include_quote_connections,
                    include_wick_inputs=args.include_wick_inputs,
                    include_h1_reconciliation=args.include_h1_reconciliation,
                    include_h1_inputs=args.include_h1_inputs,
                    include_h1_quote_handoff=args.include_h1_quote_handoff,
                    include_h1_quote_visibility=args.include_h1_quote_visibility,
                    **({"include_h1_paper_account": True} if args.include_h1_paper_account else {}),
                    **({"include_h1_readout": True} if args.include_h1_readout else {}),
                )
                for session in sessions
            ],
        }
        if args.retain:
            available = datetime.now(UTC)
            if available < checked_at:
                raise ValueError("Local clock regressed during the opening research receipt check")
            report["available_at_utc"] = available.isoformat()
            destination = root / STATUS_ARCHIVE / f"{available:{STAMP}}.json"
            publish(checked_path(destination), report)
            if attempt is not None:
                publish_timed_report(
                    attempt / "completed.json",
                    {
                        "scope": ATTEMPT_COMPLETE,
                        "started_sha256": sha256(
                            (attempt / "started.json").read_bytes()
                        ).hexdigest(),
                        "report_filename": destination.name,
                        "report_sha256": sha256(destination.read_bytes()).hexdigest(),
                        "exit_code": report_exit(report),
                    },
                )
    except auction.UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))
    return report_exit(report)


if __name__ == "__main__":
    raise SystemExit(main())
