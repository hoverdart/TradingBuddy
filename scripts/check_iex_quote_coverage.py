"""Archive and check fixed-clock IEX quote coverage for bar-eligible training dates."""

import argparse
from collections import Counter
from pathlib import Path

import numpy as np
import pandas as pd
from check_iex_training_coverage import IEX_ARCHIVE, MINUTE
from collect_forward_quotes import WINDOWS
from evaluate_forward_quote_benchmark import DELAYS
from rebuild_huber_fit import FIRST_SESSION, LAST_SESSION, REPO, bound_json, training_path

from tradingbuddy.data.alpaca import Credentials, FetchError, HistoricalClient, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import SnapshotReuse, read_snapshot
from tradingbuddy.data.snapshots import verify_snapshot
from tradingbuddy.research.registration import publish

BAR_COVERAGE_SHA256 = "b729a255cd07fcb4b536eca49fcd239f1fd837d95445192c96241d139798d847"
ROLES = ("entry", "exit")
FIELDS = ["bid", "ask", "bid_size", "ask_size"]
MAX_WAIT = pd.Timedelta(milliseconds=750)


def quote_coverage(frame, mark, end):
    ticks = frame.loc[
        frame.event_time.ge(mark) & frame.event_time.lt(end), ["event_time", *FIELDS]
    ].drop_duplicates()
    ticks = ticks.sort_values("event_time")
    valid = (
        np.isfinite(ticks[FIELDS]).all(axis=1)
        & ticks.bid.gt(0)
        & ticks.ask.ge(ticks.bid)
        & ticks.bid_size.gt(0)
        & ticks.ask_size.gt(0)
    )
    ambiguous = ticks.event_time.duplicated(keep=False)
    results = {}
    for delay in DELAYS:
        target = mark + pd.Timedelta(milliseconds=delay)
        position = ticks.event_time.searchsorted(target)
        if position == len(ticks):
            results[str(delay)] = {"status": "no_observation"}
            continue
        observed = ticks.event_time.iloc[position]
        if observed - target > MAX_WAIT:
            status = "outside_wait"
        elif ambiguous.iloc[position]:
            status = "ambiguous_timestamp"
        elif not valid.iloc[position]:
            status = "unusable_quote"
        else:
            status = "present"
        results[str(delay)] = {"status": status, "first_event_time_utc": observed.isoformat()}
    return results


def inspect_window(store, mark, end, role, client):
    params = {
        "symbols": "XLF",
        "feed": "iex",
        "start": mark.isoformat(),
        "end": end.isoformat(),
        "sort": "asc",
        "limit": 10000,
    }
    roles = [f"iex_{role}"]
    key = store.key("quotes", params, roles)
    if key not in store.index:
        if client is None:
            raise ValueError(f"Missing {role} quote window at {mark.isoformat()}. Use --fetch")
        store.get(client, "quotes", params, roles=roles)
    snapshot = training_path(store.index[key])
    if snapshot.parent != store.root:
        raise ValueError("IEX snapshot is outside the quote archive")
    training_path(snapshot / "manifest.json")
    manifest = verify_snapshot(snapshot)
    if (
        manifest["kind"] != "quotes"
        or manifest["feed"] != "iex"
        or manifest["symbol"] != "XLF"
        or manifest["request_parameters"] != params
        or manifest["roles"] != roles
    ):
        raise ValueError(f"Incorrect quote provenance at {snapshot.name}")
    frame = read_snapshot(snapshot)
    if not (frame.symbol.eq("XLF") & frame.feed.eq("iex")).all():
        raise ValueError(f"Mixed quote series at {snapshot.name}")
    return {
        "snapshot": str(snapshot.relative_to(REPO)),
        "checksum": manifest["checksum"],
        "record_count": manifest["record_count"],
        "coverage": quote_coverage(frame, mark, end),
    }


def check(root: Path, client):
    bar_coverage = bound_json(root / "coverage.json", BAR_COVERAGE_SHA256)
    dates = bar_coverage["feeds"]["iex"]["eligible_dates_for_both_symbols"]
    calendar = schedule(FIRST_SESSION, LAST_SESSION)
    full = calendar[calendar.close - calendar.open == 390 * MINUTE]
    sessions = {session.date().isoformat(): timing for session, timing in full.iterrows()}
    if dates != sorted(set(dates)) or not set(dates) <= sessions.keys():
        raise ValueError("Unexpected IEX bar-eligible calendar")
    archive = training_path(root / "quotes")
    archive.mkdir(exist_ok=True)
    store = SnapshotReuse(archive, resume=True)
    rows, outcomes = {}, {str(delay): {role: Counter() for role in ROLES} for delay in DELAYS}
    for day in dates:
        row = {}
        for role in ROLES:
            offset, window = WINDOWS[role]
            mark = sessions[day].open + offset
            row[role] = inspect_window(store, mark, mark + window, role, client)
            for delay, observation in row[role]["coverage"].items():
                outcomes[delay][role][observation["status"]] += 1
        rows[day] = row
    pairs = {
        delay: [
            day
            for day, row in rows.items()
            if all(row[role]["coverage"][delay]["status"] == "present" for role in ROLES)
        ]
        for delay in outcomes
    }
    destination = root / "quote-coverage.json"
    publish(
        destination,
        {
            "feed": "iex",
            "symbol": "XLF",
            "bar_coverage_sha256": BAR_COVERAGE_SHA256,
            "maximum_wait_after_delay_ms": int(MAX_WAIT / pd.Timedelta(milliseconds=1)),
            "quote_windows_verified": len(rows) * len(ROLES),
            "quote_windows_empty": sum(
                endpoint["record_count"] == 0 for row in rows.values() for endpoint in row.values()
            ),
            "outcomes": outcomes,
            "pairs": pairs,
            "sessions": rows,
        },
    )
    for delay, days in pairs.items():
        print(f"{delay} ms: {len(days)}/{len(dates)} sessions have eligible IEX quote pairs")
    print(f"Quote coverage receipt: {destination.relative_to(REPO)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect missing IEX quote windows")
    args = parser.parse_args()
    try:
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        check(training_path(REPO / IEX_ARCHIVE), client)
    except (FetchError, MissingCredentials, OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
