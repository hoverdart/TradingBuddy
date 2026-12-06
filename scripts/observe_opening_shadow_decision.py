"""Record a durable observation-only decision from the live IEX cutoff prefix."""

import argparse
import json
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from pathlib import Path
from time import sleep

from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, marker_for, publish_timed_report, read_timed_report
from probe_alpaca_stream import (
    CAPTURE_START_FILE,
    FEED,
    H1_ENTRY_CUTOFF_FILE,
    H1_ENTRY_MINUTES,
    LIVE_CUTOFF_FILE,
    MINUTE,
    MODEL_MINUTES,
    RESEARCH_MINUTES,
    URL,
    opening_archive,
    opening_bounds,
)
from public_http_receipt import now_utc, stamp
from verify_alpaca_stream import safe_read, verify_frame_commits, verify_live_cutoff

from buddycore.contracts import Decision
from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import write_json

ARCHIVE = Path("data/quarantine/iex-opening-shadow-decisions-v1")
SCOPE = "iex_opening_shadow_decision_v1"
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
    "iex_h1_entry_shadow_decision_v1",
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
            cutoff_minutes=checkpoint.input_minutes,
            receipt_name=checkpoint.receipt,
        )
        return {**result, **timing, "capture": archive.name}
    except FileNotFoundError:
        return {"status": "pending"}
    except UNREADABLE as error:
        return {"status": "invalid", "reason": str(error)}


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
    return {
        **evidence,
        "archive_verification": "verified",
        "manifest_sha256": sha256(metadata).hexdigest(),
    }


def decision_record(session, cutoff, evidence, recorded, checkpoint):
    if evidence["status"] == "verified":
        reason = (
            "observation_only" if evidence["complete_initial_grid"] else "opening_bars_unavailable"
        )
        fingerprint = evidence["frames_prefix_sha256"]
    else:
        reason = f"opening_cutoff_{evidence['status']}"
        fingerprint = sha256(b"").hexdigest()
    identifier = f"{checkpoint.decision_prefix}:{session.isoformat()}"
    decision = Decision(
        event_time=cutoff,
        available_at=recorded,
        session_date=session,
        decision_id=identifier,
        as_of=cutoff,
        run_id=identifier,
        strategy_version="observation-only",
        code_version=sha256(Path(__file__).read_bytes()).hexdigest(),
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
        "visible_data_hash_basis": "committed_frame_prefix_sha256",
        "decision": decision.model_dump(mode="json"),
        "evidence": evidence,
    }


def persist(path, session, cutoff, candidate, checkpoint):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if candidate is not None:
        try:
            write_json(path, candidate)
        except FileExistsError:
            pass
    raw = json.loads(safe_read(path))
    decision = Decision.model_validate(raw["decision"])
    identifier = f"{checkpoint.decision_prefix}:{session.isoformat()}"
    if (
        raw["scope"] != checkpoint.scope
        or raw["feed"] != FEED
        or decision.decision_id != identifier
        or decision.config_version != checkpoint.scope
        or decision.strategy_version != "observation-only"
        or decision.session_date != session
        or decision.as_of != cutoff
        or decision.event_time != cutoff
        or decision.visible_data_cutoff != cutoff
        or decision.available_at > now_utc()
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
    publish_timed_report(path, raw)
    _, available = read_timed_report(path, now_utc())
    if available < decision.available_at:
        raise ValueError("Shadow publication precedes the recorded decision")
    return {**raw, "published_at_utc": available.isoformat()}


def run_due(root, session, checkpoint=OPENING):
    opening, deadline = opening_bounds(session, minutes=checkpoint.input_minutes)
    cutoff = opening + checkpoint.input_minutes * MINUTE
    path = checked(root / checkpoint.archive / session.isoformat() / "decision.json")
    if path.is_file():
        return persist(path, session, cutoff, None, checkpoint)
    if not cutoff <= now_utc() < deadline:
        return {"status": "outside_decision_window"}
    while (clock := now_utc()) < deadline:
        evidence = read_prefix(root, session, clock, checkpoint)
        if evidence["status"] != "pending":
            break
        sleep(0.05)
    else:
        evidence = {"status": "unavailable"}
    candidate = decision_record(session, cutoff, evidence, now_utc(), checkpoint)
    return persist(path, session, cutoff, candidate, checkpoint)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("inspect", "run-due", "verify-h1-archive"))
    parser.add_argument("--checkpoint", choices=("opening", "h1-entry"), default="opening")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode == "run-due" or args.as_of > now):
        parser.error("Only read-only modes accept a past or present cutoff")
    try:
        root = _check(args.root, collection=True)
        checkpoint = H1_ENTRY if args.checkpoint == "h1-entry" else OPENING
        if args.mode == "run-due":
            result = run_due(root, args.session, checkpoint)
        elif args.mode == "verify-h1-archive":
            result = verify_entry_after_capture(root, args.session, args.as_of or now)
        else:
            result = read_prefix(root, args.session, args.as_of or now, checkpoint)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
