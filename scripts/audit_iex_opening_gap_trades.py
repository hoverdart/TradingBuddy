"""Check trade evidence for each symbol's first unavailable IEX opening minute."""

import argparse
import json
from collections import Counter
from datetime import timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_approved_feed_coverage import ARCHIVE, SPLITS, scoped_iex_frames
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import archived_pages, market_rows, positive
from compare_delayed_sip_trades import StockTradeHistory

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.evaluation import load_approved_replay_inputs
from tradingbuddy.research.registration import publish

MINUTE = pd.Timedelta(minutes=1)


class IexOpeningTradeHistory(StockTradeHistory):
    feed = "iex"

    def pages(self, kind, parameters):
        start, end = (pd.Timestamp(parameters[key]) for key in ("start", "end"))
        if (
            parameters.get("symbols") not in {"XLF", "SPY"}
            or parameters.get("asof") != "-"
            or parameters.get("sort") != "asc"
            or start.utcoffset() != timedelta(0)
            or end.utcoffset() != timedelta(0)
            or start != start.floor("min")
            or end != start + MINUTE - pd.Timedelta(nanoseconds=1)
        ):
            raise ValueError("Expected a single exact UTC minute of IEX trades for XLF or SPY")
        return super().pages(kind, parameters)


def first_unusable_each_day(frame, calendar, *, minutes=35):
    regular = frame.loc[frame.regular_session]
    recorded = pd.DatetimeIndex(regular.event_time)
    usable = pd.DatetimeIndex(regular.loc[regular.volume.gt(0), "event_time"])
    samples = []
    for day, timing in calendar.iterrows():
        opening = pd.date_range(timing.open, periods=minutes, freq="min")
        if not (opening[-1] < timing.close):
            raise ValueError("Session too short for the declared opening window")
        missing = opening.difference(usable)
        if len(missing):
            event = missing[0]
            samples.append((day.date().isoformat(), event, event in recorded))
    return samples


def trade_conditions(rows, minute):
    flags = Counter()
    previous = minute
    for event, row in rows:
        codes = row["c"]
        if (
            not previous <= event < minute + MINUTE
            or row["x"] != "V"
            or not isinstance(codes, list)
            or not all(isinstance(code, str) for code in codes)
        ):
            raise ValueError("Trade record disagrees with the IEX opening-minute request")
        previous = event
        flags["odd_lot" if "I" in codes else "other"] += 1

    if not rows:
        label = "no_trades"
    elif not flags["other"]:
        label = "odd_lot_only"
    else:
        label = "other_conditions_present"
    return label, flags["odd_lot"], flags["other"]


def read_pages(path, kind, request, client):
    safe = _check(path, collection=True)
    if safe != path:
        raise ValueError("Trade diagnostic path must stay in its archive")
    pages = list(archived_pages(safe, kind, request, client, parse_float=Decimal))
    rows = market_rows(pages, kind, symbols=(request["symbols"],))
    raw = safe.read_bytes()
    receipts = [page["retrieved_at_utc"] for page in json.loads(raw)["pages"]]
    timestamps = [pd.Timestamp(receipt) for receipt in receipts]
    window_close = pd.Timestamp(request["end"]).floor("min") + MINUTE
    if any(
        timestamp.utcoffset() != timedelta(0) or timestamp < window_close
        for timestamp in timestamps
    ) or timestamps != sorted(timestamps):
        raise ValueError("Invalid historical opening-minute page receipts")
    return rows[request["symbols"]], {
        "archive_sha256": sha256(raw).hexdigest(),
        "historical_page_receipts_utc": receipts,
    }


def minute_parameters(symbol, minute):
    return {
        "symbols": symbol,
        "feed": "iex",
        "start": minute.isoformat(),
        "end": (minute + MINUTE - pd.Timedelta(nanoseconds=1)).isoformat(),
        "asof": "-",
        "sort": "asc",
        "limit": 10000,
    }


def audit_minute(folder, symbol, day, minute, present, clients):
    request = minute_parameters(symbol, minute)
    rows, evidence = read_pages(
        folder / f"{symbol}-trades.json", "trades", request, clients["trades"]
    )
    status, odd_lot, other = trade_conditions(rows, minute)
    result = {
        "session_date_et": day,
        "minute_utc": minute.isoformat(),
        "bar_present_in_original_snapshot": present,
        "trade_status": status,
        "record_count": len(rows),
        "odd_lot_records": odd_lot,
        "other_trade_records": other,
        "trades": evidence,
    }
    if other:
        params = bar_parameters(symbol, "iex", day, day)
        params.update(start=request["start"], end=request["start"])
        bars, recheck = read_pages(
            folder / f"{symbol}-bar-recheck.json", "bars", params, clients["bars"]
        )
        if len(bars) > 1 or any(stamp != minute for stamp, _ in bars):
            raise ValueError("Unexpected records in the exact-minute bar recheck")
        result["bar_recheck"] = {
            **recheck,
            "record_count": len(bars),
            "positive_volume_bar": bool(bars and bars[0][1]["v"] > 0),
        }
    return result


