"""Reconstruct registered IEX bar and quote coverage from its bound snapshots."""

import json
from collections import Counter
from gzip import decompress
from hashlib import sha256
from io import BytesIO

import pandas as pd
from check_iex_quote_coverage import DELAYS, MAX_WAIT, ROLES, quote_coverage
from check_iex_training_coverage import MINUTE, opening_coverage
from collect_forward_quotes import WINDOWS
from rebuild_huber_fit import SYMBOLS

from tradingbuddy.data.access import _check
from tradingbuddy.data.approved_replay import check_historical_bar_clock
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.data.snapshots import verify_snapshot
from tradingbuddy.data.validate import validate_bars


def exact_path(path):
    if _check(path, collection=True) != path:
        raise ValueError("Registered IEX inputs must use their original archive paths")
    return path


def bound_page(snapshot, name, checksums):
    raw = exact_path(snapshot / name).read_bytes()
    if sha256(raw).hexdigest() != checksums[name]:
        raise ValueError(f"IEX source page changed during audit: {snapshot.name}/{name}")
    return raw


def snapshot_frame(repo, archive, record, *, kind, request, roles):
    snapshot = exact_path(repo / record["snapshot"])
    if snapshot.parent != repo / archive:
        raise ValueError("Registered IEX snapshot is outside its original archive")
    manifest_path = exact_path(snapshot / "manifest.json")
    manifest_bytes = manifest_path.read_bytes()
    manifest = verify_snapshot(snapshot)
    expected_bounds = {name: request[name] for name in ("start", "end")}
    if (
        manifest != json.loads(manifest_bytes)
        or manifest["checksum"] != record["checksum"]
        or (manifest["kind"], manifest["symbol"], manifest["feed"], manifest["adjustment"])
        != (kind, request["symbols"], "iex", request.get("adjustment", "not_applicable"))
        or manifest["request_parameters"] != request
        or manifest["date_bounds"] != expected_bounds
        or manifest["roles"] != roles
    ):
        raise ValueError(f"IEX snapshot disagrees with the registered request: {snapshot.name}")

    raw_suffix = "json.gz" if kind == "quotes" else "json"
    checksums = manifest["checksums"]
    frames, used = [], set()
    next_token = None
    for index, page in enumerate(manifest["pages"]):
        original = f"raw/{index:06d}.{raw_suffix}"
        normalized = f"normalized/{index:06d}.parquet"
        if page["raw_file"] != original or not {original, normalized} <= checksums.keys():
            raise ValueError(f"Invalid IEX page pairing: {snapshot.name}")
        page_request = {**request, "page_token": next_token} if index else request
        if (index and not next_token) or page["request_parameters"] != page_request:
            raise ValueError(f"IEX source page disagrees with its request chain: {snapshot.name}")
        raw = bound_page(snapshot, original, checksums)
        body = decompress(raw) if kind == "quotes" else raw
        source = json.loads(body)
        next_token = source.get("next_page_token")
        vendor_rows = source[kind].get(request["symbols"]) or []
        frame = pd.read_parquet(BytesIO(bound_page(snapshot, normalized, checksums)))
        if (
            not isinstance(vendor_rows, list)
            or not len(vendor_rows) == len(frame) == page["record_count"]
            or not frame.vendor_response_hash.eq(sha256(body).hexdigest()).all()
            or not frame.retrieval_time.eq(page["retrieval_time_utc"]).all()
        ):
            raise ValueError(
                f"Normalized IEX rows disagree with their source page: {snapshot.name}"
            )
        frames.append(frame)
        used.update((original, normalized))

    if (
        next_token
        or not frames
        or used != checksums.keys()
        or manifest_path.read_bytes() != manifest_bytes
    ):
        raise ValueError(f"IEX page inventory changed or is incomplete: {snapshot.name}")
    frame = pd.concat(frames, ignore_index=True)
    start, end = (pd.Timestamp(request[name]) for name in ("start", "end"))
    if (
        len(frame) != manifest["record_count"]
        or len(frame) != record.get("record_count", len(frame))
        or not frame.symbol.eq(request["symbols"]).all()
        or not frame.feed.eq("iex").all()
        or not frame.adjustment.eq(manifest["adjustment"]).all()
        or not frame.event_time.between(start, end).all()
    ):
        raise ValueError(f"IEX rows disagree with the scoped manifest: {snapshot.name}")
    return frame, len(frames)


def bar_inputs(repo, archive, records, calendar, first, last, roles, *, training):
    totals, eligible = Counter(), {}
    if set(records) != set(SYMBOLS):
        raise ValueError("Expected both registered IEX bar series")
    for symbol in SYMBOLS:
        record = records[symbol]
        frame, pages = snapshot_frame(
            repo,
            archive,
            record,
            kind="bars",
            request=bar_parameters(symbol, "iex", first, last),
            roles=roles,
        )
        regular = frame.loc[frame.regular_session]
        quality = validate_bars(regular, first, last)
        if regular.empty or not quality["quality_pass"]:
            raise ValueError(f"Invalid archived IEX bars for {symbol}")
        check_historical_bar_clock(regular)
        usable = regular.available_at.le(regular.bar_end) & regular.volume.gt(0)
        openings, previous = opening_coverage(calendar, set(regular.loc[usable, "bar_end"]))
        eligible[symbol] = openings & previous
        if training:
            rebuilt = {
                "expected_regular_minutes": quality["expected_minutes"],
                "present_regular_minutes": quality["present_minutes"],
                "complete_regular_sessions": sum(
                    row["missing_minutes"] == 0 for row in quality["days"]
                ),
                "complete_openings": len(openings),
                "prior_closes_present": len(previous),
                "opening_and_prior_close_dates": sorted(eligible[symbol]),
            }
            if any(record[field] != value for field, value in rebuilt.items()):
                raise ValueError(f"IEX training bar coverage does not reproduce for {symbol}")
        totals.update(bar_snapshots=1, bar_rows=len(frame), bar_page_pairs=pages)
    return eligible, totals


