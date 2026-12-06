"""Independently verify a captured opening session and replay its availability times."""

import argparse
import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from opening_quote_clock import boundary_coverage, quote_clock
from opening_receipt_publication import publish_timed_report
from probe_alpaca_stream import (
    CAPTURE_START_FILE,
    FEED,
    LIVE_CUTOFF_FILE,
    MINUTE,
    MODEL_MINUTES,
    PROBE_MINUTES,
    QUOTE_FRAMES_FILE,
    QUOTE_READER_FILE,
    QUOTE_READER_SCOPE,
    RESEARCH_MINUTES,
    SYMBOLS,
    URL,
    arrival_record,
    check_subscription,
    decode_message,
    initial_cutoff_grid,
    opening_archive,
    opening_bar_events,
    opening_bounds,
    partition_opening_frame,
    requested_channels,
)

from buddycore.bars import has_completed_bar_receipt
from buddycore.clock import ReplayClock
from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.alpaca_bar_revisions import project_bar_revisions
from tradingbuddy.research.alpaca_status_projection import (
    StatusReceipt,
    exchange_status_for_readiness,
)
from tradingbuddy.research.registration import publish


def safe_read(path: Path) -> bytes:
    if _check(path, collection=True) != path:
        raise ValueError("Stream evidence path contains a symlink")
    return path.read_bytes()


def parse_utc(value):
    return utc(datetime.fromisoformat(value))


def opening_attempt_receipt(archive, session, as_of):
    """Expose a completed manifest only after its own receipt clock."""
    try:
        start_record = json.loads(safe_read(archive / CAPTURE_START_FILE))
    except FileNotFoundError:
        started = None
    else:
        started = parse_utc(start_record["started_at"])
        if started > as_of:
            return "pending", None
        if start_record["session_date_et"] != session.isoformat() or start_record["feed"] != FEED:
            raise ValueError("Opening capture start receipt disagrees with the session or feed")
    try:
        raw = safe_read(archive / "manifest.json")
    except FileNotFoundError:
        # A directory can exist before the collector records a start.
        return ("unfinished" if started is not None else "pending"), None

    metadata = json.loads(raw)
    finished = parse_utc(metadata["finished_at"])
    if finished > as_of:
        return ("unfinished" if started is not None else "pending"), None
    original_started = parse_utc(metadata["started_at"])
    if started is not None and started != original_started:
        raise ValueError("Opening manifest start disagrees with its start receipt")
    return "complete", raw


def opening_capture(root, session, checked_at, minutes=MODEL_MINUTES):
    parent = opening_archive(root, session, minutes)
    if _check(parent, collection=True) != parent:
        raise ValueError("Opening research evidence path contains a symlink")
    visible = []
    for attempt in sorted(parent.glob(f"{FEED}-*")):
        state, manifest = opening_attempt_receipt(attempt, session, checked_at)
        if state != "pending":
            visible.append((attempt, manifest))
    if not visible:
        return None, None, "capture_not_observed"
    if len(visible) != 1:
        raise ValueError("Several IEX opening attempts are visible for one session")
    attempt, manifest = visible[0]
    return attempt, manifest, "capture_unfinished" if manifest is None else None


def opening_status_snapshot(rows, subscriptions, session, cutoff, *, status_interruptions=()):
    subscription = max((stamp for stamp in subscriptions if stamp <= cutoff), default=None)
    interruption = max(
        (stamp for stamp in status_interruptions or () if stamp <= cutoff), default=None
    )
    states = {}
    for symbol in SYMBOLS:
        if status_interruptions is None:
            states[symbol] = {"state": "subscription_continuity_unverified"}
            continue
        if interruption is not None and (subscription is None or interruption >= subscription):
            states[symbol] = {"state": "subscription_interrupted"}
            continue
        if subscription is None:
            states[symbol] = {"state": "subscription_unverified"}
            continue
        observation = exchange_status_for_readiness(
            (row for row in rows if row.message.get("S") == symbol),
            feed=FEED,
            symbol=symbol,
            session=session,
            subscribed_at=subscription,
            as_of=cutoff,
        )
        states[symbol] = {
            "state": observation.state,
            "event_at_utc": observation.event_at.isoformat() if observation.event_at else None,
            "received_at_utc": observation.available_at.isoformat()
            if observation.available_at
            else None,
        }
    return {
        "as_of_utc": cutoff.isoformat(),
        "subscription_at_utc": subscription.isoformat() if subscription else None,
        **({"last_interruption_at_utc": interruption.isoformat()} if interruption else {}),
        "symbols": states,
    }


