"""Compare fixed-clock forward quote and bar prices after the full window."""

import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from statistics import median

import numpy as np
import pandas as pd
from collect_forward_quotes import ARCHIVE as QUOTE_ARCHIVE
from collect_forward_quotes import WINDOWS

from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters, read_snapshot
from tradingbuddy.data.snapshots import verify_snapshot, write_json
from tradingbuddy.strategies.mandate import sell_fee

BAR_ARCHIVE = Path("data/quarantine/opening-structure-prospective")
RESULT = Path("data/v1-forward-calendar-quote-benchmark/result.json")
DELAYS = (250, 1000)
SPREAD_BPS = Decimal("1.9536973722766455")


def quotes_at(folder: Path, mark: pd.Timestamp) -> tuple[str | None, dict]:
    complete = []
    for path in folder.glob("quotes-XLF-*"):
        marker = path / "manifest.json"
        if marker.is_file():
            manifest = json.loads(marker.read_text())
            if manifest["status"] == "complete" and manifest["record_count"] > 0:
                complete.append(path)
    if not complete:
        return None, {}
    (path,) = complete
    end = mark + timedelta(seconds=5)
    manifest = verify_snapshot(path)
    params = manifest["request_parameters"]
    if (
        params["start"] != mark.isoformat()
        or params["end"] != end.isoformat()
        or manifest["symbol"] != "XLF"
        or manifest["feed"] != "sip"
    ):
        raise ValueError(f"Quote snapshot provenance mismatch: {path}")
    raw = read_snapshot(path)
    fields = ["bid", "ask", "bid_size", "ask_size"]
    ticks = raw.loc[
        raw.event_time.ge(mark) & raw.event_time.lt(end), ["event_time", *fields]
    ].drop_duplicates()
    ticks = ticks.sort_values("event_time")
    valid = (
        ~ticks.event_time.duplicated(keep=False)
        & np.isfinite(ticks[fields]).all(axis=1)
        & ticks.bid.gt(0)
        & ticks.ask.ge(ticks.bid)
        & ticks.bid_size.gt(0)
        & ticks.ask_size.gt(0)
    )
    result = {}
    for delay in DELAYS:
        target = mark + pd.Timedelta(milliseconds=delay)
        position = ticks.event_time.searchsorted(target)
        if (
            position < len(ticks)
            and valid.iloc[position]
            and ticks.event_time.iloc[position] - target <= pd.Timedelta(milliseconds=750)
        ):
            row = ticks.iloc[position]
            result[delay] = Decimal(str(row.bid)), Decimal(str(row.ask))
    return manifest["checksum"], result


def bar_net(root: Path, day: str, marks: list[pd.Timestamp]) -> tuple[str | None, Decimal | None]:
    folder = root / BAR_ARCHIVE / day / "XLF"
    marker = folder / "snapshot.json"
    if not marker.is_file():
        return None, None
    record = json.loads(marker.read_text())
    path = root / record["path"]
    if path.resolve().parent != folder.resolve():
        raise ValueError(f"Unexpected bar snapshot path: {path}")
    manifest = verify_snapshot(path)
    if manifest["checksum"] != record["checksum"] or manifest[
        "request_parameters"
    ] != bar_parameters("XLF", "sip", day, day):
        raise ValueError(f"Bar snapshot provenance mismatch: {path}")
    bars = read_snapshot(path)
    bars = bars.loc[bars.regular_session].set_index("bar_end")
    sample = bars.reindex(marks)
    if not (sample.volume.gt(0) & sample.available_at.le(sample.index)).all():
        return manifest["checksum"], None
    rate = (SPREAD_BPS / 2 + 5) / 10000
    buy = Decimal(str(sample.high.iloc[0])) * (1 + rate)
    sale = Decimal(str(sample.low.iloc[1])) * (1 - rate)
    return manifest["checksum"], sale - buy - sell_fee(sale, 1)


def evaluate(root: Path, now: datetime) -> bool:
    calendar = schedule("2026-11-30", "2027-06-01")
    if len(calendar) != 126:
        raise ValueError("Forward calendar no longer matches the registration")
    if now < calendar.close.iloc[-1] + timedelta(minutes=20):
        print("Waiting for the calendar-forward quote window to complete")
        return False

    full = calendar[calendar.close - calendar.open == timedelta(minutes=390)]
    dates = []
    missing = []
    for day, session in full.iterrows():
        key = day.date().isoformat()
        marks = [session.open + WINDOWS[role][0] for role in ("entry", "exit")]
        checksum, adverse = bar_net(root, key, marks)
        entry, exit_quote = (
            quotes_at(root / QUOTE_ARCHIVE / key / role, mark)
            for role, mark in zip(("entry", "exit"), marks, strict=True)
        )
        if checksum is None or entry[0] is None or exit_quote[0] is None:
            missing.append(key)
            continue
        results = {}
        if adverse is not None:
            for delay in DELAYS:
                if delay not in entry[1] or delay not in exit_quote[1]:
                    continue
                entry_bid, ask = entry[1][delay]
                bid, exit_ask = exit_quote[1][delay]
                row = {
                    "midpoint_move": (bid + exit_ask - entry_bid - ask) / 2,
                    "adverse_bar_net": adverse,
                }
                for bps in (0, 2, 5):
                    rate = Decimal(bps) / 10000
                    sale = bid * (1 - rate)
                    row[f"display_net_{bps}_bps"] = sale - ask * (1 + rate) - sell_fee(sale, 1)
                row["display_minus_bar"] = row["display_net_0_bps"] - adverse
                results[str(delay)] = row
        dates.append(
            {
                "date": key,
                "bar_checksum": checksum,
                "entry_checksum": entry[0],
                "exit_checksum": exit_quote[0],
                "comparisons": results,
            }
        )

    if missing:
        print(f"Waiting for benchmark snapshots on: {', '.join(missing)}")
        return False

    summary = {}
    for delay in map(str, DELAYS):
        rows = [day["comparisons"][delay] for day in dates if delay in day["comparisons"]]
        summary[delay] = {"paired_dates": len(rows)}
        if rows:
            summary[delay]["metrics"] = {
                metric: {
                    "sum": sum(row[metric] for row in rows),
                    "median": median(row[metric] for row in rows),
                }
                for metric in rows[0]
            }
    payload = json.loads(
        json.dumps({"full_dates": len(dates), "summary": summary, "dates": dates}, default=str)
    )
    destination = root / RESULT
    if destination.exists():
        if json.loads(destination.read_text()) != payload:
            raise ValueError("Existing benchmark differs from the current archive")
    else:
        destination.parent.mkdir(parents=True, exist_ok=True)
        write_json(destination, payload)
    print(json.dumps(payload["summary"]))
    return True


if __name__ == "__main__":
    evaluate(Path.cwd(), datetime.now(UTC))
