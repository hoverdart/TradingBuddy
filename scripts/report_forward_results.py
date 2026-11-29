"""Summarize the frozen forward results after the primary replay is published."""

import argparse
import json
import os
from collections import Counter
from contextlib import redirect_stdout
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from io import StringIO
from pathlib import Path
from tempfile import NamedTemporaryFile

from check_forward_coverage import check

from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256

DEFAULT_ROOT = Path.home() / "Library/Application Support/TradingBuddy-forward"
DATA = Path("data")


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


def report(root: Path) -> str:
    primary_path = root / DATA / "v1-opening-structure-prospective/final-replay.json"
    if not primary_path.is_file():
        return "The primary forward replay is pending."
    primary = json.loads(primary_path.read_text())
    if (primary["start"], primary["end"]) != ("2026-11-30", "2027-06-01"):
        raise ValueError("Primary replay does not match the frozen window")
    signed_path = root / DATA / "v1-opening-signed-volume-prospective/final-replay.json"
    cap_path = root / DATA / "v1-forward-entry-cap-sensitivity/result.json"
    lines = [
        f"# TradingBuddy forward replay · {primary['start']} to {primary['end']}",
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
    if not signed_path.is_file():
        return "\n".join([*lines, "", "Signed-volume and entry-cap comparisons are pending."])
    signed = json.loads(signed_path.read_text())
    primary_hash = sha256(primary_path)
    if signed["primary_replay_sha256"] != primary_hash:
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
    if not cap_path.is_file():
        return "\n".join([*lines, "", "Entry-cap sensitivity is pending."])
    cap = json.loads(cap_path.read_text())
    if cap["primary_sha256"] != primary_hash or cap["signed_sha256"] != sha256(signed_path):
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
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--output", type=Path, help="Publish after all results exist")
    args = parser.parse_args()
    root = args.root
    if not root.is_dir():
        parser.error(f"deployment directory does not exist: {root}")
    if args.output is None:
        print(report(root))
        return
    if not (root / DATA / "v1-forward-entry-cap-sensitivity/result.json").is_file():
        parser.error("entry-cap sensitivity is pending")
    summary = report(root)
    if not summary.startswith("# TradingBuddy") or "## Entry-cap sensitivity" not in summary:
        parser.error("the complete set of forward results is required")
    final_close = schedule("2027-06-01", "2027-06-01").close.iloc[0]
    now = datetime.now(UTC)
    if now < final_close + timedelta(minutes=20):
        parser.error("the registered forward window is still open")
    coverage_log = StringIO()
    with redirect_stdout(coverage_log):
        coverage_status = check(root, now)
    heading, body = summary.split("\n", 1)
    coverage_text = (
        "Bar coverage verification failed. Treat the strategy verdicts below as provisional."
        if coverage_status
        else "Bar coverage verification passed."
    )
    summary = f"{heading}\n\n{coverage_text}\n\n```text\n{coverage_log.getvalue()}```\n{body}"
    with NamedTemporaryFile(mode="w", dir=args.output.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(summary + "\n")
            stream.flush()
            os.fsync(stream.fileno())
            os.link(temporary, args.output)
        finally:
            temporary.unlink()


if __name__ == "__main__":
    main()
