"""Preserve historical HTTP receipt clocks alongside the registered active tape."""

import argparse
import gzip
import json
import os
import re
import zlib
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from importlib.metadata import version
from io import BytesIO
from pathlib import Path
from uuid import uuid4
from zoneinfo import ZoneInfo

import collect_huber_active as active

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.snapshots import sha256 as file_sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/huber-active-retrieval-receipts-v1")
EASTERN = ZoneInfo("America/New_York")
TRANSPORT = "requests_original_response_bytes"
PUBLICATION = "archive-publication.json"
PUBLICATION_FIELDS = {
    "attempt",
    "manifest_sha256",
    "tape_sha256",
    "archive_observed_at_utc",
    "observation",
}


def checked(path):
    if _check(path, collection=True) != path:
        raise ValueError("Unexpected symlink in active-interval receipt archive")
    return path


def utc_clock(value):
    stamp = datetime.fromisoformat(value)
    if stamp.utcoffset() != timedelta(0):
        raise ValueError("Active-interval receipt timestamps must be UTC")
    return stamp


class ReceiptClient:
    def __init__(self, root, client):
        self.root = root
        self.client = client
        self.attempts = {}

    def pages(self, kind, parameters):
        if kind != "quotes" or (parameters["symbols"], parameters["feed"]) != ("XLF", "sip"):
            raise ValueError("Expected the registered XLF SIP quote request")
        day = utc_clock(parameters["start"]).astimezone(EASTERN).date()
        tape = checked(self.root / active.ARCHIVE / str(day) / "pages.gz")
        manifest = checked(tape.with_name("manifest.json"))
        attempt = checked(self.root / ARCHIVE / str(day) / uuid4().hex)
        started = datetime.now(UTC)
        if utc_clock(parameters["end"]) > started:
            raise ValueError("Active-interval request precedes its completed quote window")
        publish(
            attempt / "request.json",
            {
                "session_date_et": str(day),
                "request_parameters": parameters,
                "request_started_at_utc": started.isoformat(),
                "tape_present_at_start": tape.is_file(),
                "manifest_present_at_start": manifest.is_file(),
                "transport": TRANSPORT,
                "transport_version": version("requests"),
                "sdk_version": version("alpaca-py"),
            },
        )
        self.attempts[day] = attempt.name
        previous = started
        for index, page in enumerate(self.client.pages(kind, parameters)):
            received = utc_clock(page.retrieved_at)
            if not previous <= received <= datetime.now(UTC):
                raise ValueError("Active-interval page receipt clocks are out of order")
            publish(
                attempt / f"page-{index:06d}.json",
                {
                    "retrieved_at_utc": received.isoformat(),
                    "request_parameters": page.parameters,
                    "body_sha256": sha256(page.body).hexdigest(),
                    "body_bytes": len(page.body),
                },
            )
            previous = received
            yield page


def tape_identity(path, manifest):
    count, size = manifest["pages"], manifest["bytes"]
    if type(count) is not int or type(size) is not int or not 0 < 4 * count < size <= active.LIMIT:
        raise ValueError("Invalid active-interval tape size")
    compressed = path.read_bytes()
    if sha256(compressed).hexdigest() != manifest["sha256"]:
        raise ValueError("Active-interval tape checksum disagrees")

    base = request = manifest["params"]
    identities, tokens = [], set()
    with gzip.GzipFile(fileobj=BytesIO(compressed)) as tape:
        for index in range(count):
            header = tape.read(4)
            length = int.from_bytes(header, "big")
            if len(header) != 4 or not 0 < length <= size - 4:
                raise ValueError("Invalid active-interval tape page length")
            body = tape.read(length)
            if len(body) != length:
                raise ValueError("Truncated active-interval tape page")
            size -= length + 4
            identities.append(
                {
                    "request_parameters": request,
                    "body_sha256": sha256(body).hexdigest(),
                    "body_bytes": length,
                }
            )
            token = json.loads(body)["next_page_token"]
            terminal = index == count - 1
            if terminal != (token in (None, "")):
                raise ValueError("Active-interval tape pagination disagrees")
            if not terminal:
                if not isinstance(token, str) or token in tokens:
                    raise ValueError("Invalid active-interval tape continuation token")
                tokens.add(token)
                request = {**base, "page_token": token}
        if size or tape.read(1):
            raise ValueError("Active-interval tape contains extra bytes")
    return identities


