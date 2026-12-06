"""Re-request a retained XLF active tape without replacing its original archive."""

import argparse
import fcntl
import json
import zlib
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import collect_huber_active as active
import collect_huber_active_receipts as receipts
from check_forward_health import active_request, due_sessions

from tradingbuddy.data.alpaca import Credentials, HistoricalClient


def recheck(root, session, now, client_factory):
    due = due_sessions(now).iloc[1:]
    due = due[due.close - due.open == timedelta(minutes=390)]
    timing = due.loc[due.index.date == session]
    if len(timing) != 1:
        raise ValueError("The registered active interval is not due for this session")
    params = active_request(timing.iloc[0])
    directory = receipts.checked(root / receipts.ARCHIVE)
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    with receipts.checked(directory / "collection.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        archive = receipts.checked(root / active.ARCHIVE / str(session))
        manifest_path = receipts.checked(archive / "manifest.json")
        manifest_raw = manifest_path.read_bytes()
        manifest = json.loads(manifest_raw)
        if manifest.get("status") == "exceeds_limit" or manifest["params"] != params:
            raise ValueError("Expected a retained tape for the registered active request")
        tape_path = receipts.checked(archive / "pages.gz")
        expected = receipts.tape_identity(tape_path, manifest)
        before = receipts.audit(root, session)
        if before["status"] == "verified":
            return {**before, "recheck_status": "matching_receipts_already_saved"}

        client = receipts.ReceiptClient(root, client_factory())
        size, count = 0, 0
        for page in client.pages("quotes", params):
            size += 4 + len(page.body)
            count += 1
            if size > active.LIMIT:
                break
        if (
            manifest_path.read_bytes() != manifest_raw
            or receipts.file_sha256(tape_path) != manifest["sha256"]
        ):
            raise ValueError("The original active tape changed during historical recheck")

        result = receipts.audit(root, session)
        attempt = client.attempts[session]
        matched = next(
            (item for item in result.get("matching_attempts", ()) if item["attempt"] == attempt),
            None,
        )
        status = (
            "byte_cap_reached"
            if size > active.LIMIT
            else ("byte_for_byte_match" if matched is not None else "different_response")
        )
        return {
            **result,
            "recheck_status": status,
            "recheck_attempt": attempt,
            "archived_page_count": len(expected),
            "rechecked_page_count": count,
            "original_manifest_sha256": sha256(manifest_raw).hexdigest(),
        }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sessions", nargs="+", type=date.fromisoformat)
    parser.add_argument("--root", default=active.DEFAULT_ROOT, type=Path)
    args = parser.parse_args()
    root = receipts.checked(args.root.expanduser().absolute())
    if not root.is_dir():
        parser.error("Expected the private forward archive directory")
    now = datetime.now(UTC)
    exit_code = 0
    for session in sorted(set(args.sessions)):
        try:
            result = recheck(
                root, session, now, lambda: HistoricalClient(Credentials.from_environment())
            )
        except (
            OSError,
            EOFError,
            KeyError,
            RuntimeError,
            TypeError,
            ValueError,
            zlib.error,
        ) as error:
            result = {
                "session_date_et": str(session),
                "recheck_status": "failed",
                "reason": str(error),
            }
        print(json.dumps(result, sort_keys=True), flush=True)
        if result["recheck_status"] not in {
            "byte_for_byte_match",
            "matching_receipts_already_saved",
        }:
            exit_code = 3
    return exit_code


if __name__ == "__main__":
    raise SystemExit(main())
