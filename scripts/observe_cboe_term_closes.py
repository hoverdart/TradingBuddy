"""Capture and audit locally available prior-session VIX9D and VIX close pairs."""

import argparse
import json
from datetime import UTC, date, datetime, time, timedelta
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, stamp, verify_response
from vix_source import CBOE, CBOE_VIX9D, cboe_closes

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/cboe-term-close-observations-v1")
SOURCES = {"VIX9D": CBOE_VIX9D, "VIX": CBOE}
EASTERN = ZoneInfo("America/New_York")
OPENING_CUTOFF = time(10)
# Use the regular-session end in Cboe's DataShop VIX notice, including on shortened dates.
DAILY_CLOSE_CHECK_FROM = time(16, 16)


def session_window(day):
    calendar = schedule(str(day - timedelta(days=14)), str(day))
    if len(calendar) < 2 or calendar.index[-1].date() != day:
        raise ValueError("Expected an exchange session with an immediately preceding session")
    prior = calendar.index[-2].date()
    start = datetime.combine(prior, DAILY_CLOSE_CHECK_FROM, EASTERN).astimezone(UTC)
    cutoff = datetime.combine(day, OPENING_CUTOFF, EASTERN).astimezone(UTC)
    return prior, start, cutoff


def capture(folder, prior, eligible_from):
    if now_utc() < eligible_from:
        raise ValueError("The prior session's close check has not begun")
    attempt = uuid4().hex
    responses = {symbol: request(url) for symbol, url in SOURCES.items()}
    path = checked_path(folder / f"{attempt}.responses.json")
    publish(path, {"prior_session_et": prior.isoformat(), "responses": responses})
    committed = now_utc()
    marker = {
        "available_at_utc": committed.isoformat(),
        "responses_sha256": sha256(path.read_bytes()).hexdigest(),
    }
    publish(checked_path(folder / f"{attempt}.committed.json"), marker)
    return marker


def read_attempt(path, manifest, available, prior, eligible_from):
    path = checked_path(
        path.with_name(path.name.removesuffix(".committed.json") + ".responses.json")
    )
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != manifest["responses_sha256"]:
        raise ValueError("Paired Cboe response archive checksum mismatch")
    attempt = json.loads(raw)
    if attempt["prior_session_et"] != prior.isoformat() or set(attempt["responses"]) != set(
        SOURCES
    ):
        raise ValueError("Paired Cboe response archive has the wrong date or sources")

    closes, errors = {}, {}
    for symbol, url in SOURCES.items():
        response = attempt["responses"][symbol]
        body, received = verify_response(response, url, available)
        requested = stamp(response["requested_at_utc"])
        if body is None or requested < eligible_from:
            raise ValueError("Cboe response falls outside its local close-observation window")
        if response["http_status"] != 200 or response["error"] is not None:
            errors[symbol] = response["error"] or f"HTTP {response['http_status']}"
            continue
        try:
            level = cboe_closes(body, prior, prior).get(prior)
        except (InvalidOperation, KeyError, TypeError, ValueError) as error:
            errors[symbol] = str(error)
            continue
        closes[symbol] = {
            "has_required_close": level is not None,
            "received_at_utc": received.isoformat(),
            "available_at_utc": available.isoformat(),
            "source_body_sha256": response["body_sha256"],
            "responses_sha256": manifest["responses_sha256"],
        }
    return closes, errors


def covered(closes):
    return all(closes.get(symbol, {}).get("has_required_close", False) for symbol in SOURCES)


def audit(folder, day, as_of):
    prior, eligible_from, cutoff = session_window(day)
    markers = []
    for path in folder.glob("*.committed.json"):
        marker = json.loads(checked_path(path).read_bytes())
        available = stamp(marker["available_at_utc"])
        if available <= as_of:
            markers.append((available, path, marker))

    latest = {}
    by_cutoff = {}
    first_late_pair = None
    failed = []
    previous = None
    for available, path, marker in sorted(markers, key=lambda item: item[0]):
        if available == previous:
            raise ValueError("Ambiguous order of Cboe archive commits")
        previous = available
        closes, errors = read_attempt(path, marker, available, prior, eligible_from)
        latest.update(closes)
        if available <= cutoff:
            by_cutoff.update(closes)
        elif not covered(by_cutoff) and first_late_pair is None and covered(latest):
            first_late_pair = available
        if errors:
            failed.append({"available_at_utc": available.isoformat(), "errors": errors})

    ready = covered(by_cutoff)
    return {
        "scope": "observed_cboe_prior_session_term_close_pair_coverage",
        "opening_session_et": day.isoformat(),
        "prior_session_et": prior.isoformat(),
        "eligible_request_from_utc": eligible_from.isoformat(),
        "as_of_utc": as_of.isoformat(),
        "opening_cutoff_utc": cutoff.isoformat(),
        "cutoff_elapsed": as_of >= cutoff,
        "attempts_visible": len(markers),
        "inputs_visible_by_cutoff": by_cutoff,
        "pair_available_by_cutoff": ready,
        "pair_available_at_utc": max(item["available_at_utc"] for item in by_cutoff.values())
        if ready
        else None,
        "first_late_pair_at_utc": first_late_pair.isoformat() if first_late_pair else None,
        "latest_inputs_as_of": latest,
        "failed_sources": failed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("capture", "audit"))
    parser.add_argument("--session", type=date.fromisoformat, required=True, help="Opening date ET")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp, help="UTC observation clock for an offline audit")
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode == "capture" or args.as_of > now):
        parser.error("--as-of applies only to current or earlier audit cutoffs")
    captured_at = None
    try:
        root = _check(args.root, collection=True)
        folder = checked_path(root / ARCHIVE / args.session.isoformat())
        if args.mode == "capture":
            prior, eligible_from, _ = session_window(args.session)
            captured_at = capture(folder, prior, eligible_from)["available_at_utc"]
        report = audit(folder, args.session, args.as_of or now_utc())
    except (OSError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return int(any(row["available_at_utc"] == captured_at for row in report["failed_sources"]))


if __name__ == "__main__":
    raise SystemExit(main())
