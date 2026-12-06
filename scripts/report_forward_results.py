"""Summarize the frozen forward results after the primary replay is published."""

import argparse
import json
import os
from collections import Counter
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation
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


def closed_trade_dates(name: str, account: dict, sessions: set[str]) -> set[str]:
    events = account["events"]
    closing_events = [event for event in events if "net" in event]
    dates = {event["date"] for event in closing_events}
    trade_count = account["closed_trades"]
    if (
        type(trade_count) is not int
        or len(closing_events) != len(dates)
        or len(dates) != trade_count
    ):
        raise ValueError(f"{name} closed trade dates do not reconcile")
    if not dates <= sessions:
        raise ValueError(f"{name} closed trade falls outside the registered sessions")
    unresolved_exit = any(event["reason"] == "unresolved_exit" for event in events)
    if unresolved_exit != (account["terminal"] == "unresolved_exit"):
        raise ValueError(f"{name} unresolved exit disagrees with the event ledger")
    return dates


def gate_amount(value: str | None) -> Decimal | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("Invalid amount in the frozen forward gate")
    try:
        amount = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("Invalid amount in the frozen forward gate") from error
    if not amount.is_finite():
        raise ValueError("Non-finite amount in the frozen forward gate")
    return amount


def verify_gate(name, status, account, control, success, *, combined=None):
    terminal = account["terminal"]
    if terminal is not None and (not isinstance(terminal, str) or not terminal):
        raise ValueError(f"{name} has an invalid terminal state")
    net = gate_amount(account["net"])
    net_per_trade = gate_amount(account["net_per_trade"])
    control_per_trade = gate_amount(control["net_per_trade"])
    if terminal is not None:
        expected = "risk_failed"
    elif account["closed_trades"] < 20 or control_per_trade is None:
        expected = "insufficient_trades"
    elif net is None or net_per_trade is None:
        raise ValueError(f"{name} is missing amounts required by the frozen gate")
    elif net <= 0 or net_per_trade <= control_per_trade:
        expected = "failed_profitability_or_control_gate"
    elif combined is None:
        expected = success
    else:
        combined_net = gate_amount(combined["net"])
        if combined_net is None:
            raise ValueError("Signed-volume gate is missing the combined model net")
        expected = success if net > combined_net else "failed_incremental_net_gate"
    if status != expected:
        raise ValueError(f"{name} verdict disagrees with the frozen gate (expected {expected})")


def trade_date_overlap(closed_dates: dict[str, set[str]]) -> list[str]:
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
    combined = primary["arms"]["model"]
    control = primary["arms"]["always"]
    cash = primary["arms"]["cash"]
    spy = primary["secondary_spy"]
    model_dates = {
        "Combined opening model": closed_trade_dates("Combined opening model", combined, days),
        "SPY only": closed_trade_dates("SPY only", spy["account"], days),
    }
    closed_trade_dates("Always attempt", control, days)
    closed_trade_dates("Cash", cash, days)
    verify_gate(
        "Combined opening model", primary["status"], combined, control, "passed_frozen_forward_gate"
    )
    verify_gate("SPY only", spy["status"], spy["account"], control, "passed_secondary_forward_gate")
    lines = [
        title,
        "",
        "The replay's exact bar snapshots passed provider and coverage verification.",
        *evidence,
        "",
        "The frozen gate evaluates completed-session SIP replay. A decision at the live cutoff "
        "requires separate evidence of local bar and quote arrival, followed by broker recovery "
        "verification before paper operation.",
        "",
        "| Account | Closed trades | Net | Net per trade | Terminal halt | Result |",
        "|---|---:|---:|---:|---|---|",
        account_row("Combined opening model", combined, primary["status"]),
        account_row("SPY only", spy["account"], spy["status"]),
        account_row("Always attempt", control),
        account_row("Cash", cash),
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
    model = signed["arms"]["model"]
    if signed["arms"]["always"] != control or signed["arms"]["cash"] != cash:
        raise ValueError("Signed-volume replay has different control accounts")
    model_dates["Signed volume"] = closed_trade_dates("Signed volume", model, days)
    verify_gate(
        "Signed volume", signed["status"], model, control, "met_challenger_gate", combined=combined
    )
    lines.append(account_row("Signed volume", model, signed["status"]))
    lines.extend(trade_date_overlap(model_dates))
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
