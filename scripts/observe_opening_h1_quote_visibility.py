"""Independently read and sync H1 bar and quote evidence during the observer window."""

import argparse
import json
import os
from datetime import date
from hashlib import sha256
from pathlib import Path
from time import sleep

from observe_opening_shadow_decision import H1_ENTRY, capture_candidates
from opening_quote_handoff import quote_handoff
from opening_receipt_publication import (
    checked,
    marker_for,
    now_utc,
    publish_timed_report,
    read_timed_report,
)
from probe_alpaca_stream import (
    FEED,
    H1_ENTRY_CUTOFF_FILE,
    H1_ENTRY_MINUTES,
    MINUTE,
    QUOTE_FRAMES_FILE,
    URL,
    decode_message,
    opening_bar_events,
    opening_bounds,
    partition_opening_frame,
)
from public_http_receipt import stamp
from verify_alpaca_stream import safe_read, verify_frame_commits

from tradingbuddy.data.snapshots import write_json

ARCHIVE = Path("data/quarantine/iex-h1-quote-visibility")
SCOPE = "iex_h1_independent_quote_visibility_v1"
POLL_SECONDS = 0.05
CHUNK_BYTES = 256 * 1024


def required_bar_frames(raw, session, opening):
    selected = {}
    offset = 0
    for line in raw.splitlines(keepends=True):
        offset += len(line)
        envelope = json.loads(line)
        received = stamp(envelope["received_at"])
        payload = envelope["raw"]
        bars, _ = partition_opening_frame(decode_message(payload), True, include_quotes=True)
        for channel, row in opening_bar_events(
            payload,
            bars,
            received,
            opening,
            session,
            minutes=H1_ENTRY_MINUTES,
            include_updates=True,
        ):
            if channel == "b" and row.symbol == "XLF":
                if row.event_time in selected or received < row.bar.end:
                    raise ValueError("The independent reader found an ambiguous or early H1 bar")
                selected[row.event_time] = offset
    return tuple(sorted(set(selected.values()))) if len(selected) == H1_ENTRY_MINUTES else ()


def checkpoint_context(archive, session, cutoff, as_of):
    source = read_timed_report(archive / H1_ENTRY_CUTOFF_FILE, as_of)
    if source is None:
        return None
    raw, _ = source
    receipt = json.loads(raw)
    if (
        receipt["session_date_et"] != session.isoformat()
        or stamp(receipt["cutoff_at_utc"]) != cutoff
    ):
        raise ValueError("The quote reader checkpoint disagrees with the H1 window")
    context = receipt["market_context"]
    start = context["quote_prefix_bytes"]
    if type(start) is not int or start < 0:
        raise ValueError("Invalid quote prefix length")
    subscriptions = [stamp(item["received_at"]) for item in context["subscription_frames"]]
    interruptions = [stamp(item) for item in context["status_interruptions_at"]]
    return (
        start,
        subscriptions,
        interruptions,
        sha256(raw).hexdigest(),
        context.get("quote_subscription_in_frames") is True,
    )


