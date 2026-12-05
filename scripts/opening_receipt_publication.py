"""Record when an immutable derived opening report became available locally."""

import json
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import write_json
from tradingbuddy.research.registration import publish


def checked(path: Path) -> Path:
    if _check(path, collection=True) != path:
        raise ValueError("Opening publication path contains a symlink")
    return path


def marker_for(path: Path) -> Path:
    return checked(path.with_suffix(".publication.json"))


def now_utc() -> datetime:
    return datetime.now(UTC)


def publish_timed_report(path: Path, result: dict) -> None:
    marker = marker_for(path)
    publish(checked(path), result)
    digest = sha256(path.read_bytes()).hexdigest()
    available = now_utc()
    try:
        write_json(marker, {"available_at_utc": available.isoformat(), "report_sha256": digest})
    except FileExistsError:
        previous = json.loads(marker.read_bytes())
        if (
            previous["report_sha256"] != digest
            or utc(datetime.fromisoformat(previous["available_at_utc"])) > available
        ):
            raise ValueError(
                "Existing opening publication disagrees with the report or clock"
            ) from None


def read_timed_report(path: Path, as_of: datetime) -> tuple[bytes, datetime] | None:
    """Check publication before opening the derived result, including on retries."""
    try:
        receipt = json.loads(marker_for(path).read_bytes())
    except FileNotFoundError:
        return None
    available = utc(datetime.fromisoformat(receipt["available_at_utc"]))
    if available > as_of:
        return None
    raw = checked(path).read_bytes()
    if sha256(raw).hexdigest() != receipt["report_sha256"]:
        raise ValueError("Opening publication report checksum mismatch")
    return raw, available