def matched_attempt(attempt, session, params, tape, now):
    meta = json.loads(checked(attempt / "request.json").read_bytes())
    if (
        meta["session_date_et"] != str(session)
        or meta["request_parameters"] != params
        or type(meta["tape_present_at_start"]) is not bool
        or (
            "manifest_present_at_start" in meta
            and type(meta["manifest_present_at_start"]) is not bool
        )
        or meta.get("transport") != TRANSPORT
        or not all(
            isinstance(meta.get(key), str) and meta[key].strip()
            for key in ("transport_version", "sdk_version")
        )
    ):
        raise ValueError("Active-interval attempt provenance disagrees")
    pages = sorted(attempt.glob("page-*.json"))
    if len(pages) != len(tape):
        return None
    previous = utc_clock(meta["request_started_at_utc"])
    if not utc_clock(params["end"]) <= previous <= now:
        raise ValueError("Active-interval request start disagrees with the archive clock")
    receipts = []
    for index, (path, expected) in enumerate(zip(pages, tape, strict=True)):
        record = json.loads(checked(path).read_bytes())
        received = utc_clock(record.pop("retrieved_at_utc"))
        if path.name != f"page-{index:06d}.json" or record != expected:
            return None
        if not previous <= received <= now:
            raise ValueError("Active-interval receipt clocks disagree with the attempt")
        receipts.append(received.isoformat())
        previous = received
    return {"attempt": attempt.name, **meta, "page_receipts_utc": receipts}


def validate_publication(marker, manifest_hash, tape_hash, attempt, now):
    available = utc_clock(marker["archive_observed_at_utc"])
    if (
        marker["manifest_sha256"] != manifest_hash
        or marker["tape_sha256"] != tape_hash
        or marker["observation"] not in {"collection", "recovery"}
        or attempt is None
        or attempt.get("manifest_present_at_start") is not False
        or not utc_clock(attempt["page_receipts_utc"][-1]) <= available <= now
    ):
        return {"status": "unverified"}
    return {"status": "verified", **marker}


def publication_receipt(evidence, manifest_hash, tape_hash, matches, now):
    path = checked(evidence / PUBLICATION)
    if not path.is_file():
        return {"status": "unrecorded"}
    marker = json.loads(path.read_bytes())
    if not isinstance(marker, dict) or marker.keys() != PUBLICATION_FIELDS:
        return {"status": "unverified"}
    attempt = next((row for row in matches if row["attempt"] == marker["attempt"]), None)
    return validate_publication(marker, manifest_hash, tape_hash, attempt, now)


def publication_at(root, session, params, as_of):
    """Verify a visible publication marker against its one linked HTTP attempt."""
    evidence = checked(root / ARCHIVE / str(session))
    marker_path = checked(evidence / PUBLICATION)
    if not marker_path.is_file():
        return {"status": "unrecorded"}
    raw = marker_path.read_bytes()
    marker = json.loads(raw)
    if not isinstance(marker, dict) or marker.keys() != PUBLICATION_FIELDS:
        return {"status": "unverified"}
    observed = utc_clock(marker["archive_observed_at_utc"])
    if observed > as_of:
        return {"status": "after_audit_clock"}
    attempt_id = marker["attempt"]
    if not isinstance(attempt_id, str) or not re.fullmatch(r"[0-9a-f]{32}", attempt_id):
        raise ValueError("Invalid active-interval publication attempt ID")
    folder = checked(root / active.ARCHIVE / str(session))
    manifest_raw = checked(folder / "manifest.json").read_bytes()
    manifest = json.loads(manifest_raw)
    manifest_hash = sha256(manifest_raw).hexdigest()
    if (
        manifest_hash != marker["manifest_sha256"]
        or manifest.get("status") == "exceeds_limit"
        or manifest["params"] != params
        or manifest["sha256"] != marker["tape_sha256"]
    ):
        return {"status": "unverified"}
    identities = tape_identity(checked(folder / "pages.gz"), manifest)
    attempt = matched_attempt(checked(evidence / attempt_id), session, params, identities, as_of)
    result = validate_publication(marker, manifest_hash, manifest["sha256"], attempt, as_of)
    if result["status"] == "verified":
        result["terminal_http_page_received_at_utc"] = attempt["page_receipts_utc"][-1]
        result["publication_receipt_sha256"] = sha256(raw).hexdigest()
    return result


