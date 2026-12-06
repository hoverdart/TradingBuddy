"""Record a durable observation-only decision from the live IEX cutoff prefix."""

import argparse
import json
import re
from dataclasses import dataclass, replace
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from time import sleep

from check_forward_coverage import DEFAULT_ROOT
from opening_quote_clock import quote_clock
from opening_receipt_publication import checked, marker_for, publish_timed_report, read_timed_report
from opening_transport_clock import transport_at_cutoff, transport_prefix
from probe_alpaca_stream import (
    CAPTURE_START_FILE,
    FEED,
    H1_ENTRY_CUTOFF_FILE,
    H1_ENTRY_MINUTES,
    LIVE_CUTOFF_FILE,
    MINUTE,
    MODEL_MINUTES,
    QUOTE_FRAMES_FILE,
    RESEARCH_MINUTES,
    URL,
    check_subscription,
    decode_message,
    opening_archive,
    opening_bounds,
    requested_channels,
)
from public_http_receipt import now_utc, stamp
from verify_alpaca_stream import safe_read, verify_frame_commits, verify_live_cutoff

from buddycore.contracts import Decision
from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import write_json

ARCHIVE = Path("data/quarantine/iex-opening-shadow-decisions-v1")
SCOPE = "iex_opening_shadow_decision_v1"
H1_PREVIOUS_SCOPE = "iex_h1_entry_shadow_decision_v1"
H1_MARKET_SCOPE = "iex_h1_entry_shadow_decision_v2"
H1_DEADLINE_SCOPE = "iex_h1_entry_shadow_decision_v3"
H1_CONTINUITY_SCOPE = "iex_h1_entry_shadow_decision_v4"
H1_DEADLINE_SCOPES = {H1_DEADLINE_SCOPE, H1_CONTINUITY_SCOPE}
H1_LEGACY_AUDIT_SCOPE = "iex_h1_entry_shadow_reconciliation_v1"
H1_AUDIT_SCOPE = "iex_h1_entry_shadow_reconciliation_v2"
H1_ORDER_SYMBOL = "XLF"
UNREVIEWED_MARKET_LIMITS = ("max_quote_age_seconds", "max_spread_bps", "heartbeat_timeout_seconds")
UNREADABLE = (KeyError, OSError, TypeError, ValueError)


@dataclass(frozen=True)
class Checkpoint:
    capture_minutes: int
    input_minutes: int
    receipt: str
    archive: Path
    scope: str
    decision_prefix: str
    timed: bool = False


OPENING = Checkpoint(
    MODEL_MINUTES, MODEL_MINUTES, LIVE_CUTOFF_FILE, ARCHIVE, SCOPE, "iex-opening-shadow"
)
H1_ENTRY = Checkpoint(
    RESEARCH_MINUTES,
    H1_ENTRY_MINUTES,
    H1_ENTRY_CUTOFF_FILE,
    Path("data/quarantine/iex-h1-entry-shadow-decisions-v1"),
    H1_CONTINUITY_SCOPE,
    "iex-h1-entry-shadow",
    timed=True,
)


def capture_candidates(root, session, opening, as_of, checkpoint):
    folder = checked(opening_archive(root, session, checkpoint.capture_minutes))
    candidates = []
    if not folder.is_dir():
        return candidates
    for path in sorted(folder.iterdir()):
        if not path.is_dir():
            continue
        try:
            start = json.loads(safe_read(checked(path / CAPTURE_START_FILE)))
        except FileNotFoundError:
            continue
        started = stamp(start["started_at"])
        if started > as_of:
            continue
        if start["session_date_et"] != session.isoformat() or start["feed"] != FEED:
            raise ValueError("Capture start receipt disagrees with the session or feed")
        if started <= opening + MINUTE:
            candidates.append(path)
    return candidates


