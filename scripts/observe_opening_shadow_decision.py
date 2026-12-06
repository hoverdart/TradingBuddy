"""Record a durable observation-only decision from the live IEX cutoff prefix."""

import argparse
import json
from datetime import date
from hashlib import sha256
from pathlib import Path
from time import sleep

from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from probe_alpaca_stream import (
    CAPTURE_START_FILE,
    FEED,
    LIVE_CUTOFF_FILE,
    MINUTE,
    MODEL_MINUTES,
    opening_archive,
    opening_bounds,
)
from public_http_receipt import now_utc, stamp
from verify_alpaca_stream import safe_read, verify_live_cutoff

from buddycore.contracts import Decision
from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import write_json

ARCHIVE = Path("data/quarantine/iex-opening-shadow-decisions-v1")
SCOPE = "iex_opening_shadow_decision_v1"
UNREADABLE = (KeyError, OSError, TypeError, ValueError)


def capture_candidates(root, session, opening, as_of):
    folder = checked(opening_archive(root, session, MODEL_MINUTES))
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


def read_prefix(root, session, as_of):
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    cutoff = opening + MODEL_MINUTES * MINUTE
    if as_of < cutoff:
        return {"status": "pending"}
    try:
        candidates = capture_candidates(root, session, opening, as_of)
        if len(candidates) > 1:
            return {"status": "invalid", "reason": "Multiple eligible opening captures"}
        if not candidates:
            return {"status": "pending"}
        (archive,) = candidates
        raw = safe_read(checked(archive / LIVE_CUTOFF_FILE))
        receipt = json.loads(raw)
        if stamp(receipt["observed_at_utc"]) > as_of:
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
        )
        return {**result, "capture": archive.name}
    except FileNotFoundError:
        return {"status": "pending"}
    except UNREADABLE as error:
        return {"status": "invalid", "reason": str(error)}


def decision_record(session, cutoff, evidence, recorded):
    if evidence["status"] == "verified":
        reason = (
            "observation_only" if evidence["complete_initial_grid"] else "opening_bars_unavailable"
        )
        fingerprint = evidence["frames_prefix_sha256"]
    else:
        reason = f"opening_cutoff_{evidence['status']}"
        fingerprint = sha256(b"").hexdigest()
    identifier = f"iex-opening-shadow:{session.isoformat()}"
    decision = Decision(
        event_time=cutoff,
        available_at=recorded,
        session_date=session,
        decision_id=identifier,
        as_of=cutoff,
        run_id=identifier,
        strategy_version="observation-only",
        code_version=sha256(Path(__file__).read_bytes()).hexdigest(),
        config_version=SCOPE,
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
        "scope": SCOPE,
        "feed": FEED,
        "visible_data_hash_basis": "committed_frame_prefix_sha256",
        "decision": decision.model_dump(mode="json"),
        "evidence": evidence,
    }


def persist(path, session, cutoff, candidate):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if candidate is not None:
        try:
            write_json(path, candidate)
        except FileExistsError:
            pass
    raw = json.loads(safe_read(path))
    decision = Decision.model_validate(raw["decision"])
    identifier = f"iex-opening-shadow:{session.isoformat()}"
    if (
        raw["scope"] != SCOPE
        or raw["feed"] != FEED
        or decision.decision_id != identifier
        or decision.config_version != SCOPE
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


def run_due(root, session):
    opening, deadline = opening_bounds(session, minutes=MODEL_MINUTES)
    cutoff = opening + MODEL_MINUTES * MINUTE
    path = checked(root / ARCHIVE / session.isoformat() / "decision.json")
    if path.is_file():
        return persist(path, session, cutoff, None)
    if not cutoff <= now_utc() < deadline:
        return {"status": "outside_decision_window"}
    while (clock := now_utc()) < deadline:
        evidence = read_prefix(root, session, clock)
        if evidence["status"] != "pending":
            break
        sleep(0.05)
    else:
        evidence = {"status": "unavailable"}
    return persist(path, session, cutoff, decision_record(session, cutoff, evidence, now_utc()))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("inspect", "run-due"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "inspect" or args.as_of > now):
        parser.error("Only inspect accepts a past or present cutoff")
    try:
        root = _check(args.root, collection=True)
        if args.mode == "run-due":
            result = run_due(root, args.session)
        else:
            result = read_prefix(root, args.session, args.as_of or now)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
