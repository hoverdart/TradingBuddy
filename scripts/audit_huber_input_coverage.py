"""Check the registered Huber input windows without computing strategy features."""

import argparse
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import check_forward_health as health
import pandas as pd
from audit_forward_retrieval_cutoffs import checked
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.research.registration import publish, verify_bindings

REGISTRATION = "huber-account-v1"
ARCHIVE = Path("data/quarantine/huber-input-coverage-v1")
SYMBOLS = ("XLF", "SPY")
MINUTE = timedelta(minutes=1)
OPENING_MINUTES = 30
REGULAR_MINUTES = 390
UNREADABLE = (ArithmeticError, KeyError, OSError, TypeError, ValueError)


def registered_calendar(repo):
    files = verify_bindings(repo, REGISTRATION)["files"]
    directory = Path("research/registrations") / REGISTRATION

    def registered_config(name):
        relative = directory / name
        raw = checked(repo / relative).read_bytes()
        if sha256(raw).hexdigest() != files[str(relative)]:
            raise ValueError(f"Registration changed while reading {name}")
        return json.loads(raw)

    config, sources = (registered_config(name) for name in ("config.json", "data.json"))
    if (
        config["id"] != REGISTRATION
        or config["live_enabled"] is not False
        or sources["bar_archive"] != str(health.BAR_ARCHIVE)
        or sources["symbols"] != list(SYMBOLS)
        or sources["feed"] != "sip"
        or sources["adjustment"] != "raw"
    ):
        raise ValueError("Unsupported registered forward bar sources")
    calendar = schedule(config["start"], config["end"])
    if len(calendar) != config["sessions"]:
        raise ValueError("Forward session count disagrees with the registration")
    return calendar


def bar_requirements(frame, timing):
    bars = frame.loc[frame.regular_session].sort_values("bar_end")
    expected = pd.date_range(timing.open, timing.close, freq="min", inclusive="right")
    if not pd.DatetimeIndex(bars.bar_end).equals(expected):
        raise ValueError("Verified regular-session bars disagree with the scheduled minute ends")
    usable = bars.volume.gt(0) & bars.available_at.le(bars.bar_end)
    return {
        "regular_minutes": len(bars),
        "zero_volume_minutes": int(bars.volume.eq(0).sum()),
        "late_minutes_under_bar_clock": int((~bars.available_at.le(bars.bar_end)).sum()),
        "unusable_minute_ends_utc": [end.isoformat() for end in bars.loc[~usable, "bar_end"]],
        "opening_minutes_ready": int(usable.iloc[:OPENING_MINUTES].sum()),
        "closing_minute_ready": bool(usable.iloc[-1]),
        "all_minutes_ready": bool(usable.all()),
    }


def snapshot_requirements(root, day, symbol, timing, at):
    try:
        folder = health.archive_path(root, health.BAR_ARCHIVE / day / symbol)
        selection = checked(folder / "snapshot.json")
        marker = selection.read_bytes()
        path, checksum = health.forward_bar_snapshot(root, day, symbol, marker=marker)
        manifest = checked(path / "manifest.json")
        raw = manifest.read_bytes()
        declared_manifest = json.loads(raw)
        pages = declared_manifest["pages"]
        if not pages:
            raise ValueError("No terminal page in the archived bar snapshot")
        declared = health.archive_clock(pages[-1]["retrieval_time_utc"])
        if declared > at:
            return {"status": "not_yet_retrieved"}
        params = bar_parameters(symbol, "sip", day, day)
        frame, terminal, verified = health.read_verified_forward_bar_snapshot(
            path, checksum, params, day, timing.close
        )
        if (
            terminal != declared
            or verified != declared_manifest
            or raw != manifest.read_bytes()
            or marker != selection.read_bytes()
        ):
            raise ValueError("Snapshot selection or manifest changed during verification")
        return {
            "status": "verified",
            "manifest_sha256": sha256(raw).hexdigest(),
            "selection_sha256": sha256(marker).hexdigest(),
            "terminal_page_received_at_utc": terminal.isoformat(),
            **bar_requirements(frame, timing),
        }
    except FileNotFoundError as error:
        return {"status": "missing", "reason": str(error)}
    except UNREADABLE as error:
        return {"status": "invalid", "reason": str(error)}


def audit(root, repo, at):
    calendar = registered_calendar(repo)
    due = calendar[calendar.close + 20 * MINUTE <= at]
    records = {}
    previous_day, previous = None, {}
    for index, (session, timing) in enumerate(due.iterrows()):
        day = str(session.date())
        symbols = {
            symbol: snapshot_requirements(root, day, symbol, timing, at) for symbol in SYMBOLS
        }
        role = "warmup" if index == 0 else "decision"
        if index and timing.close - timing.open != REGULAR_MINUTES * MINUTE:
            role = "short_session_context"
        row = {"role": role, "previous_session_et": previous_day, "symbols": symbols}
        if role == "decision":
            row.update(
                decision_at_utc=(timing.open + OPENING_MINUTES * MINUTE).isoformat(),
                prior_close_ready={
                    symbol: previous[symbol].get("closing_minute_ready", False)
                    for symbol in SYMBOLS
                },
            )
            row["decision_inputs_ready_under_bar_clock"] = all(
                row["prior_close_ready"][symbol]
                and symbols[symbol].get("opening_minutes_ready") == OPENING_MINUTES
                for symbol in SYMBOLS
            )
        records[day] = row
        previous_day, previous = day, symbols
    return {
        "scope": "registered_huber_forward_input_coverage_only",
        "registration": REGISTRATION,
        "as_of_utc": at.isoformat(),
        "registered_sessions": len(calendar),
        "availability_basis": "historical_bar_end_assumption",
        "original_market_receipts": "unobserved",
        "sessions": records,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=health.DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    now = now_utc()
    at = args.as_of or now
    if at > now or (args.retain and args.as_of is not None):
        parser.error("Use a past audit cutoff, or retain a check at its current observation time")
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive root")
        report = audit(root, Path(__file__).resolve().parents[1], at)
        if args.retain:
            publish(checked(root / ARCHIVE / f"{at:%Y%m%dT%H%M%S%fZ}.json"), report)
    except UNREADABLE as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