def market_prefix(archive, context, opening, cutoff, observed, available, bar_prefix):
    started = stamp(json.loads(safe_read(archive / CAPTURE_START_FILE))["started_at"])
    subscriptions = [stamp(item["received_at"]) for item in context["subscription_frames"]]
    interruptions = [stamp(item) for item in context["status_interruptions_at"]]
    if any(
        clocks != sorted(clocks) or any(not started <= item <= cutoff for item in clocks)
        for clocks in (subscriptions, interruptions)
    ):
        raise ValueError("H1 market context connection clocks are outside the cutoff or unordered")
    for item in context["subscription_frames"]:
        check_subscription(decode_message(item["raw"]), True, True, include_quotes=True)
    if not observed <= stamp(context["quote_prefix_fsync_return_at_utc"]) <= available:
        raise ValueError("H1 quote sync falls outside its observation and publication clocks")

    path = checked(archive / QUOTE_FRAMES_FILE)
    size, count = context["quote_prefix_bytes"], context["quote_frame_count"]
    if type(size) is not int or not 0 <= size <= path.stat().st_size or type(count) is not int:
        raise ValueError("Invalid H1 quote prefix size or frame count")
    with path.open("rb") as stream:
        frames = stream.read(size)
    if len(frames) != size or sha256(frames).hexdigest() != context["quote_prefix_sha256"]:
        raise ValueError("H1 quote prefix checksum or boundary mismatch")
    mixed = []
    for line in bar_prefix.splitlines(keepends=True):
        if any(row["T"] == "q" for row in decode_message(json.loads(line)["raw"])):
            mixed.append(line)
    reading = quote_clock(
        frames,
        opening=opening,
        minutes=H1_ENTRY_MINUTES,
        started=started,
        finished=cutoff,
        subscriptions=subscriptions,
        continuous=len(subscriptions) == 1 and subscriptions[0] <= opening and not interruptions,
        allowed_channels={"b", "u", "s", "q"},
        mixed_frames=mixed,
        expected_frame_count=count,
        interruptions=interruptions,
        include_final_prices=True,
    )
    return (
        subscriptions,
        interruptions,
        {
            "feed": FEED,
            "continuous_subscription_from_open": reading["continuous_subscription_from_open"],
            "event_after_receipt_count": reading["event_after_receipt_count"],
            **reading["cutoffs"][-1],
        },
    )


def read_prefix(root, session, as_of, checkpoint=OPENING):
    opening, deadline = opening_bounds(session, minutes=checkpoint.capture_minutes)
    cutoff = opening + checkpoint.input_minutes * MINUTE
    if as_of < cutoff:
        return {"status": "pending"}
    try:
        candidates = capture_candidates(root, session, opening, as_of, checkpoint)
        if len(candidates) > 1:
            return {"status": "invalid", "reason": "Multiple eligible opening captures"}
        if not candidates:
            return {"status": "pending"}
        (archive,) = candidates
        path = checked(archive / checkpoint.receipt)
        timing = {}
        if checkpoint.timed:
            publication = read_timed_report(path, as_of)
            if publication is None:
                return {"status": "pending"}
            raw, available = publication
            timing = {"checkpoint_available_at_utc": available.isoformat()}
        else:
            raw = safe_read(path)
        receipt = json.loads(raw)
        observed = stamp(receipt["observed_at_utc"])
        if checkpoint.timed and observed > available:
            raise ValueError("The cutoff observation postdates its recorded publication")
        if observed > as_of:
            return {"status": "pending"}
        size = receipt["frames_prefix_bytes"]
        frames = checked(archive / "frames.jsonl")
        if type(size) is not int or not 0 <= size <= frames.stat().st_size:
            raise ValueError("Invalid opening frame prefix size")
        with frames.open("rb") as stream:
            prefix = stream.read(size)
        subscriptions, interruptions = (), ()
        context = receipt.get("market_context") if checkpoint.timed else None
        if context is not None:
            subscriptions, interruptions, quote = market_prefix(
                archive, context, opening, cutoff, observed, available, prefix
            )
            timing["quote_evidence_at_cutoff"] = quote
            if "transport_epochs" in context:
                timing["transport_evidence_at_cutoff"] = transport_at_cutoff(
                    context["transport_epochs"], subscriptions, quote["subscription_at_utc"], cutoff
                )
        result = verify_live_cutoff(
            archive,
            sha256(raw).hexdigest(),
            prefix,
            session,
            opening,
            deadline,
            include_updates=True,
            include_status=True,
            include_quotes=True,
            subscriptions=subscriptions,
            status_interruptions=interruptions,
            cutoff_minutes=checkpoint.input_minutes,
            receipt_name=checkpoint.receipt,
        )
        return {**result, **timing, "capture": archive.name}
    except FileNotFoundError:
        return {"status": "pending"}
    except UNREADABLE as error:
        return {"status": "invalid", "reason": str(error)}