def verify_live_cutoff(
    archive,
    expected_digest,
    frames,
    session,
    opening,
    deadline,
    include_updates,
    *,
    include_status=False,
    include_quotes=False,
    subscriptions=(),
    status_interruptions=(),
    cutoff_minutes=MODEL_MINUTES,
    receipt_name=LIVE_CUTOFF_FILE,
):
    path = archive / receipt_name
    try:
        if _check(path, collection=True) != path:
            raise ValueError("Live cutoff receipt path contains a symlink")
        if expected_digest is None and not path.exists():
            return {"status": "not_recorded"}
        raw = safe_read(path)
        if sha256(raw).hexdigest() != expected_digest:
            raise ValueError("Live cutoff receipt checksum mismatch")
        receipt = json.loads(raw)
        cutoff = opening + cutoff_minutes * MINUTE
        if (
            receipt["session_date_et"] != session.isoformat()
            or parse_utc(receipt["cutoff_at_utc"]) != cutoff
        ):
            raise ValueError("Live cutoff window or session mismatch")
        if not cutoff <= parse_utc(receipt["observed_at_utc"]) <= deadline:
            raise ValueError("Live cutoff observation time is outside its recording window")

        size = receipt["frames_prefix_bytes"]
        if type(size) is not int or not 0 <= size <= len(frames):
            raise ValueError("Invalid raw frame prefix length")
        prefix = frames[:size]
        if (prefix and not prefix.endswith(b"\n")) or (
            sha256(prefix).hexdigest() != receipt["frames_prefix_sha256"]
        ):
            raise ValueError("Raw frame prefix checksum or boundary mismatch")
        synced = receipt["last_prefix_fsync_return_at_utc"]
        if not prefix and synced is not None:
            raise ValueError("An empty raw prefix has no frame commit time")
        last_fsync = parse_utc(synced) if prefix else None
        if last_fsync is not None and last_fsync > cutoff:
            raise ValueError("Raw frame prefix was committed after the cutoff")

        initial, status_receipts = [], []
        for line in prefix.splitlines():
            envelope = json.loads(line)
            received = parse_utc(envelope["received_at"])
            if received > last_fsync:
                raise ValueError("Raw frame receipt is after its prefix commit")
            frame = envelope["raw"]
            bar_messages, statuses = partition_opening_frame(
                decode_message(frame), include_status, include_quotes=include_quotes
            )
            status_receipts.extend(StatusReceipt(FEED, received, row) for row in statuses)
            initial.extend(
                item
                for channel, item in opening_bar_events(
                    frame,
                    bar_messages,
                    received,
                    opening,
                    session,
                    minutes=cutoff_minutes,
                    include_updates=include_updates,
                )
                if channel == "b"
            )
        grid = initial_cutoff_grid(initial, opening, cutoff, cutoff_minutes)
        if any(receipt.get(key) != value for key, value in grid.items()):
            raise ValueError("Live cutoff grid disagrees with the raw prefix")
    except (OSError, ValueError, TypeError, KeyError) as error:
        return {"status": "invalid", "reason": str(error)}
    result = {**receipt, "status": "verified", "receipt_sha256": expected_digest}
    if include_status:
        result["trading_status_at_cutoff"] = opening_status_snapshot(
            status_receipts,
            subscriptions,
            session,
            cutoff,
            status_interruptions=status_interruptions,
        )
    return result


def revision_projection(observations, revisions, cutoff):
    originals, latest, unresolved = project_bar_revisions(observations, revisions, cutoff)
    return {
        "cutoff_at_utc": cutoff.isoformat(),
        "initial_bars_visible": len(originals),
        "applied_revisions": [
            {
                **arrival_record(item),
                "initial_frame_sha256": originals[key].vendor_response_hash,
                "revision_frame_sha256": item.vendor_response_hash,
                "changed_ohlcv_fields": [
                    field
                    for field in ("open", "high", "low", "close", "volume")
                    if getattr(originals[key].bar, field) != getattr(item.bar, field)
                ],
            }
            for key, item in sorted(latest.items())
        ],
        "unresolved_minutes": [[symbol, stamp.isoformat()] for symbol, stamp in sorted(unresolved)],
    }


