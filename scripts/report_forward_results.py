"""Summarize the frozen forward results after the primary replay is published."""

import argparse
import json
import os
from collections import Counter
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from io import StringIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from check_forward_health import (
    BAR_ARCHIVE,
    FORWARD_SESSION_COUNT,
    archive_path,
    forward_bar_snapshot,
    verify_forward_bar_snapshot,
)

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters

DEFAULT_ROOT = Path.home() / "Library/Application Support/TradingBuddy-forward"
DATA = Path("data")
WINDOW = ("2026-11-30", "2027-06-01")
SYMBOLS = ("XLF", "SPY")


def dollars(value: str | None) -> str:
    if value is None:
        return "—"
    amount = Decimal(value)
    sign = "−" if amount < 0 else "+" if amount > 0 else ""
    return f"{sign}${abs(amount):.2f}"


def account_row(name: str, account: dict, gate: str = "—") -> str:
    return (
        "| "
        + " | ".join(
            (
                name,
                str(account["closed_trades"]),
                dollars(account["net"]),
                dollars(account["net_per_trade"]),
                account["terminal"] or "None",
                gate.replace("_", " "),
            )
        )
        + " |"
    )


def trade_date_overlap(accounts: dict[str, dict]) -> list[str]:
    closed_dates = {}
    for name, account in accounts.items():
        closing_events = [event for event in account["events"] if "net" in event]
        dates = {event["date"] for event in closing_events}
        if not len(closing_events) == len(dates) == account["closed_trades"]:
            raise ValueError(f"{name} closed trade dates do not reconcile")
        closed_dates[name] = dates
    counts = Counter(date for dates in closed_dates.values() for date in dates)
    shared = {date for date, count in counts.items() if count > 1}
    return [
        "",
        "## Model trade-date overlap",
        "",
        f"Distinct dates across all model closes total {len(counts)}, "
        f"with {len(shared)} shared by at least two models.",
        "",
        "| Model | Closed-trade dates | Shared dates | Dates unique to this model |",
        "|---|---:|---:|---:|",
        *(
            f"| {name} | {len(dates)} | {len(dates & shared)} | {len(dates - shared)} |"
            for name, dates in closed_dates.items()
        ),
    ]


def read_result(root: Path, name: str) -> tuple[dict, str] | None:
    path = root / DATA / name
    if _check(path, collection=True) != path:
        raise ValueError(f"Unexpected symlink in forward replay result: {name}")
    try:
        raw = path.read_bytes()
    except FileNotFoundError:
        return None
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected a report object in {name}")
    return parsed, sha256(raw).hexdigest()


def verify_result_archive(root: Path, calendar, checksums: dict, now: datetime) -> bool:
    try:
        archive_path(root, BAR_ARCHIVE)
    except (OSError, ValueError) as error:
        print(f"Bar archive path verification failed: {error}")
        return False
    verified = rows = 0
    for session, timing in calendar.iterrows():
        day = session.date().isoformat()
        for symbol in SYMBOLS:
            try:
                path, checksum = forward_bar_snapshot(root, day, symbol)
                if checksum != checksums[symbol][day]:
                    raise ValueError("snapshot checksum differs from the one used by replay")
                count, received = verify_forward_bar_snapshot(
                    path, checksum, bar_parameters(symbol, "sip", day, day), day, timing.close
                )
                if received > now:
                    raise ValueError("snapshot receipt follows the report verification clock")
            except (OSError, ValueError, KeyError, TypeError) as error:
                print(f"{day} {symbol} {error}")
                continue
            rows += count
            verified += 1
    expected = len(SYMBOLS) * len(calendar)
    print(
        f"{verified}/{expected} replay snapshots verified against provider responses ({rows} rows)"
    )
    return verified == expected


def pending(lines: list[str], message: str, require_complete: bool) -> str:
    if require_complete:
        raise ValueError(message)
    return "\n".join([*lines, message])