def verify_market_archive(archive, manifest, context, cutoff):
    quotes = safe_read(archive / QUOTE_FRAMES_FILE)
    if (
        manifest["subscription"] != requested_channels(True, True, include_quotes=True)
        or manifest["quote_frames_sha256"] != sha256(quotes).hexdigest()
        or manifest["quote_frame_count"] != quotes.count(b"\n")
        or (quotes and not quotes.endswith(b"\n"))
    ):
        raise ValueError("H1 quote archive differs from the completed capture manifest")
    size = context["quote_prefix_bytes"]
    if size < len(quotes):
        following = json.loads(quotes[size : quotes.index(b"\n", size)])
        if stamp(following["received_at"]) < cutoff:
            raise ValueError("H1 quote prefix omitted a frame received before the cutoff")
    for key, time in (("subscription_frames", "received_at"), ("status_interruptions_at", None)):
        observed, finished = context[key], manifest.get(key, [])
        if observed != finished[: len(observed)] or any(
            stamp(item[time] if time else item) < cutoff for item in finished[len(observed) :]
        ):
            raise ValueError("H1 connection evidence differs from the completed capture manifest")
    if "transport_epochs" in context:
        recorded = manifest["h1_transport_epochs"]
        end = stamp(manifest["finished_at"]) + timedelta(microseconds=1)
        clocks = [stamp(item["received_at"]) for item in manifest["subscription_frames"]]
        transport_at_cutoff(recorded, clocks, None, end)
        if (
            transport_prefix(recorded[: len(context["subscription_frames"])], cutoff)
            != context["transport_epochs"]
        ):
            raise ValueError("H1 keepalive prefix differs from the completed capture manifest")


def verify_entry_after_capture(root, session, as_of):
    evidence = read_prefix(root, session, as_of, H1_ENTRY)
    if evidence["status"] != "verified":
        return evidence
    archive = checked(opening_archive(root, session, RESEARCH_MINUTES) / evidence["capture"])
    try:
        metadata = safe_read(archive / "manifest.json")
    except FileNotFoundError:
        return {**evidence, "archive_verification": "pending"}
    manifest = json.loads(metadata)
    finished = stamp(manifest["finished_at"])
    if finished > as_of:
        return {**evidence, "archive_verification": "pending"}
    path = archive / H1_ENTRY_CUTOFF_FILE
    frames = safe_read(archive / "frames.jsonl")
    opening, deadline = opening_bounds(session, minutes=RESEARCH_MINUTES)
    if (
        manifest["feed"] != FEED
        or manifest["provider"] != URL
        or manifest["session_date_et"] != session.isoformat()
        or stamp(manifest["first_minute_utc"]) != opening
        or stamp(manifest["deadline_utc"]) != deadline
        or manifest["frames_sha256"] != sha256(frames).hexdigest()
        or manifest["h1_entry_cutoff_sha256"] != evidence["receipt_sha256"]
        or manifest["h1_entry_publication_sha256"]
        != sha256(safe_read(marker_for(path))).hexdigest()
        or stamp(evidence["checkpoint_available_at_utc"]) > finished
    ):
        raise ValueError("H1 cutoff receipts differ from the completed capture manifest")
    commits = verify_frame_commits(frames, manifest["frame_commits"], finished)
    size = evidence["frames_prefix_bytes"]
    times = {item["frames_prefix_bytes"]: item["committed_at_utc"] for item in commits}
    cutoff = stamp(evidence["cutoff_at_utc"])
    if times.get(size) != evidence["last_prefix_fsync_return_at_utc"] or any(
        length > size and stamp(commit) < cutoff for length, commit in times.items()
    ):
        raise ValueError("H1 cutoff prefix differs from the completed frame commit chain")
    if "market_context" in evidence:
        verify_market_archive(archive, manifest, evidence["market_context"], cutoff)
    return {
        **evidence,
        "archive_verification": "verified",
        "manifest_sha256": sha256(metadata).hexdigest(),
    }