def verify_complete_grid_commit(commit, prefix, cutoff, deadline, finished):
    if commit is None and prefix is None:
        return {"status": "not_observed"}
    try:
        if commit is None or prefix is None:
            raise ValueError("Complete grid commit and frame prefix disagree")
        count, received = prefix
        if type(commit["frames_prefix_bytes"]) is not int or commit["frames_prefix_bytes"] != count:
            raise ValueError("Complete grid commit does not point to the first complete frame")
        committed = parse_utc(commit["committed_at_utc"])
        if not received <= committed <= finished:
            raise ValueError("Complete grid commit is outside the receive and capture clocks")
    except (ValueError, TypeError, KeyError) as error:
        return {"status": "invalid", "reason": str(error)}
    return {
        **commit,
        "status": "verified",
        "received_at_utc": received.isoformat(),
        "committed_by_model_cutoff": committed <= cutoff,
        "committed_by_capture_deadline": committed <= deadline,
    }


def verify_frame_commits(frames, entries, finished):
    """Bind each successful fsync return to its exact raw frame boundary."""
    lines = frames.splitlines(keepends=True)
    if not isinstance(entries, list) or len(entries) != len(lines):
        raise ValueError("Frame commit receipts do not cover the raw opening frames")
    result = []
    prefix = 0
    previous = None
    for line, entry in zip(lines, entries, strict=True):
        prefix += len(line)
        envelope = json.loads(line)
        received = parse_utc(envelope["received_at"])
        committed = parse_utc(entry["committed_at_utc"])
        count = entry["frames_prefix_bytes"]
        if (
            type(count) is not int
            or count != prefix
            or not received <= committed <= finished
            or (previous is not None and previous > committed)
        ):
            raise ValueError("Frame commit receipt disagrees with its boundary or clocks")
        previous = committed
        result.append(
            {
                **entry,
                "frame_sha256": sha256(envelope["raw"].encode()).hexdigest(),
                "received_at_utc": received.isoformat(),
            }
        )
    return result


def committed_observations(initial, updates, entries):
    recorded = {
        (entry["frame_sha256"], parse_utc(entry["received_at_utc"])): parse_utc(
            entry["committed_at_utc"]
        )
        for entry in entries
    }
    if len(recorded) != len(entries):
        raise ValueError("Multiple frame commits share the same frame hash and receipt clock")

    def project(items):
        return [
            item.model_copy(
                update={
                    "available_at": max(
                        item.available_at,
                        recorded[item.vendor_response_hash, item.received_time],
                    )
                }
            )
            for item in items
        ]

    return project(initial), project(updates) if updates is not None else None


def project_quote_prefix(frames, entries, clock):
    last = entries[-1] if entries else None
    count = last["frames_prefix_bytes"] if last else 0
    prefix = frames[:count]
    result = quote_clock(prefix, **clock, mixed_frames=(), expected_frame_count=len(entries))
    return {
        "status": result["status"],
        **result["cutoffs"][-1],
        "frames_prefix_bytes": count,
        "frames_prefix_sha256": sha256(prefix).hexdigest(),
        "quote_frame_count": len(entries),
        "last_fsync_at_utc": last["committed_at_utc"] if last else None,
    }