def quote_inputs(repo, archive, eligible, by_session, calendar):
    if set(by_session) != eligible:
        raise ValueError("Archived IEX quote dates do not match rebuilt bar eligibility")
    totals = Counter()
    pairs = {str(delay): [] for delay in DELAYS}
    outcomes = {delay: {role: Counter() for role in ROLES} for delay in pairs}
    for day, row in sorted(by_session.items()):
        if set(row) != set(ROLES):
            raise ValueError(f"Expected both registered IEX quote windows for {day}")
        for role in ROLES:
            offset, duration = WINDOWS[role]
            start = calendar.loc[day, "open"] + offset
            end = start + duration
            request = {
                "symbols": "XLF",
                "feed": "iex",
                "start": start.isoformat(),
                "end": end.isoformat(),
                "sort": "asc",
                "limit": 10000,
            }
            frame, pages = snapshot_frame(
                repo,
                archive / "quotes",
                row[role],
                kind="quotes",
                request=request,
                roles=[f"iex_{role}"],
            )
            if (
                frame.available_at.notna().any()
                or frame.received_time.notna().any()
                or not frame.availability_basis.eq(
                    "unknown_historical_receipt_not_replay_eligible"
                ).all()
            ):
                raise ValueError(
                    f"Historical IEX quote has an unverified receipt clock: {day} {role}"
                )
            rebuilt = quote_coverage(frame, start, end)
            if rebuilt != row[role]["coverage"]:
                raise ValueError(f"IEX quote coverage does not reproduce for {day} {role}")
            for delay, result in rebuilt.items():
                outcomes[delay][role][result["status"]] += 1
            totals.update(
                quote_snapshots=1,
                quote_rows=len(frame),
                quote_page_pairs=pages,
                quote_windows_empty=int(frame.empty),
            )
        for delay in pairs:
            if all(row[role]["coverage"][delay]["status"] == "present" for role in ROLES):
                pairs[delay].append(day)
    return totals, pairs, outcomes


def training_inputs(repo, archive, bars, quotes, bar_digest, first, last, roles):
    calendar = schedule(first, last)
    records = bars["feeds"]["iex"]
    if (
        (bars["first_session_et"], bars["last_session_et"]) != (first, last)
        or bars["first_in_window_session_supplies_context"] != first
        or bars["calendar_sessions"] != len(calendar)
        or bars["full_sessions"] != sum(calendar.close - calendar.open == 390 * MINUTE)
        or (quotes["bar_coverage_sha256"], quotes["feed"], quotes["symbol"])
        != (bar_digest, "iex", "XLF")
        or quotes["maximum_wait_after_delay_ms"] != int(MAX_WAIT / pd.Timedelta(milliseconds=1))
    ):
        raise ValueError("IEX training coverage receipts disagree with the registered scope")
    eligible, totals = bar_inputs(
        repo, archive, records["symbols"], calendar, first, last, roles, training=True
    )
    days = set.intersection(*eligible.values())
    if sorted(days) != records["eligible_dates_for_both_symbols"]:
        raise ValueError("IEX training shared bar dates do not reproduce")
    sizes, pairs, outcomes = quote_inputs(repo, archive, days, quotes["sessions"], calendar)
    if (
        quotes["pairs"],
        quotes["outcomes"],
        quotes["quote_windows_verified"],
        quotes["quote_windows_empty"],
    ) != (pairs, outcomes, sizes["quote_snapshots"], sizes["quote_windows_empty"]):
        raise ValueError("IEX training quote coverage totals do not reproduce")
    totals.update(sizes)
    return {
        **totals,
        "bar_eligible_sessions": len(days),
        "quote_covered_sessions_by_delay_ms": {
            delay: len(values) for delay, values in pairs.items()
        },
    }


def validation_inputs(repo, archive, coverage, first, last, roles):
    calendar = schedule(first, last)
    eligible, totals = bar_inputs(
        repo, archive, coverage["bars"], calendar, first, last, roles, training=False
    )
    sessions = coverage["sessions"]
    if set(sessions) != {day.date().isoformat() for day in calendar.index}:
        raise ValueError("IEX validation sessions do not match the registered calendar")
    windows = {}
    for day, timing in calendar.iterrows():
        day = day.date().isoformat()
        row = sessions[day]
        full = bool(timing.close - timing.open == 390 * MINUTE)
        absent = [symbol for symbol in SYMBOLS if day not in eligible[symbol]]
        if row["full_session"] != full or row["missing_bar_inputs"] != absent:
            raise ValueError(f"IEX validation bar eligibility does not reproduce for {day}")
        if full and not absent:
            windows[day] = row["quotes"]
        elif row["quotes"]:
            raise ValueError(f"Unexpected IEX validation quote windows for {day}")
    days = set.intersection(*eligible.values())
    sizes, pairs, _ = quote_inputs(repo, archive, days, windows, calendar)
    totals.update(sizes)
    return {
        **totals,
        "bar_eligible_sessions": len(days),
        "quote_covered_sessions_by_delay_ms": {
            delay: len(values) for delay, values in pairs.items()
        },
    }