def market_readiness(evidence, *, require_continuity=True):
    blockers = {}
    if evidence["status"] != "verified":
        blockers["cutoff_receipt"] = evidence["status"]
    else:
        if not evidence["complete_initial_grid"]:
            blockers["opening_bar_grid"] = "incomplete_or_ambiguous"
        quotes = evidence.get("quote_evidence_at_cutoff", {})
        subscription = quotes.get("connection_state", "subscription_evidence_missing")
        if subscription != "subscribed":
            blockers["subscription"] = subscription
        elif require_continuity and quotes.get("continuous_subscription_from_open") is not True:
            blockers["subscription_continuity"] = "continuous_opening_subscription_unverified"
        quote = (
            quotes.get("symbols", {})
            .get(H1_ORDER_SYMBOL, {})
            .get("status", "quote_evidence_missing")
        )
        if quote != "two_sided_quote":
            blockers["order_symbol_quote"] = quote
        if quotes.get("event_after_receipt_count", {}).get(H1_ORDER_SYMBOL, 0):
            blockers["order_symbol_quote_clock"] = "exchange_time_after_receipt"
        status = evidence["trading_status_at_cutoff"]["symbols"][H1_ORDER_SYMBOL]["state"]
        if status != "resumed":
            blockers["order_symbol_exchange_status"] = status
        transport = evidence.get("transport_evidence_at_cutoff", {})
        if "last_reply" not in transport:
            blockers["transport_reply"] = transport.get("status", "transport_evidence_missing")
    return {
        "status": "blocked" if blockers else "awaiting_limit_review",
        "order_symbol": H1_ORDER_SYMBOL,
        "blockers": blockers,
        "unreviewed_limits": list(UNREVIEWED_MARKET_LIMITS),
    }


def saved_checkpoint(raw, checkpoint):
    if checkpoint == H1_ENTRY and raw["scope"] in {
        H1_PREVIOUS_SCOPE,
        H1_MARKET_SCOPE,
        H1_DEADLINE_SCOPE,
    }:
        return replace(checkpoint, scope=raw["scope"])
    return checkpoint


def decision_record(
    session,
    cutoff,
    evidence,
    recorded,
    checkpoint,
    checked_at=None,
    *,
    code_version=None,
    deadline=None,
):
    readiness = (
        market_readiness(evidence, require_continuity=checkpoint.scope == H1_CONTINUITY_SCOPE)
        if checkpoint.scope in {H1_MARKET_SCOPE, *H1_DEADLINE_SCOPES}
        else None
    )
    hash_basis = "committed_frame_prefix_sha256"
    if evidence["status"] == "verified":
        fingerprint = evidence["frames_prefix_sha256"]
        reason = "observation_only"
        if not evidence["complete_initial_grid"]:
            reason = "opening_bars_unavailable"
        elif readiness is not None and readiness["status"] == "blocked":
            reason = "opening_market_evidence_blocked"
    else:
        reason = f"opening_cutoff_{evidence['status']}"
        fingerprint = sha256(b"").hexdigest()
    if readiness is not None:
        if evidence["status"] == "verified":
            hash_basis = "h1_cutoff_receipt_sha256"
            fingerprint = evidence["receipt_sha256"]
        else:
            hash_basis = "empty_evidence_sha256"
    requires_deadline = checkpoint.scope in H1_DEADLINE_SCOPES
    if requires_deadline:
        if deadline is None:
            raise ValueError("H1 decision requires its observation deadline")
        if recorded > deadline:
            readiness["blockers"]["decision_deadline"] = "processing_finished_late"
            readiness["status"] = "blocked"
            if evidence["status"] == "verified":
                reason = "opening_cutoff_deadline_missed"
    identifier = f"{checkpoint.decision_prefix}:{session.isoformat()}"
    decision = Decision(
        event_time=cutoff,
        available_at=recorded,
        session_date=session,
        decision_id=identifier,
        as_of=cutoff,
        run_id=identifier,
        strategy_version="observation-only",
        code_version=code_version or sha256(Path(__file__).read_bytes()).hexdigest(),
        config_version=checkpoint.scope,
        visible_data_cutoff=cutoff,
        visible_data_hash=fingerprint,
        features={},
        hypothesis_id="opening-availability-check",
        proposed_side="none",
        proposed_notional=None,
        proposed_limit=None,
        proposed_expiry=None,
        no_trade_reason=reason,
    )
    return {
        "scope": checkpoint.scope,
        "feed": FEED,
        "visible_data_hash_basis": hash_basis,
        "decision": decision.model_dump(mode="json"),
        "evidence": evidence,
        **({"market_readiness": readiness} if readiness is not None else {}),
        **({"decision_deadline_utc": deadline.isoformat()} if requires_deadline else {}),
        **(
            {"evidence_checked_at_utc": checked_at.isoformat() if checked_at is not None else None}
            if checkpoint.timed
            else {}
        ),
    }