def report(root: Path, *, now: datetime | None = None, require_complete: bool = False) -> str:
    root = _check(root, collection=True)
    now = datetime.now(UTC) if now is None else now
    calendar = schedule(*WINDOW)
    if len(calendar) != FORWARD_SESSION_COUNT:
        raise ValueError("Forward calendar no longer matches the registration")
    if now < calendar.close.iloc[-1] + timedelta(minutes=20):
        if require_complete:
            raise ValueError("The registered forward window is still open.")
        return "The primary forward replay is pending."

    primary_result = read_result(root, "v1-opening-structure-prospective/final-replay.json")
    if primary_result is None:
        return pending([], "The primary forward replay is pending.", require_complete)
    primary, primary_hash = primary_result
    days = {session.date().isoformat() for session in calendar.index}
    checksums = primary["snapshot_checksums"]
    if (
        (primary["start"], primary["end"]) != WINDOW
        or not isinstance(checksums, dict)
        or set(checksums) != set(SYMBOLS)
        or any(not isinstance(rows, dict) or rows.keys() != days for rows in checksums.values())
    ):
        raise ValueError("Primary replay does not match the frozen window and snapshot grid")
    coverage_log = StringIO()
    with redirect_stdout(coverage_log):
        archive_matches = verify_result_archive(root, calendar, checksums, now)
    title = f"# TradingBuddy forward replay · {primary['start']} to {primary['end']}"
    evidence = ["", "```text", coverage_log.getvalue().rstrip(), "```"]
    if not archive_matches:
        message = "Forward replay summary withheld because the bar archive could not be verified."
        diagnostic = "\n".join([title, "", message, *evidence])
        if require_complete:
            raise ValueError(diagnostic)
        return diagnostic
    lines = [
        title,
        "",
        "The replay's exact bar snapshots passed provider and coverage verification.",
        *evidence,
        "",
        "| Account | Closed trades | Net | Net per trade | Terminal halt | Result |",
        "|---|---:|---:|---:|---|---|",
        account_row("Combined opening model", primary["arms"]["model"], primary["status"]),
        account_row(
            "SPY only", primary["secondary_spy"]["account"], primary["secondary_spy"]["status"]
        ),
        account_row("Always attempt", primary["arms"]["always"]),
        account_row("Cash", primary["arms"]["cash"]),
    ]
    signed_result = read_result(root, "v1-opening-signed-volume-prospective/final-replay.json")
    if signed_result is None:
        return pending(
            [*lines, ""], "Signed-volume and entry-cap comparisons are pending.", require_complete
        )
    signed, signed_hash = signed_result
    if (
        signed["primary_replay_sha256"] != primary_hash
        or (signed["start"], signed["end"]) != WINDOW
        or signed["snapshot_checksums"] != checksums
    ):
        raise ValueError("Signed-volume replay references a different primary result")
    lines.append(account_row("Signed volume", signed["arms"]["model"], signed["status"]))
    lines.extend(
        trade_date_overlap(
            {
                "Combined opening model": primary["arms"]["model"],
                "SPY only": primary["secondary_spy"]["account"],
                "Signed volume": signed["arms"]["model"],
            }
        )
    )
    cap_result = read_result(root, "v1-forward-entry-cap-sensitivity/result.json")
    if cap_result is None:
        return pending([*lines, ""], "Entry-cap sensitivity is pending.", require_complete)
    cap, cap_hash = cap_result
    if cap["primary_sha256"] != primary_hash or cap["signed_sha256"] != signed_hash:
        raise ValueError("Entry-cap sensitivity references different frozen results")
    lines += [
        "",
        "## Entry-cap sensitivity",
        "",
        "| Model | Lower-cap net | Change in net | Change in closed trades | Terminal halt |",
        "|---|---:|---:|---:|---|",
    ]
    for key, label in (("combined", "Combined opening model"), ("signed_volume", "Signed volume")):
        arm = cap["arms"][key]
        lines.append(
            f"| {label} | {dollars(arm['at_mark']['net'])} | {dollars(arm['net_delta'])} | "
            f"{arm['trade_count_delta']:+d} | {arm['at_mark']['terminal'] or 'None'} |"
        )
    lines += [
        "",
        "## Replay artifacts",
        "",
        "| Artifact | SHA-256 |",
        "|---|---|",
        f"| Primary replay | `{primary_hash}` |",
        f"| Signed-volume replay | `{signed_hash}` |",
        f"| Entry-cap sensitivity | `{cap_hash}` |",
    ]
    return "\n".join(lines)


def publish_report(path: Path, summary: str) -> None:
    path = path.absolute()
    if _check(path, collection=True) != path:
        raise ValueError("Unexpected symlink in forward replay summary path")
    contents = (summary + "\n").encode()
    with NamedTemporaryFile(dir=path.parent) as stream:
        stream.write(contents)
        stream.flush()
        os.fsync(stream.fileno())
        try:
            os.link(stream.name, path)
        except FileExistsError:
            if path.is_symlink() or path.read_bytes() != contents:
                raise ValueError(
                    "Existing forward replay summary differs from the verified report"
                ) from None
    directory = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(directory)
    finally:
        os.close(directory)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--output", type=Path, help="Publish after all results exist")
    args = parser.parse_args()
    root = args.root
    if not root.is_dir():
        parser.error(f"deployment directory does not exist: {root}")
    try:
        summary = report(root, require_complete=args.output is not None)
        if args.output is not None:
            publish_report(args.output, summary)
    except (OSError, ValueError, KeyError, TypeError) as error:
        parser.error(str(error))
    if args.output is None:
        print(summary)


if __name__ == "__main__":
    main()
