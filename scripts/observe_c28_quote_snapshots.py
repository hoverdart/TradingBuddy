"""Retain sparse IWM and SPY IEX REST receipts around the verified C28 release."""

import argparse
import json
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from tempfile import mkdtemp
from time import sleep
from urllib.parse import urlencode

import audit_bfs_vintages as bfs
import observe_bfs_release as publisher
from audit_c28_historical_window import SYMBOLS
from observe_employment_entry_quotes import quote_observation
from observe_xlf_equity_quotes import unique_object
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from probe_iex_quote_freshness import URL as LATEST_QUOTES
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/c28-release-iex-quote-snapshots-v1")
PARAMETERS = {"symbols": ",".join(SYMBOLS), "feed": "iex"}
URL = f"{LATEST_QUOTES}?{urlencode(PARAMETERS)}"
WINDOW = timedelta(seconds=5)
OFFSETS = (-10, 5, 30, 60, 120, 170)


def plan(publisher_plan):
    release = stamp(publisher_plan["scheduled_at_utc"])
    day = publisher_plan["release_date_et"]
    market = schedule(day, day)
    final_publisher_deadline = max(
        stamp(slot["receipt_deadline_utc"]) for slot in publisher_plan["slots"].values()
    )
    slots = {f"{offset:+d}s": release + timedelta(seconds=offset) for offset in OFFSETS}
    slots["after-final-publisher-window"] = final_publisher_deadline + WINDOW
    launch = release - timedelta(minutes=1)
    if not any(
        row.open < launch and max(slots.values()) + WINDOW < row.close
        for row in market.itertuples()
    ):
        raise ValueError("C28 quote snapshots require a regular equity session around release")
    (session,) = market.itertuples()
    return {
        "scope": "c28_scheduled_iex_rest_quote_snapshots_v1",
        "schedule_report_sha256": publisher_plan["schedule_report_sha256"],
        "session_date_et": day,
        "scheduled_release_at_utc": release.isoformat(),
        "market_open_at_utc": session.open.isoformat(),
        "market_close_at_utc": session.close.isoformat(),
        "launch_at_utc": launch.isoformat(),
        "request": PARAMETERS,
        "slots": {
            name: {
                "request_open_utc": start.isoformat(),
                "receipt_deadline_utc": (start + WINDOW).isoformat(),
            }
            for name, start in slots.items()
        },
    }


def summarize(record, binding, slot=None):
    received = stamp(record["received_at_utc"])
    raw, _ = verify_response(record, URL, received)
    requested = stamp(record["requested_at_utc"])
    status, quotes = "source_unavailable", {}
    if record["http_status"] == 200 and record["error"] is None:
        quotes = json.loads(raw, parse_float=Decimal, object_pairs_hook=unique_object)["quotes"]
        if not isinstance(quotes, dict) or set(quotes) - set(SYMBOLS):
            raise ValueError("Unexpected symbol in the C28 IEX quote batch")
        status = "transport_ok" if slot is None else "observed"
    market_open = stamp(binding["market_open_at_utc"])
    market_close = stamp(binding["market_close_at_utc"])
    release = stamp(binding["scheduled_release_at_utc"])
    symbols = {}
    for symbol in SYMBOLS:
        row = quotes.get(symbol)
        quote = quote_observation(
            row, received, received, session_open=market_open if slot else None
        )
        if "age_ms_at_cutoff" in quote:
            quote["age_ms_at_receipt"] = quote.pop("age_ms_at_cutoff")
        if quote["status"] == "two_sided" and (row.get("bx"), row.get("ax")) != ("V", "V"):
            quote["status"] = "unexpected_venue"
        if slot is not None and "event_at_utc" in quote:
            event = stamp(quote["event_at_utc"])
            if event >= market_close:
                quote["status"] = "after_regular_close"
            quote["event_relative_to_release"] = "before" if event < release else "at_or_after"
        symbols[symbol] = quote
    if slot is not None and not (
        stamp(slot["request_open_utc"]) <= requested < stamp(slot["receipt_deadline_utc"])
        and received <= stamp(slot["receipt_deadline_utc"])
    ):
        status = "outside_receipt_window"
    return {
        "status": status,
        "feed": "iex",
        "scope": "transport_preflight" if slot is None else "scheduled_snapshot",
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": record["http_status"],
        "transport_error": record["error"],
        "body_sha256": record["body_sha256"],
        "symbols": symbols,
    }


def capture(folder, binding, credentials):
    publish(checked(folder / "plan.json"), binding)
    receipt = request(
        URL,
        headers={
            "APCA-API-KEY-ID": credentials.key,
            "APCA-API-SECRET-KEY": credentials.secret,
            "Cache-Control": "no-cache",
            "Accept-Encoding": "identity",
        },
    )
    publish(checked(folder / "receipt.json"), receipt)


def reconstruct(folder, binding, slot=None):
    if json.loads(checked(folder / "plan.json").read_bytes()) != binding:
        raise ValueError("C28 REST quote receipt uses a different observation plan")
    raw = checked(folder / "receipt.json").read_bytes()
    return {**summarize(json.loads(raw), binding, slot), "receipt_sha256": sha256(raw).hexdigest()}