def validate_decision(raw, session, cutoff, checkpoint, visible_at, deadline):
    decision = Decision.model_validate(raw["decision"])
    identifier = f"{checkpoint.decision_prefix}:{session.isoformat()}"
    if (
        raw["scope"] != checkpoint.scope
        or raw["feed"] != FEED
        or decision.decision_id != identifier
        or decision.config_version != checkpoint.scope
        or decision.strategy_version != "observation-only"
        or re.fullmatch(r"[0-9a-f]{64}", decision.code_version) is None
        or decision.session_date != session
        or decision.as_of != cutoff
        or decision.event_time != cutoff
        or decision.visible_data_cutoff != cutoff
        or (
            checkpoint.scope in H1_DEADLINE_SCOPES
            and raw.get("decision_deadline_utc") != deadline.isoformat()
        )
        or decision.available_at > visible_at
        or decision.proposed_side != "none"
        or any(
            value is not None
            for value in (
                decision.proposed_notional,
                decision.proposed_limit,
                decision.proposed_expiry,
            )
        )
    ):
        raise ValueError("Existing shadow decision disagrees with the cutoff or observation scope")
    return decision


def read_back_path(path):
    return checked(path.with_suffix(".read-back.json"))


def publication_bindings(path, raw):
    return {
        "decision_sha256": sha256(raw).hexdigest(),
        "publication_sha256": sha256(safe_read(marker_for(path))).hexdigest(),
    }


def confirmed_publication(path, raw, available, as_of):
    try:
        confirmation = json.loads(safe_read(read_back_path(path)))
    except FileNotFoundError:
        return None
    observed = stamp(confirmation["read_back_at_utc"])
    if observed > as_of:
        return None
    if observed < available or any(
        confirmation[key] != value for key, value in publication_bindings(path, raw).items()
    ):
        raise ValueError("H1 publication read-back disagrees with the saved decision or clock")
    return observed


def deadline_status(recorded, confirmed, deadline):
    if recorded > deadline:
        return "processing_finished_late"
    if confirmed is None:
        return "publication_unconfirmed"
    if confirmed > deadline:
        return "publication_confirmed_late"
    return "on_time"


def persist(path, session, cutoff, candidate, checkpoint, deadline):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if candidate is not None:
        try:
            write_json(path, candidate)
        except FileExistsError:
            pass
    raw = json.loads(safe_read(path))
    recorded_checkpoint = saved_checkpoint(raw, checkpoint)
    decision = validate_decision(raw, session, cutoff, recorded_checkpoint, now_utc(), deadline)
    publish_timed_report(path, raw)
    published, available = read_timed_report(path, now_utc())
    if available < decision.available_at:
        raise ValueError("Shadow publication precedes the recorded decision")
    result = {**raw, "published_at_utc": available.isoformat()}
    if recorded_checkpoint.scope in H1_DEADLINE_SCOPES:
        observed = now_utc()
        confirmation = read_back_path(path)
        if not confirmation.exists():
            try:
                write_json(
                    confirmation,
                    {
                        **publication_bindings(path, published),
                        "read_back_at_utc": observed.isoformat(),
                    },
                )
            except FileExistsError:
                pass
        confirmed = confirmed_publication(path, published, available, now_utc())
        result["publication_confirmed_at_utc"] = confirmed.isoformat() if confirmed else None
        result["deadline_status"] = deadline_status(decision.available_at, confirmed, deadline)
    return result


def run_due(root, session, checkpoint=OPENING):
    opening, deadline = opening_bounds(session, minutes=checkpoint.input_minutes)
    cutoff = opening + checkpoint.input_minutes * MINUTE
    path = checked(root / checkpoint.archive / session.isoformat() / "decision.json")
    if path.is_file():
        return persist(path, session, cutoff, None, checkpoint, deadline)
    started = now_utc()
    if checkpoint == H1_ENTRY and started >= deadline:
        return {"status": "decision_window_missed", "decision_deadline_utc": deadline.isoformat()}
    if not cutoff <= started < deadline:
        return {"status": "outside_decision_window"}
    checked_at = None
    while (clock := now_utc()) < deadline:
        evidence = read_prefix(root, session, clock, checkpoint)
        checked_at = clock
        if evidence["status"] != "pending":
            break
        sleep(0.05)
    else:
        evidence = {"status": "unavailable"}
    candidate = decision_record(
        session, cutoff, evidence, now_utc(), checkpoint, checked_at, deadline=deadline
    )
    return persist(path, session, cutoff, candidate, checkpoint, deadline)


