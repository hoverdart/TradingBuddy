"""Observe the local opening quote tape from an independent process."""

import argparse
from contextlib import ExitStack
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path
from time import sleep

from check_forward_coverage import DEFAULT_ROOT
from probe_alpaca_stream import (
    FEED,
    MINUTE,
    PROBE_MINUTES,
    QUOTE_FRAMES_FILE,
    QUOTE_READER_FILE,
    QUOTE_READER_SCOPE,
    opening_archive,
    opening_bounds,
)

from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import write_json

POLL_SECONDS = 0.05
READ_BYTES = 256 * 1024


def observe(root, session, *, clock=lambda: datetime.now(UTC), pause=sleep):
    opening, _ = opening_bounds(session)
    cutoff = opening + PROBE_MINUTES * MINUTE
    started = clock()
    if not opening <= started < cutoff:
        raise ValueError("Quote reader must start during the opening window")
    parent = opening_archive(root, session, PROBE_MINUTES)
    if _check(parent, collection=True) != parent:
        raise ValueError("Opening quote reader path contains a symlink")

    digest = sha256()
    pending = b""
    prefix_bytes = 0
    observed = None
    stream = None
    archive = None
    with ExitStack() as opened:
        while clock() < cutoff:
            if stream is None:
                attempts = sorted(parent.glob(f"{FEED}-*"))
                if len(attempts) > 1:
                    raise ValueError("Several opening captures are visible to the quote reader")
                if attempts:
                    (archive,) = attempts
                    tape = archive / QUOTE_FRAMES_FILE
                    if _check(tape, collection=True) != tape:
                        raise ValueError("Opening quote tape path contains a symlink")
                    try:
                        stream = opened.enter_context(tape.open("rb"))
                    except FileNotFoundError:
                        pass
            if stream is not None:
                chunk = stream.read(READ_BYTES)
                read_at = clock()
                if read_at > cutoff:
                    break
                if chunk:
                    pending += chunk
                    end = pending.rfind(b"\n") + 1
                    if end:
                        digest.update(pending[:end])
                        prefix_bytes += end
                        pending = pending[end:]
                        observed = read_at
            pause(min(POLL_SECONDS, max(0, (cutoff - clock()).total_seconds())))

    if stream is None:
        raise ValueError("Opening quote tape was never readable by the cutoff")
    return archive, {
        "scope": QUOTE_READER_SCOPE,
        "session_date_et": session.isoformat(),
        "boundary_utc": cutoff.isoformat(),
        "started_at_utc": started.isoformat(),
        "finished_at_utc": clock().isoformat(),
        "last_prefix_read_at_utc": observed.isoformat() if observed else None,
        "frames_prefix_bytes": prefix_bytes,
        "frames_prefix_sha256": digest.hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True, type=date.fromisoformat)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("The private archive root does not exist")
        archive, receipt = observe(root, args.session)
        path = archive / QUOTE_READER_FILE
        if _check(path, collection=True) != path:
            raise ValueError("Opening quote reader receipt path contains a symlink")
        write_json(path, receipt)
        print(f"Read {receipt['frames_prefix_bytes']} complete quote bytes by the cutoff")
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