def verify_reader_cutoff(archive, manifest, frames, commits, committed, cutoff, finished, clock):
    raw = safe_read(archive / QUOTE_READER_FILE)
    digest = sha256(raw).hexdigest()
    if digest != manifest["quote_reader_sha256"]:
        raise ValueError("Opening quote reader receipt checksum mismatch")
    receipt = json.loads(raw)
    if (
        receipt["scope"] != QUOTE_READER_SCOPE
        or receipt["session_date_et"] != manifest["session_date_et"]
        or parse_utc(receipt["boundary_utc"]) != cutoff
    ):
        raise ValueError("Opening quote reader receipt disagrees with the session or cutoff")
    reader_start = parse_utc(receipt["started_at_utc"])
    reader_finish = parse_utc(receipt["finished_at_utc"])
    count = receipt["frames_prefix_bytes"]
    if not clock["opening"] <= reader_start < cutoff <= reader_finish <= finished:
        raise ValueError("Opening quote reader receipt is outside the capture clocks")
    if type(count) is not int or not 0 <= count <= len(frames):
        raise ValueError("Invalid quote reader prefix length")
    if sha256(frames[:count]).hexdigest() != receipt["frames_prefix_sha256"]:
        raise ValueError("Opening quote reader prefix checksum mismatch")

    read_at = receipt["last_prefix_read_at_utc"]
    if count:
        match = next((item for item in commits if item["frames_prefix_bytes"] == count), None)
        if (
            match is None
            or not max(reader_start, parse_utc(match["received_at_utc"]))
            <= parse_utc(read_at)
            <= cutoff
        ):
            raise ValueError("Quote reader prefix disagrees with frame boundaries or clocks")
    elif read_at is not None:
        raise ValueError("An empty quote reader prefix has no frame read time")

    shared = [item for item in committed if item["frames_prefix_bytes"] <= count]
    return {
        **project_quote_prefix(frames, shared, clock),
        "reader_receipt_sha256": digest,
        "reader_prefix_bytes": count,
        "last_prefix_read_at_utc": read_at,
    }


def quote_prefix_evidence(archive, manifest, frames, finished, clock):
    """Rebuild books from the committed prefix and from its overlap with the reader."""
    has_reader = manifest.get("quote_reader_sha256") is not None
    try:
        if clock["minutes"] != PROBE_MINUTES:
            raise ValueError("Quote frame commits require the two-minute quote capture")
        cutoff = clock["opening"] + PROBE_MINUTES * MINUTE
        commits = verify_frame_commits(frames, manifest["quote_frame_commits"], finished)
        known = [entry for entry in commits if parse_utc(entry["committed_at_utc"]) <= cutoff]
        result = {"durable_cutoff": project_quote_prefix(frames, known, clock)}
    except (OSError, ValueError, TypeError, KeyError) as error:
        invalid = {"status": "invalid", "reason": str(error)}
        return {"durable_cutoff": invalid, **({"reader_cutoff": invalid} if has_reader else {})}

    if has_reader:
        try:
            result["reader_cutoff"] = verify_reader_cutoff(
                archive, manifest, frames, commits, known, cutoff, finished, clock
            )
        except (OSError, ValueError, TypeError, KeyError) as error:
            result["reader_cutoff"] = {"status": "invalid", "reason": str(error)}
    elif "quote_reader_sha256" in manifest:
        result["reader_cutoff"] = {"status": "not_recorded"}
    return result


def verify_quote_frames(
    archive,
    manifest,
    *,
    opening,
    minutes,
    started,
    finished,
    deadline,
    subscriptions,
    mixed_frames,
    compare_price_agreement=False,
    connection_scoped=False,
    status_interruptions=None,
):
    try:
        frames = safe_read(archive / QUOTE_FRAMES_FILE)
        digest = sha256(frames).hexdigest()
        if digest != manifest["quote_frames_sha256"]:
            raise ValueError("Opening quote frame checksum mismatch")
        if connection_scoped and status_interruptions is None:
            return {
                "status": "unverified",
                "reason": "subscription_interruption_clocks_unrecorded",
                "frames_sha256": digest,
            }
        expected_count = manifest["quote_frame_count"]
        if type(expected_count) is not int or expected_count < 0:
            raise ValueError("Invalid opening quote frame count")
        channels = {"bars": "b", "updatedBars": "u", "statuses": "s", "quotes": "q"}
        clock = dict(
            opening=opening,
            minutes=minutes,
            started=started,
            finished=min(deadline, finished),
            subscriptions=subscriptions,
            continuous=(
                len(subscriptions) == 1
                and subscriptions[0] <= opening
                and not manifest["interruptions"]
                and finished >= deadline
            ),
            allowed_channels={channels[name] for name in manifest["subscription"]},
            **({"interruptions": status_interruptions} if connection_scoped else {}),
        )
        result = quote_clock(
            frames,
            **clock,
            mixed_frames=mixed_frames,
            expected_frame_count=expected_count,
            compare_price_agreement=compare_price_agreement,
        )
        if "quote_frame_commits" in manifest or "quote_reader_sha256" in manifest:
            result.update(quote_prefix_evidence(archive, manifest, frames, finished, clock))
        return {**result, "frames_sha256": digest}
    except (OSError, ValueError, TypeError, KeyError) as error:
        return {"status": "invalid", "reason": str(error)}