def observe(root, session, *, clock=now_utc, pause=sleep, sync=os.fsync):
    opening, deadline = opening_bounds(session, minutes=H1_ENTRY_MINUTES)
    cutoff = opening + H1_ENTRY_MINUTES * MINUTE
    started = clock()
    base = {
        "scope": SCOPE,
        "session_date_et": session.isoformat(),
        "started_at_utc": started.isoformat(),
        "deadline_utc": deadline.isoformat(),
    }
    if not cutoff <= started < deadline:
        return {**base, "status": "outside_observer_window"}
    archive, context, inputs = None, None, None
    digest = sha256()
    offset = None
    while (checked_at := clock()) < deadline:
        if archive is None:
            candidates = capture_candidates(root, session, opening, checked_at, H1_ENTRY)
            if len(candidates) > 1:
                raise ValueError("Several H1 captures are visible to the independent reader")
            if candidates:
                (archive,) = candidates
                base["capture_selected_at_utc"] = checked_at.isoformat()
        if archive is not None:
            base["capture"] = archive.name
            if context is None:
                context = checkpoint_context(archive, session, cutoff, checked_at)
                if context is not None and not context[-1]:
                    return {**base, "status": "quote_frame_subscription_unverified"}
            if context is not None and inputs is None:
                try:
                    with checked(archive / "frames.jsonl").open("rb") as stream:
                        raw = stream.read()
                        prefix = raw[: raw.rfind(b"\n") + 1]
                        if required_bar_frames(prefix, session, opening):
                            sync(stream.fileno())
                            inputs = clock()
                            base.update(
                                bar_prefix_bytes=len(prefix),
                                bar_prefix_sha256=sha256(prefix).hexdigest(),
                                bar_readback_at_utc=inputs.isoformat(),
                            )
                except FileNotFoundError:
                    pass
            if inputs is not None and inputs < deadline:
                start, subscriptions, interruptions, checkpoint_digest, has_frame_subscription = (
                    context
                )
                offset = start if offset is None else offset
                base["checkpoint_sha256"] = checkpoint_digest
                with checked(archive / QUOTE_FRAMES_FILE).open("rb") as stream:
                    stream.seek(offset)
                    raw = stream.read(CHUNK_BYTES)
                    receipt_at = clock()
                    prefix = raw[: raw.rfind(b"\n") + 1]
                    if prefix and receipt_at <= deadline:
                        digest.update(prefix)
                        offset += len(prefix)
                        quote = quote_handoff(
                            prefix,
                            inputs,
                            receipt_at,
                            subscriptions,
                            interruptions,
                            require_frame_subscription=has_frame_subscription,
                        )
                        if quote["status"] in {
                            "quote_frame_subscription_unverified",
                            "subscription_changed_before_quote",
                            "subscription_unavailable_at_bar_commit",
                        }:
                            return {**base, "status": quote["status"], "quote": quote}
                        if quote["status"] == "subsequent_quote_received":
                            sync(stream.fileno())
                            synced_at = clock()
                            return {
                                **base,
                                "status": "quote_readback_on_time"
                                if synced_at <= deadline
                                else "quote_sync_late",
                                "quote_tail_end_bytes": offset,
                                "quote_tail_sha256": digest.hexdigest(),
                                "quote_readback_at_utc": receipt_at.isoformat(),
                                "quote_sync_return_at_utc": synced_at.isoformat(),
                                "quote": quote,
                            }
        pause(min(POLL_SECONDS, max(0, (deadline - clock()).total_seconds())))
    return {
        **base,
        "status": "quote_not_read_by_deadline"
        if inputs is not None and inputs < deadline
        else "bar_inputs_not_read_by_deadline",
    }


def reconcile(root, session, as_of):
    directory = checked(root / ARCHIVE / session.isoformat())
    path = directory / "observation.json"
    saved = read_timed_report(path, as_of)
    if saved is None:
        return {"status": "observation_not_published"}
    raw, published = saved
    report = json.loads(raw)
    if report["scope"] != SCOPE or report["session_date_et"] != session.isoformat():
        raise ValueError("H1 quote visibility receipt has the wrong scope")
    if report["status"] not in {"quote_readback_on_time", "quote_sync_late"}:
        return {"status": "unconfirmed", "observer_status": report["status"]}
    opening, deadline = opening_bounds(session, minutes=H1_ENTRY_MINUTES)
    cutoff = opening + H1_ENTRY_MINUTES * MINUTE
    started = stamp(report["started_at_utc"])
    selected = stamp(report["capture_selected_at_utc"])
    bars_at = stamp(report["bar_readback_at_utc"])
    quote_at = stamp(report["quote_readback_at_utc"])
    synced_at = stamp(report["quote_sync_return_at_utc"])
    if not (
        cutoff <= started <= selected <= bars_at < quote_at <= deadline
        and quote_at <= synced_at <= published
        and stamp(report["deadline_utc"]) == deadline
        and (synced_at <= deadline) == (report["status"] == "quote_readback_on_time")
    ):
        raise ValueError("H1 quote visibility clocks are inconsistent")
    candidates = capture_candidates(root, session, opening, selected, H1_ENTRY)
    if len(candidates) != 1 or candidates[0].name != report["capture"]:
        raise ValueError("H1 quote visibility does not identify one opening capture")
    (archive,) = candidates
    observed_checkpoint = checkpoint_context(archive, session, cutoff, bars_at)
    if observed_checkpoint is None:
        raise ValueError("H1 quote visibility does not bind the published checkpoint")
    start, _, _, checkpoint_digest, has_frame_subscription = observed_checkpoint
    if checkpoint_digest != report["checkpoint_sha256"]:
        raise ValueError("H1 quote visibility does not bind the published checkpoint")
    try:
        manifest_raw = safe_read(archive / "manifest.json")
    except FileNotFoundError:
        return {"status": "capture_not_complete"}
    manifest = json.loads(manifest_raw)
    finished = stamp(manifest["finished_at"])
    if finished > as_of:
        return {"status": "capture_not_complete"}
    frames = safe_read(archive / "frames.jsonl")
    quotes = safe_read(archive / QUOTE_FRAMES_FILE)
    if (
        manifest["feed"] != FEED
        or manifest["provider"] != URL
        or manifest["session_date_et"] != session.isoformat()
        or stamp(manifest["first_minute_utc"]) != opening
        or manifest["h1_entry_cutoff_sha256"] != checkpoint_digest
        or manifest["h1_entry_publication_sha256"]
        != sha256(safe_read(marker_for(archive / H1_ENTRY_CUTOFF_FILE))).hexdigest()
        or sha256(frames).hexdigest() != manifest["frames_sha256"]
        or sha256(quotes).hexdigest() != manifest["quote_frames_sha256"]
    ):
        raise ValueError("H1 quote visibility disagrees with the completed capture archive")
    size = report["bar_prefix_bytes"]
    if type(size) is not int or not 0 < size <= len(frames):
        raise ValueError("Invalid H1 bar read-back boundary")
    prefix = frames[:size]
    offsets = required_bar_frames(prefix, session, opening)
    commits = {
        item["frames_prefix_bytes"]: stamp(item["committed_at_utc"])
        for item in verify_frame_commits(frames, manifest["frame_commits"], finished)
    }
    if (
        sha256(prefix).hexdigest() != report["bar_prefix_sha256"]
        or not prefix.endswith(b"\n")
        or not offsets
        or any(commits[offset] > bars_at for offset in offsets)
    ):
        raise ValueError("H1 bar read-back disagrees with the committed bar frames")
    end = report["quote_tail_end_bytes"]
    if type(end) is not int or not start < end <= len(quotes):
        raise ValueError("Invalid H1 quote read-back boundary")
    tail = quotes[start:end]
    if (start and quotes[start - 1 : start] != b"\n") or not tail.endswith(b"\n"):
        raise ValueError("H1 quote read-back does not cover complete archived frames")
    subscriptions = [stamp(item) for item in manifest["subscriptions_at"]]
    interruptions = [stamp(item) for item in manifest.get("status_interruptions_at", ())]
    replayed = quote_handoff(
        tail,
        bars_at,
        quote_at,
        subscriptions,
        interruptions,
        require_frame_subscription=has_frame_subscription,
    )
    if sha256(tail).hexdigest() != report["quote_tail_sha256"] or replayed != report["quote"]:
        raise ValueError("H1 quote read-back disagrees with the archived quote tail")
    confirmed = confirmation_at(path, raw, published, as_of)
    status = "verified_publication_unconfirmed"
    if confirmed is not None:
        status = "verified_on_time" if confirmed <= deadline else "verified_published_late"
    return {
        "status": status,
        "observation_available_at_utc": published.isoformat(),
        "observation_readback_at_utc": confirmed.isoformat() if confirmed else None,
        "observation_sha256": sha256(raw).hexdigest(),
        "capture_manifest_sha256": sha256(manifest_raw).hexdigest(),
    }