def complete(folder, binding, slot=None):
    if (folder / "receipt.json").is_file() and read_timed_report(
        checked(folder / "observation.json"), now_utc()
    ) is None:
        report = reconstruct(folder, binding, slot)
        if stamp(report["received_at_utc"]) > now_utc():
            raise ValueError("C28 quote observation cannot publish before its receipt")
        publish_timed_report(checked(folder / "observation.json"), report)


def read(folder, binding, cutoff, slot=None):
    publication = read_timed_report(checked(folder / "observation.json"), cutoff)
    if publication is None:
        status = (
            "pending" if slot and cutoff <= stamp(slot["receipt_deadline_utc"]) else "not_observed"
        )
        return {"status": status}
    raw, available = publication
    report = json.loads(raw)
    if report != reconstruct(folder, binding, slot) or stamp(report["received_at_utc"]) > available:
        raise ValueError("C28 quote report disagrees with its original receipt")
    return {
        **report,
        "archive": folder.name,
        "report_sha256": sha256(raw).hexdigest(),
        "available_at_utc": available.isoformat(),
        **(
            {"published_by_deadline": available <= stamp(slot["receipt_deadline_utc"])}
            if slot
            else {}
        ),
    }


def run_due(folder, binding, clock):
    launch = stamp(binding["launch_at_utc"])
    last = max(stamp(slot["receipt_deadline_utc"]) for slot in binding["slots"].values())
    may_collect = launch <= clock < last
    credentials = None
    started = []
    for name, slot in binding["slots"].items():
        opened, deadline = (
            stamp(slot[key]) for key in ("request_open_utc", "receipt_deadline_utc")
        )
        attempt = checked(folder / name)
        if not attempt.exists() and may_collect and now_utc() < deadline:
            while (remaining := (opened - now_utc()).total_seconds()) > 0:
                sleep(min(remaining, 30))
            if opened <= now_utc() < deadline:
                if credentials is None:
                    credentials = Credentials.from_environment()
                try:
                    attempt.mkdir(mode=0o700, parents=True)
                except FileExistsError:
                    pass
                else:
                    if opened <= now_utc() < deadline:
                        capture(attempt, binding, credentials)
                        started.append(name)
        if attempt.exists():
            complete(attempt, binding, slot)
    return started


def replay_snapshots(folder, binding, cutoff):
    snapshots = {}
    for name, slot in binding["slots"].items():
        row = {"status": "pending"}
        if stamp(slot["request_open_utc"]) <= cutoff:
            row = read(checked(folder / name), binding, cutoff, slot)
        snapshots[name] = row
    return snapshots


def readout(folder, binding, cutoff, census):
    first = census["first_verified"]
    publisher_available = stamp(first["available_at_utc"]) if first is not None else None
    snapshots = replay_snapshots(folder, binding, cutoff)
    for row in snapshots.values():
        if "available_at_utc" in row:
            row.update(
                census_verified_by_quote_receipt=(
                    publisher_available is not None
                    and publisher_available <= stamp(row["received_at_utc"])
                ),
                census_verified_by_snapshot_publication=(
                    publisher_available is not None
                    and publisher_available <= stamp(row["available_at_utc"])
                ),
            )
    return {
        **binding,
        "as_of_utc": cutoff.isoformat(),
        "first_verified_census_available_at_utc": first["available_at_utc"] if first else None,
        "snapshots": snapshots,
    }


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
    if args.as_of is not None and (args.mode in {"preflight", "run-due"} or args.as_of > clock):
        parser.error("Only read-only modes accept a past cutoff")
    if (args.control_archive is not None) != (args.mode == "verify-preflight"):
        parser.error("--control-archive is required for verify-preflight only")
    cutoff = args.as_of or clock
    try:
        root = _check(args.root, collection=True)
        source = bfs.verify(bfs.attempt(checked(root / bfs.ARCHIVE), args.source_archive), cutoff)
        publisher_plan, publisher_slots = publisher.plan(source)
        binding = plan(publisher_plan)
        archive = checked(root / ARCHIVE)
        if args.mode == "plan":
            report = binding
        elif args.mode == "preflight":
            parent = checked(archive / "preflight")
            parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            control = Path(mkdtemp(dir=parent))
            capture(control, binding, Credentials.from_environment())
            complete(control, binding)
            report = read(control, binding, now_utc())
        elif args.mode == "verify-preflight":
            report = read(bfs.attempt(archive, args.control_archive), binding, cutoff)
        else:
            day = binding["session_date_et"]
            folder = checked(archive / "scheduled" / day)
            captures = run_due(folder, binding, now_utc()) if args.mode == "run-due" else []
            if args.mode == "run-due":
                cutoff = now_utc()
            census_folder = checked(root / publisher.ARCHIVE / "scheduled" / day)
            census = publisher.readout(census_folder, publisher_plan, publisher_slots, cutoff)
            report = {**readout(folder, binding, cutoff, census), "started_slots": captures}
    except (*bfs.UNREADABLE, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return int(
        args.mode in {"preflight", "verify-preflight"} and report["status"] != "transport_ok"
    )


if __name__ == "__main__":
    raise SystemExit(main())