def audit(root, session):
    now = datetime.now(UTC)
    day = str(session)
    folder = checked(root / active.ARCHIVE / day)
    manifest_path = checked(folder / "manifest.json")
    report = {
        "scope": "huber_active_historical_http_receipts",
        "session_date_et": day,
        "original_market_quote_receipt_times": "unknown",
        "status": "archive_pending",
        "archive_publication": {"status": "unrecorded"},
    }
    if not manifest_path.is_file():
        return report

    raw = manifest_path.read_bytes()
    manifest = json.loads(raw)
    if manifest.get("status") == "exceeds_limit":
        return {
            **report,
            "status": "exceeds_limit",
            "archive_publication": {"status": "not_applicable"},
        }

    evidence = checked(root / ARCHIVE / day)
    tape = checked(folder / "pages.gz")
    attempts = [checked(p.parent) for p in sorted(evidence.glob("*/request.json"))]
    if not attempts:
        status = "unverified" if checked(evidence / PUBLICATION).is_file() else "unrecorded"
        return {
            **report,
            "status": "retrieval_receipts_unknown",
            "archive_publication": {"status": status},
        }

    identities = tape_identity(tape, manifest)
    matches = []
    for attempt in attempts:
        match = matched_attempt(attempt, session, manifest["params"], identities, now)
        if match is not None:
            matches.append(match)
    manifest_hash = sha256(raw).hexdigest()
    if raw != manifest_path.read_bytes():
        raise ValueError("Active-interval manifest changed during verification")
    return {
        **report,
        "status": "verified" if matches else "no_matching_attempt",
        "manifest_sha256": manifest_hash,
        "tape_sha256": manifest["sha256"],
        "matching_attempts": sorted(matches, key=lambda record: record["request_started_at_utc"]),
        "archive_publication": publication_receipt(
            evidence, manifest_hash, manifest["sha256"], matches, now
        ),
    }


def sync_directory(directory):
    descriptor = os.open(directory, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def retain_publication(root, session, report, current_attempt):
    if report["archive_publication"]["status"] != "unrecorded":
        return report
    if report["status"] != "verified":
        return report
    matches = [
        row for row in report["matching_attempts"] if row.get("manifest_present_at_start") is False
    ]
    if not matches:
        return report
    current = next((row for row in matches if row["attempt"] == current_attempt), None)
    linked = current or matches[-1]
    archive = checked(root / active.ARCHIVE / str(session))
    evidence = checked(root / ARCHIVE / str(session))
    for directory in (archive, archive.parent):
        sync_directory(directory)
    if file_sha256(checked(archive / "manifest.json")) != report["manifest_sha256"]:
        raise ValueError("Active-interval manifest changed before recording publication")
    observed = datetime.now(UTC)
    if observed < utc_clock(linked["page_receipts_utc"][-1]):
        raise ValueError("Active-interval publication clock precedes its HTTP receipts")
    marker = {
        "attempt": linked["attempt"],
        "manifest_sha256": report["manifest_sha256"],
        "tape_sha256": report["tape_sha256"],
        "archive_observed_at_utc": observed.isoformat(),
        "observation": "collection" if current is not None else "recovery",
    }
    publish(checked(evidence / PUBLICATION), marker)
    sync_directory(evidence)
    sync_directory(evidence.parent)
    return {**report, "archive_publication": {"status": "verified", **marker}}


def collect(root, now, client_factory):
    import fcntl

    client = None

    def instrumented_client():
        nonlocal client
        client = ReceiptClient(root, client_factory())
        return client

    tape_root = checked(root / active.ARCHIVE)
    if any(path.is_symlink() for path in tape_root.rglob("*")):
        raise ValueError("Unexpected symlink in active-interval tape archive")
    receipt_root = checked(root / ARCHIVE)
    receipt_root.mkdir(mode=0o700, parents=True, exist_ok=True)
    with checked(receipt_root / "collection.lock").open("ab") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        active.collect(root, now, instrumented_client)
        attempts = client.attempts if client is not None else {}
        pending = {
            date.fromisoformat(folder.name)
            for folder in receipt_root.glob("????-??-??")
            if not checked(folder / PUBLICATION).is_file()
            and checked(tape_root / folder.name / "manifest.json").is_file()
        }
        results = []
        for day in sorted(attempts.keys() | pending):
            report = audit(root, day)
            old_status = report["archive_publication"]["status"]
            report = retain_publication(root, day, report, attempts.get(day))
            if day in attempts or old_status != report["archive_publication"]["status"]:
                results.append(report)
        return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=active.DEFAULT_ROOT)
    parser.add_argument(
        "--audit", type=date.fromisoformat, help="Check saved receipts without fetching"
    )
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing forward archive")
        if args.audit is not None:
            results = [audit(root, args.audit)]
        else:
            results = collect(
                root, datetime.now(UTC), lambda: HistoricalClient(Credentials.from_environment())
            )
        for report in results:
            print(json.dumps(report, sort_keys=True))
        return 3 if any(r["status"] == "no_matching_attempt" for r in results) else 0
    except (OSError, EOFError, KeyError, RuntimeError, TypeError, ValueError, zlib.error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    raise SystemExit(main())
