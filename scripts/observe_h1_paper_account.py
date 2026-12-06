"""Retain a read-only paper account observation for the H1 evidence cutoff."""

import argparse
import json
from datetime import date
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path

import requests
from check_forward_coverage import DEFAULT_ROOT
from check_paper_account_readiness import BASE, read_paper_account
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from probe_alpaca_stream import H1_ENTRY_MINUTES, MINUTE, opening_bounds
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.alpaca import MissingCredentials

SESSION = date(2026, 12, 11)
SCOPE = "h1_read_only_paper_account_observation_v1"
ARCHIVE = Path("data/quarantine/h1-paper-account-observation-v1")
UNREADABLE = (OSError, ValueError, KeyError, TypeError, InvalidOperation, requests.RequestException)


def observation_window(session):
    opened, _ = opening_bounds(session, minutes=H1_ENTRY_MINUTES)
    cutoff = opened + H1_ENTRY_MINUTES * MINUTE
    return cutoff - MINUTE, cutoff


def record_path(root, session):
    return checked(root / ARCHIVE / session.isoformat() / "paper-account.json")


def record(root, session, *, clock=now_utc, read=read_paper_account):
    start, cutoff = observation_window(session)
    now = clock()
    path = record_path(root, session)
    if read_timed_report(path, now) is not None:
        return view(root, session, now)
    if path.is_file():
        publish_timed_report(path, json.loads(path.read_bytes()))
        return view(root, session, clock())
    if not start <= now < cutoff:
        return {"scope": SCOPE, "status": "outside_observation_window"}
    payload = {
        "scope": SCOPE,
        "session_date_et": session.isoformat(),
        "collector_started_at_utc": now.isoformat(),
    }
    try:
        payload["paper_account"] = read()
    except (*UNREADABLE, MissingCredentials) as error:
        payload["read_failed"] = type(error).__name__
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    publish_timed_report(path, payload)
    return view(root, session, clock())


def view(root, session, as_of):
    start, cutoff = observation_window(session)
    result = {
        "scope": SCOPE,
        "session_date_et": session.isoformat(),
        "cutoff_utc": cutoff.isoformat(),
        "cash_account_eligibility": "unverified",
    }
    available = read_timed_report(record_path(root, session), as_of)
    if available is None:
        return {**result, "status": "pending" if as_of < cutoff else "not_observed"}
    raw, published = available
    payload = json.loads(raw)
    started = stamp(payload["collector_started_at_utc"])
    if (
        payload["scope"] != SCOPE
        or payload["session_date_et"] != session.isoformat()
        or not start <= started < cutoff
        or started > published
    ):
        raise ValueError("Paper receipt disagrees with its H1 observation window")
    result.update(
        receipt_sha256=sha256(raw).hexdigest(),
        published_at_utc=published.isoformat(),
    )
    if published > cutoff:
        return {**result, "status": "published_after_cutoff"}
    if "read_failed" in payload:
        return {**result, "status": "read_unverified", "read_failed": payload["read_failed"]}
    paper = payload["paper_account"]
    read_started, completed = (stamp(paper[key]) for key in ("started_at_utc", "completed_at_utc"))
    if (
        paper["endpoint"] != BASE
        or paper["identity_verified_twice"] is not True
        or not started <= read_started <= completed <= published
    ):
        raise ValueError("Paper account reads do not match the observation evidence")
    return {
        **result,
        "status": "observed_by_cutoff",
        "completed_at_utc": completed.isoformat(),
        "paper_readiness_status": paper["status"],
        "paper_readiness_blockers": paper["blockers"],
        "regular_session_open": paper["market_clock"]["regular_session_open"],
        "settled_cash_evidence": paper["settled_cash_evidence"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("record", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--session", type=date.fromisoformat, default=SESSION, choices=(SESSION,))
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("Only status can use a past cutoff")
    try:
        root = checked(args.root.expanduser().absolute())
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        result = (
            record(root, args.session)
            if args.mode == "record"
            else view(root, args.session, args.as_of or now)
        )
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return (
        3
        if result["status"] in {"not_observed", "read_unverified", "published_after_cutoff"}
        else 0
    )


if __name__ == "__main__":
    raise SystemExit(main())