def observation_binding(path, raw):
    return {
        "observation_sha256": sha256(raw).hexdigest(),
        "publication_sha256": sha256(safe_read(marker_for(path))).hexdigest(),
    }


def confirmation_at(path, raw, published, as_of):
    try:
        receipt = json.loads(safe_read(checked(path.with_suffix(".read-back.json"))))
    except FileNotFoundError:
        return None
    clock = stamp(receipt["read_back_at_utc"])
    if clock > as_of:
        return None
    if clock < published or receipt != {
        **observation_binding(path, raw),
        "read_back_at_utc": clock.isoformat(),
    }:
        raise ValueError("H1 quote observation read-back disagrees with publication")
    return clock


def run_observer(root, session):
    path = checked(root / ARCHIVE / session.isoformat() / "observation.json")
    if not path.is_file():
        result = observe(root, session)
        if result["status"] == "outside_observer_window":
            return result
        publish_timed_report(path, result)
    saved = read_timed_report(path, now_utc())
    if saved is None:
        raise ValueError("The H1 quote observation publication is unavailable")
    raw, published = saved
    result = json.loads(raw)
    observed = now_utc()
    confirmation = checked(path.with_suffix(".read-back.json"))
    if not confirmation.exists():
        try:
            write_json(
                confirmation,
                {**observation_binding(path, raw), "read_back_at_utc": observed.isoformat()},
            )
        except FileExistsError:
            pass
    confirmed = confirmation_at(path, raw, published, now_utc())
    return {**result, "observation_readback_at_utc": confirmed.isoformat() if confirmed else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", required=True, type=Path)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--reconcile", action="store_true")
    args = parser.parse_args()
    try:
        root = checked(args.root.expanduser().absolute())
        if args.reconcile:
            result = reconcile(root, args.session, now_utc())
        else:
            result = run_observer(root, args.session)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
        parser.error(str(error))
    print(json.dumps(result, sort_keys=True))
    if args.reconcile:
        return 0 if result["status"] == "verified_on_time" else 3
    if result["status"] == "outside_observer_window":
        return 0
    return (
        0
        if (
            result["status"] == "quote_readback_on_time"
            and result["observation_readback_at_utc"] is not None
            and stamp(result["observation_readback_at_utc"]) <= stamp(result["deadline_utc"])
        )
        else 3
    )


if __name__ == "__main__":
    raise SystemExit(main())