def audit(repo, archive, clients):
    coverage = archive / "both.json"
    if _check(coverage, collection=True) != coverage:
        raise ValueError("Freeze a verified coverage report before opening-gap diagnosis")
    raw = coverage.read_bytes()
    prior_report = json.loads(raw)
    if prior_report["scope"] != "approved_dates_historical_minute_coverage":
        raise ValueError("Use the approved same-calendar coverage report")
    report = {
        "scope": "first_unusable_iex_minute_within_first_35_per_symbol_and_session",
        "coverage_report_sha256": sha256(raw).hexdigest(),
        "splits": {},
    }
    for split in SPLITS:
        prior = prior_report["splits"][split]
        approved = load_approved_replay_inputs(
            split, config_dir=repo / "configs", data_dir=repo / "data"
        )
        start, end = str(approved.start), str(approved.end)
        frames, evidence = scoped_iex_frames(repo, archive, split, start, end)
        if (
            prior["approved_dates"] != {"start": start, "end": end}
            or prior["sources"]["iex"] != evidence
        ):
            raise ValueError("IEX source snapshots disagree with the retained coverage")
        calendar = schedule(start, end)
        result = {}
        for symbol, frame in frames.items():
            sample = first_unusable_each_day(frame, calendar)
            expected = {
                day
                for day, item in prior["coverage"]["iex"][symbol]["sessions"].items()
                if not item["first_35"]
            }
            if {day for day, _, _ in sample} != expected:
                raise ValueError("Opening gap sample disagrees with the retained coverage dates")
            rows = [
                audit_minute(
                    archive / "opening-gap-trades" / split / day,
                    symbol,
                    day,
                    minute,
                    present,
                    clients,
                )
                for day, minute, present in sample
            ]
            result[symbol] = {
                "sampled_windows": len(rows),
                "trade_status_counts": dict(Counter(row["trade_status"] for row in rows)),
                "positive_volume_bars_on_recheck": sum(
                    row.get("bar_recheck", {}).get("positive_volume_bar", False) for row in rows
                ),
                "receipts": rows,
            }
        report["splits"][split] = result
    return report


def full_day_rechecks(archive, trade_report, trade_report_path, client):
    coverage_raw = (archive / "both.json").read_bytes()
    if sha256(coverage_raw).hexdigest() != trade_report["coverage_report_sha256"]:
        raise ValueError("Session recheck requires the coverage used by the opening-gap audit")
    coverage = json.loads(coverage_raw)
    cases = []
    for split, symbols in trade_report["splits"].items():
        by_symbol = coverage["splits"][split]["coverage"]["iex"]
        paired_sessions = by_symbol["paired"]["sessions"]
        approved_days = sorted(paired_sessions)
        candidate_days = {
            row["session_date_et"]
            for result in symbols.values()
            for row in result["receipts"]
            if row["other_trade_records"] and not row["bar_recheck"]["positive_volume_bar"]
        }
        for day in sorted(candidate_days):
            if any(
                by_symbol[symbol]["sessions"][day]["missing_usable_minutes"]
                != paired_sessions[day]["expected_minutes"]
                for symbol in symbols
            ):
                continue
            position = approved_days.index(day)
            nearby = approved_days[max(0, position - 1) : position + 2]
            case = {"split": split, "gap_session_et": day, "sessions": {}}
            for check_day in nearby:
                case["sessions"][check_day] = {}
                for symbol in symbols:
                    path = archive / "session-rechecks" / split / check_day / f"{symbol}.json"
                    request = bar_parameters(symbol, "iex", check_day, check_day)
                    rows, receipt = read_pages(path, "bars", request, client)
                    left, right = (pd.Timestamp(request[key]) for key in ("start", "end"))
                    stamps = [stamp for stamp, _ in rows]
                    if stamps != sorted(set(stamps)) or any(
                        not left <= stamp <= right or stamp != stamp.floor("min")
                        for stamp in stamps
                    ):
                        raise ValueError("Unexpected bar grid in the regular-session recheck")
                    case["sessions"][check_day][symbol] = {
                        **receipt,
                        "record_count": len(rows),
                        "positive_volume_bar_count": sum(positive(row["v"]) for _, row in rows),
                        "usable_minutes_in_original_snapshot": (
                            paired_sessions[check_day]["expected_minutes"]
                            - by_symbol[symbol]["sessions"][check_day]["missing_usable_minutes"]
                        ),
                    }
            cases.append(case)
    return {
        "scope": "regular_session_iex_bar_recheck_for_paired_full_session_gaps",
        "trade_report_sha256": sha256(trade_report_path.read_bytes()).hexdigest(),
        "cases": cases,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fetch", action="store_true", help="Collect absent historical receipts")
    parser.add_argument(
        "--recheck-sessions",
        action="store_true",
        help="Recheck paired full-session gaps that had non-odd-lot trade evidence",
    )
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        archive = _check(root / ARCHIVE, collection=True)
        if archive != root / ARCHIVE or not archive.is_dir():
            raise ValueError("Use the existing private feed-coverage archive")
        credentials = Credentials.from_environment() if args.fetch else None
        clients = {
            "trades": IexOpeningTradeHistory(credentials) if credentials else None,
            "bars": HistoricalClient(credentials) if credentials else None,
        }
        report = audit(Path(__file__).resolve().parents[1], archive, clients)
        output = archive / "opening-gap-trades.json"
        if _check(output, collection=True) != output:
            raise ValueError("Diagnostic result must remain in the feed-coverage archive")
        publish(output, report)
        if args.recheck_sessions:
            sessions = full_day_rechecks(archive, report, output, clients["bars"])
            session_output = archive / "opening-gap-session-rechecks.json"
            if _check(session_output, collection=True) != session_output:
                raise ValueError("Session recheck must remain in the feed-coverage archive")
            publish(session_output, sessions)
    except (OSError, RuntimeError, TypeError, KeyError, ValueError) as error:
        parser.error(str(error))
    for split, scopes in report["splits"].items():
        for symbol, value in scopes.items():
            print(split, symbol, json.dumps({k: v for k, v in value.items() if k != "receipts"}))
    if args.recheck_sessions:
        for case in sessions["cases"]:
            for day, symbols in case["sessions"].items():
                counts = {
                    symbol: result["positive_volume_bar_count"]
                    for symbol, result in symbols.items()
                }
                print(case["split"], case["gap_session_et"], day, json.dumps(counts))


if __name__ == "__main__":
    main()