def read_opening_versions(
    archive,
    session,
    opening,
    deadline,
    *,
    minutes=PROBE_MINUTES,
    compare_price_agreement=False,
    include_commit_receipts=False,
    connection_scoped_quotes=False,
):
    manifest_bytes = safe_read(archive / "manifest.json")
    manifest = json.loads(manifest_bytes)
    include_updates = "updatedBars" in manifest["subscription"]
    include_status = "statuses" in manifest["subscription"]
    include_quotes = "quotes" in manifest["subscription"]
    if minutes == RESEARCH_MINUTES and not include_quotes:
        raise ValueError("The 45-minute research capture requires quotes")
    channels = requested_channels(include_updates, include_status, include_quotes=include_quotes)
    expected_metadata = {
        "provider": URL,
        "feed": FEED,
        "adjustment": "raw_stream",
        "session_date_et": session.isoformat(),
        "subscription": channels,
        "first_minute_utc": opening.isoformat(),
        "last_minute_utc": (opening + (minutes - 1) * MINUTE).isoformat(),
        "deadline_utc": deadline.isoformat(),
    }
    if any(manifest.get(key) != value for key, value in expected_metadata.items()):
        raise ValueError("Unexpected feed, session, or opening window in receipt")
    started, finished = (parse_utc(manifest[key]) for key in ("started_at", "finished_at"))
    if not opening - 2 * MINUTE <= started < deadline or finished < started:
        raise ValueError("Capture timestamps are outside the opening probe window")

    frames = safe_read(archive / "frames.jsonl")
    frames_digest = sha256(frames).hexdigest()
    if frames_digest != manifest["frames_sha256"]:
        raise ValueError("Raw frame checksum mismatch")
    subscriptions = [parse_utc(stamp) for stamp in manifest["subscriptions_at"]]
    if subscriptions != sorted(subscriptions) or not all(
        started <= stamp <= finished for stamp in subscriptions
    ):
        raise ValueError("Invalid subscription timestamps")
    # A legacy interruption can fall on either side of any replay cutoff.
    status_interruptions = None if manifest["interruptions"] else ()
    if "status_interruptions_at" in manifest:
        stamps = manifest["status_interruptions_at"]
        if (
            not include_status
            or not isinstance(stamps, list)
            or len(stamps) != len(manifest["interruptions"])
        ):
            raise ValueError("Invalid status interruption timestamps")
        status_interruptions = [parse_utc(stamp) for stamp in stamps]
        if status_interruptions != sorted(status_interruptions) or not all(
            started <= stamp <= finished for stamp in status_interruptions
        ):
            raise ValueError("Invalid status interruption timestamps")
    if include_updates or include_status or include_quotes:
        confirmations = manifest["subscription_frames"]
        if [parse_utc(frame["received_at"]) for frame in confirmations] != subscriptions:
            raise ValueError("Subscription confirmation frame times disagree")
        for frame in confirmations:
            check_subscription(
                decode_message(frame["raw"]),
                include_updates,
                include_status,
                include_quotes=include_quotes,
            )
    observations, revisions, status_receipts = [], [], []
    mixed_quote_frames = set()
    last_received = started
    first_complete_prefix = None
    prefix_bytes = 0
    expected_count = minutes * len(SYMBOLS)
    for line in frames.splitlines(keepends=True):
        prefix_bytes += len(line)
        envelope = json.loads(line)
        received = parse_utc(envelope["received_at"])
        if not last_received <= received <= min(deadline, finished):
            raise ValueError("Raw frame receipt is out of order or past the capture deadline")
        if not subscriptions or received < subscriptions[0]:
            raise ValueError("A frame was recorded before subscription")
        last_received = received
        raw = envelope["raw"]
        messages = decode_message(raw)
        if include_quotes and any(row["T"] == "q" for row in messages):
            mixed_quote_frames.add(line)
        bar_messages, statuses = partition_opening_frame(
            messages, include_status, include_quotes=include_quotes
        )
        status_receipts.extend(StatusReceipt(FEED, received, row) for row in statuses)
        items = opening_bar_events(
            raw,
            bar_messages,
            received,
            opening,
            session,
            minutes=minutes,
            include_updates=include_updates,
        )
        if not items and not statuses:
            raise ValueError("Archived frame contains no scoped opening observation")
        for channel, item in items:
            (observations if channel == "b" else revisions).append(item)
        if (
            "first_complete_grid_commit" in manifest
            and first_complete_prefix is None
            and len(observations) == expected_count
            and len({(item.symbol, item.event_time) for item in observations}) == expected_count
            and all(map(has_completed_bar_receipt, observations))
        ):
            first_complete_prefix = (prefix_bytes, received)

    arrivals = [arrival_record(item) for item in observations]
    expected = [
        [symbol, (opening + minute * MINUTE).isoformat()]
        for symbol in SYMBOLS
        for minute in range(minutes)
    ]
    counts = Counter((item["symbol"], item["event_time"]) for item in arrivals)
    missing = [item for item in expected if not counts[tuple(item)]]
    duplicates = [item for item in expected if counts[tuple(item)] > 1]
    early = any(not has_completed_bar_receipt(item) for item in observations)
    derived = {
        "arrivals": arrivals,
        "record_count": len(arrivals),
        "missing": missing,
        "duplicates": duplicates,
        "bar_before_end": early,
    }
    if include_updates:
        derived["revision_arrivals"] = [arrival_record(item) for item in revisions]
    if any(manifest.get(key) != value for key, value in derived.items()):
        raise ValueError("Raw frame evidence disagrees with the receipt")
    blockers = []
    if missing or duplicates or early:
        blockers.append("missing_duplicate_or_early_bar")
    if len(subscriptions) != 1 or subscriptions[0] >= opening + MINUTE:
        blockers.append("subscription_did_not_cover_first_bar")
    if finished < deadline:
        blockers.append("capture_ended_before_deadline")
    if manifest["status"] != "complete" or manifest["interruptions"]:
        blockers.append("capture_incomplete_or_interrupted")

    visibility_checks = 0
    if not blockers:
        clock = ReplayClock(observations)
        for item in observations:
            before = item.available_at - timedelta(microseconds=1)
            if item in clock.visible_bars(before) or item not in clock.visible_bars(
                item.available_at
            ):
                raise ValueError("Replay visibility disagrees with recorded availability")
            visibility_checks += 2
    result = {
        "session_date_et": session.isoformat(),
        "feed": FEED,
        "status": "verified" if not blockers else "incomplete",
        "blockers": blockers,
        "record_count": len(arrivals),
        "manifest_sha256": sha256(manifest_bytes).hexdigest(),
        "frames_sha256": frames_digest,
        "replay_visibility_checks": visibility_checks,
        "maximum_local_receipt_delay_ms": max(
            (row["receive_delay_ms"] for row in arrivals), default=None
        ),
    }
    if minutes == MODEL_MINUTES:
        cutoff = opening + minutes * MINUTE
        completed = [item for item in observations if has_completed_bar_receipt(item)]
        visible = ReplayClock(completed).visible_bars(cutoff)
        available = {(bar.symbol, bar.event_time.isoformat()) for bar in visible}
        at_cutoff = [item for item in expected if tuple(item) not in available]
        result["model_input_cutoff"] = {
            "cutoff_at_utc": cutoff.isoformat(),
            "expected_bars_per_symbol": minutes,
            "recorded_bars_by_symbol": {
                symbol: sum(row[0] == symbol for row in available) for symbol in SYMBOLS
            },
            "missing_at_cutoff": at_cutoff,
            "complete_minute_grid_at_cutoff": not (blockers or at_cutoff),
        }
        if "live_cutoff_sha256" in manifest:
            result["live_cutoff_observation"] = verify_live_cutoff(
                archive,
                manifest["live_cutoff_sha256"],
                frames,
                session,
                opening,
                deadline,
                include_updates,
                include_status=include_status,
                include_quotes=include_quotes,
                subscriptions=subscriptions,
                status_interruptions=status_interruptions,
            )
        if "first_complete_grid_commit" in manifest:
            result["first_complete_grid_commit"] = verify_complete_grid_commit(
                manifest["first_complete_grid_commit"],
                first_complete_prefix,
                cutoff,
                deadline,
                finished,
            )
    if include_updates:
        result["bar_revisions"] = {
            "received_count": len(revisions),
            "confirmed_channels": channels if confirmations else {},
            "receipt_status": "unverified" if blockers else "verified",
            "cutoffs": (
                [
                    revision_projection(observations, revisions, cutoff)
                    for cutoff in (opening + minutes * MINUTE, deadline)
                ]
                if not blockers
                else []
            ),
        }
    if include_status:
        result["trading_status_observations"] = {
            "received_messages": len(status_receipts),
            "continuous_subscription": len(subscriptions) == 1
            and not manifest["interruptions"]
            and finished >= deadline,
            "cutoffs": [
                opening_status_snapshot(
                    status_receipts,
                    subscriptions,
                    session,
                    cutoff,
                    status_interruptions=status_interruptions,
                )
                for cutoff in (opening + minutes * MINUTE, deadline)
            ],
        }
    if include_quotes:
        result["quote_observations"] = verify_quote_frames(
            archive,
            manifest,
            opening=opening,
            minutes=minutes,
            started=started,
            finished=finished,
            deadline=deadline,
            subscriptions=subscriptions,
            mixed_frames=mixed_quote_frames,
            compare_price_agreement=compare_price_agreement,
            connection_scoped=connection_scoped_quotes,
            status_interruptions=status_interruptions,
        )
        if minutes == RESEARCH_MINUTES and result["quote_observations"]["status"] == "verified":
            cutoffs = result["quote_observations"]["cutoffs"]
            result["quote_boundary_coverage"] = {
                name: {"expected_boundaries": len(rows), **boundary_coverage(rows)}
                for name, rows in (
                    ("opening_range", cutoffs[:MODEL_MINUTES]),
                    ("after_opening_range", cutoffs[MODEL_MINUTES:]),
                )
            }
    if include_commit_receipts and "frame_commits" in manifest:
        commits = verify_frame_commits(frames, manifest["frame_commits"], finished)
        live = result.get("live_cutoff_observation", {})
        if live.get("status") == "verified":
            limit = parse_utc(live["cutoff_at_utc"])
            prefix_bytes = live["frames_prefix_bytes"]
            times_by_prefix = {
                entry["frames_prefix_bytes"]: entry["committed_at_utc"] for entry in commits
            }
            if times_by_prefix.get(prefix_bytes) != live["last_prefix_fsync_return_at_utc"] or any(
                entry["frames_prefix_bytes"] > prefix_bytes
                and parse_utc(entry["committed_at_utc"]) < limit
                for entry in commits
            ):
                raise ValueError("Live cutoff prefix disagrees with the frame commit receipts")
        first_complete = result.get("first_complete_grid_commit", {})
        if first_complete.get("status") == "verified" and not any(
            entry["frames_prefix_bytes"] == first_complete["frames_prefix_bytes"]
            and entry["committed_at_utc"] == first_complete["committed_at_utc"]
            for entry in commits
        ):
            raise ValueError("Opening grid commit disagrees with the frame commit receipts")
        result["frame_commit_receipts"] = commits
    return result, observations, revisions