def reconcile_decision(root, session, cutoff, deadline, as_of):
    path = checked(root / H1_ENTRY.archive / session.isoformat() / "decision.json")
    publication = read_timed_report(path, as_of)
    if publication is None:
        return {"status": "pending" if as_of < deadline else "missing_publication"}

    raw, available = publication
    record = json.loads(raw)
    recorded_checkpoint = saved_checkpoint(record, H1_ENTRY)
    decision = validate_decision(record, session, cutoff, recorded_checkpoint, available, deadline)
    when = record["evidence_checked_at_utc"]
    checked_at = stamp(when) if when is not None else None
    if checked_at is not None and not (
        cutoff <= checked_at < deadline and checked_at <= decision.available_at
    ):
        raise ValueError("Shadow evidence was checked outside its decision window")
    evidence = {"status": "pending"}
    if checked_at is not None:
        evidence = read_prefix(root, session, checked_at, recorded_checkpoint)
    if evidence["status"] == "pending":
        if decision.available_at < deadline:
            raise ValueError("Unavailable decision was recorded before the reader deadline")
        evidence = {"status": "unavailable"}
    expected = decision_record(
        session,
        cutoff,
        evidence,
        decision.available_at,
        recorded_checkpoint,
        checked_at,
        code_version=decision.code_version,
        deadline=deadline,
    )
    if record != expected:
        raise ValueError("Saved shadow decision disagrees with its source at the reader clock")
    confirmation = available
    timing = {}
    if recorded_checkpoint.scope in H1_DEADLINE_SCOPES:
        confirmation = confirmed_publication(path, raw, available, as_of)
        timing = {
            "decision_deadline_utc": deadline.isoformat(),
            "decision_recorded_at_utc": decision.available_at.isoformat(),
            "publication_confirmed_at_utc": confirmation.isoformat() if confirmation else None,
            "deadline_status": deadline_status(decision.available_at, confirmation, deadline),
        }
    return {
        "status": "reproduced",
        "decision_id": decision.decision_id,
        "decision_sha256": sha256(raw).hexdigest(),
        "no_trade_reason": decision.no_trade_reason,
        "evidence_status": evidence["status"],
        "evidence_checked_at_utc": when,
        "cutoff_receipt_sha256": evidence.get("receipt_sha256"),
        "published_at_utc": available.isoformat(),
        "published_by_deadline": confirmation is not None and confirmation <= deadline,
        **timing,
        **(
            {"market_readiness": expected["market_readiness"]}
            if "market_readiness" in expected
            else {}
        ),
    }


def missing_checkpoint_manifest(archive, session, opening, capture_deadline, as_of):
    try:
        raw = safe_read(checked(archive / "manifest.json"))
        manifest = json.loads(raw)
        finished = stamp(manifest["finished_at"])
        if finished > as_of:
            return {"status": "capture_manifest_unavailable"}
        start = json.loads(safe_read(checked(archive / CAPTURE_START_FILE)))
        started = stamp(start["started_at"])
        if (
            manifest["feed"] != FEED
            or manifest["provider"] != URL
            or manifest["session_date_et"] != session.isoformat()
            or stamp(manifest["first_minute_utc"]) != opening
            or stamp(manifest["deadline_utc"]) != capture_deadline
            or stamp(manifest["started_at"]) != started
            or started > finished
        ):
            raise ValueError("Capture manifest disagrees with the scheduled H1 source")
        digests = ("h1_entry_cutoff_sha256", "h1_entry_publication_sha256")
        error = manifest.get("h1_entry_publication_error")
        if error is not None and (not isinstance(error, str) or not error):
            raise ValueError("Invalid H1 publication error in the capture manifest")
        if any(manifest.get(key) is not None for key in digests):
            result = {"status": "manifest_claims_publication"}
        elif error is not None:
            result = {"status": "publisher_failed", "publication_error": error}
        else:
            result = {"status": "checkpoint_not_published"}
        return {
            **result,
            "capture_finished_at_utc": finished.isoformat(),
            "manifest_sha256": sha256(raw).hexdigest(),
        }
    except FileNotFoundError:
        return {"status": "capture_manifest_unavailable"}
    except UNREADABLE as error:
        return {"status": "capture_manifest_invalid", "reason": str(error)}