def read_attempt(
    archive, session, opening, deadline, *, minutes=PROBE_MINUTES, compare_price_agreement=False
):
    result, observations, _ = read_opening_versions(
        archive,
        session,
        opening,
        deadline,
        minutes=minutes,
        compare_price_agreement=compare_price_agreement,
        include_commit_receipts=minutes == RESEARCH_MINUTES,
    )
    return result, observations


def verify_attempt(archive, session, opening, deadline, *, minutes=PROBE_MINUTES):
    result, _ = read_attempt(archive, session, opening, deadline, minutes=minutes)
    return result


def cutoff_outcome(result):
    cutoff = result["model_input_cutoff"]
    live = result.get("live_cutoff_observation")
    if result["status"] != "verified":
        return "capture_incomplete", 1
    if live is not None and live["status"] != "verified":
        return "live_cutoff_observation_unverified", 1
    if not cutoff["complete_minute_grid_at_cutoff"]:
        return "opening_bars_unavailable_at_cutoff", 3
    if live is not None and not live["complete_initial_grid"]:
        return "opening_bars_not_committed_at_cutoff", 3
    return "opening_minute_grid_available", 0


def cutoff_readiness(result, verification_sha256):
    reason, code = cutoff_outcome(result)
    live = result.get("live_cutoff_observation")
    receipt = {
        "scope": "opening_minute_grid",
        "session_date_et": result["session_date_et"],
        "feed": FEED,
        "status": "ready" if code == 0 else "blocked",
        "reason": reason,
        "verification_sha256": verification_sha256,
        "model_input_cutoff": result["model_input_cutoff"],
        **({"live_cutoff_observation": live} if live is not None else {}),
    }
    return receipt, code