def reconcile_h1(root, session, as_of, *, legacy=False):
    opening, deadline = opening_bounds(session, minutes=H1_ENTRY.input_minutes)
    _, capture_deadline = opening_bounds(session, minutes=H1_ENTRY.capture_minutes)
    cutoff = opening + H1_ENTRY.input_minutes * MINUTE
    candidates = []
    try:
        capture = verify_entry_after_capture(root, session, as_of)
        if capture["status"] == "pending" and as_of >= capture_deadline:
            candidates = capture_candidates(root, session, opening, as_of, H1_ENTRY)
            capture = {"status": "missing_cutoff_receipt" if candidates else "missing_capture"}
    except UNREADABLE as error:
        capture = {"status": "invalid", "reason": str(error)}
    try:
        decision = reconcile_decision(root, session, cutoff, deadline, as_of)
    except UNREADABLE as error:
        decision = {"status": "invalid", "reason": str(error)}

    archive_verified = capture.get("archive_verification") == "verified"
    capture_problem = capture["status"] == "invalid" or (
        as_of >= capture_deadline and not archive_verified
    )
    awaiting_confirmation = decision.get("published_by_deadline") is False
    if (
        capture_problem
        or decision["status"] in {"invalid", "missing_publication"}
        or (awaiting_confirmation and as_of >= deadline)
    ):
        status = "requires_review"
    elif decision["status"] == "pending" or awaiting_confirmation:
        status = "pending"
    elif decision["evidence_status"] != "verified":
        status = "abstention_reproduced"
    elif not archive_verified:
        status = "pending"
    elif capture["receipt_sha256"] == decision["cutoff_receipt_sha256"]:
        status = "reproduced"
    else:
        status = "requires_review"
    handoff = {}
    if not legacy:
        source = {"status": capture["status"]}
        if capture["status"] == "verified":
            available = stamp(capture["checkpoint_available_at_utc"])
            if available >= deadline:
                status = "requires_review"
            source = {
                "status": "checkpoint_available" if available < deadline else "checkpoint_late",
                "checkpoint_observed_at_utc": capture["observed_at_utc"],
                "checkpoint_available_at_utc": available.isoformat(),
            }
        elif len(candidates) == 1:
            source = missing_checkpoint_manifest(
                candidates[0], session, opening, capture_deadline, as_of
            )
        handoff = {
            "handoff": {
                **source,
                "decision_deadline_utc": deadline.isoformat(),
                "reader_checked_at_utc": decision.get("evidence_checked_at_utc"),
            }
        }
    return {
        "scope": H1_LEGACY_AUDIT_SCOPE if legacy else H1_AUDIT_SCOPE,
        "session_date_et": session.isoformat(),
        "as_of_utc": as_of.isoformat(),
        "status": status,
        "capture": capture,
        "decision": decision,
        **handoff,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("inspect", "run-due", "verify-h1-archive", "reconcile-h1"))
    parser.add_argument("--checkpoint", choices=("opening", "h1-entry"), default="opening")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode == "run-due" or args.as_of > now):
        parser.error("Only read-only modes accept a past or present cutoff")
    if args.retain and (args.mode != "reconcile-h1" or args.as_of is not None):
        parser.error("Only a current H1 reconciliation can be retained")
    try:
        root = _check(args.root, collection=True)
        checkpoint = H1_ENTRY if args.checkpoint == "h1-entry" else OPENING
        if args.mode == "run-due":
            result = run_due(root, args.session, checkpoint)
        elif args.mode == "verify-h1-archive":
            result = verify_entry_after_capture(root, args.session, args.as_of or now)
        elif args.mode == "reconcile-h1":
            result = reconcile_h1(root, args.session, args.as_of or now)
            if args.retain:
                path = checked(
                    root
                    / H1_ENTRY.archive
                    / args.session.isoformat()
                    / "reconciliation"
                    / f"{now:%Y%m%dT%H%M%S%fZ}.json"
                )
                publish_timed_report(path, result)
        else:
            result = read_prefix(root, args.session, args.as_of or now, checkpoint)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))
    if args.mode == "run-due" and (
        result.get("status") == "decision_window_missed"
        or result.get("deadline_status", "on_time") != "on_time"
    ):
        return 3
    return 3 if args.mode == "reconcile-h1" and result["status"] == "requires_review" else 0


if __name__ == "__main__":
    raise SystemExit(main())