def record_cutoff_readiness(verification, result):
    receipt, code = cutoff_readiness(result, sha256(safe_read(verification)).hexdigest())
    destination = verification.with_name("cutoff-readiness.json")
    if _check(destination, collection=True) != destination:
        raise ValueError("The cutoff readiness path contains a symlink")
    publish(destination, receipt)
    return receipt, code


def quote_connection_audit(archive, session, opening, deadline, *, minutes):
    verified, _, _ = read_opening_versions(
        archive, session, opening, deadline, minutes=minutes, connection_scoped_quotes=True
    )
    if "quote_observations" not in verified:
        raise ValueError("The opening capture did not record quotes")
    return {
        "scope": "opening_quote_connection_audit",
        "session_date_et": verified["session_date_et"],
        "manifest_sha256": verified["manifest_sha256"],
        "quote_observations": verified["quote_observations"],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", type=date.fromisoformat, required=True)
    parser.add_argument(
        "--minutes",
        type=int,
        choices=(PROBE_MINUTES, MODEL_MINUTES, RESEARCH_MINUTES),
        default=PROBE_MINUTES,
    )
    parser.add_argument(
        "--require-cutoff",
        action="store_true",
        help="For the 30-minute window, publish cutoff readiness and exit 3 on late inputs",
    )
    parser.add_argument(
        "--audit-quote-connections",
        action="store_true",
        help="Publish a separate quote audit that resets books across connection interruptions",
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    if args.require_cutoff and args.minutes != MODEL_MINUTES:
        parser.error("--require-cutoff requires --minutes 30")
    if args.require_cutoff and args.audit_quote_connections:
        parser.error("Quote connection auditing is separate from --require-cutoff")
    try:
        opening, deadline = opening_bounds(args.session, minutes=args.minutes)
        checked_at = datetime.now(UTC)
        if checked_at < deadline:
            raise ValueError("The opening capture window is still pending")
        root = _check(args.root, collection=True)
        archive, manifest, blocker = opening_capture(root, args.session, checked_at, args.minutes)
        if blocker:
            raise ValueError(f"Opening capture unavailable: {blocker}")
        expected_manifest = sha256(manifest).hexdigest()
        if args.audit_quote_connections:
            result = quote_connection_audit(
                archive, args.session, opening, deadline, minutes=args.minutes
            )
            if result["manifest_sha256"] != expected_manifest:
                raise ValueError("Opening capture changed during quote connection verification")
            publish_timed_report(archive / "quote-connection-audit.json", result)
            print(json.dumps(result, sort_keys=True))
            return int(result["quote_observations"]["status"] != "verified")
        result = verify_attempt(archive, args.session, opening, deadline, minutes=args.minutes)
        if result["manifest_sha256"] != expected_manifest:
            raise ValueError("Opening capture changed during verification")
        destination = archive / "verification.json"
        publish_timed_report(destination, result)
        if args.require_cutoff:
            result, code = record_cutoff_readiness(destination, result)
        elif args.minutes == RESEARCH_MINUTES:
            code = int(result["quote_observations"]["status"] != "verified")
        else:
            code = int(result["status"] != "verified")
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
