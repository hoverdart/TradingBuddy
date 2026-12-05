"""Measure historical SIP bar coverage after two scheduled NYSE Arca resumptions."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_halt_resumption import ROOT as NOTICE_ARCHIVE
from audit_halt_resumption import checked_archive, load_notices
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import archived_response_bytes, decode_archived_pages, market_rows
from compare_delayed_sip_trades import SipTradeHistory, history_index, history_request

from buddycore.contracts import Bar
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.features import FIVE_MINUTES, MINUTE
from tradingbuddy.research.alpaca_trade_window import tape_b_updates, utc_timestamp
from tradingbuddy.research.registration import publish
from tradingbuddy.research.resumed_wick_warmup import REQUIRED_CANDLES

ARCHIVE = Path("data/quarantine/arca-halt-warmup-v1")
# The two previously cross-checked NYSE Arca cases, selected from the notices.
CASES = {date(2026, 12, 2): "DMXU", date(2026, 12, 3): "DGZ"}


def warmup_coverage(rows, *, opening, closing, halt, scheduled_resume):
    if not opening <= halt < scheduled_resume < closing:
        raise ValueError("Expected a halt and scheduled resumption within one regular session")
    expected = pd.date_range(opening, closing, freq=MINUTE, inclusive="left")
    stamps = pd.DatetimeIndex([stamp for stamp, _ in rows])
    if (
        not stamps.is_unique
        or not stamps.is_monotonic_increasing
        or not stamps.isin(expected).all()
    ):
        raise ValueError("Expected unique, ordered bars on the requested regular-session grid")

    usable = set()
    for stamp, row in rows:
        bar = Bar(
            start=stamp,
            end=stamp + MINUTE,
            open=row["o"],
            high=row["h"],
            low=row["l"],
            close=row["c"],
            volume=row["v"],
        )
        if bar.volume > 0:
            usable.add(stamp)

    start = opening + (scheduled_resume - opening).ceil(FIVE_MINUTES)
    end = start + REQUIRED_CANDLES * FIVE_MINUTES
    paused = expected[(expected >= halt) & (expected + MINUTE <= scheduled_resume)]
    warmup = expected[(expected >= start) & (expected < end)]
    missing = warmup.difference(usable)
    uninterrupted_through = missing[0] if len(missing) else min(end, closing)
    return {
        "first_whole_candle_start_utc": start.isoformat(),
        "seven_candle_end_utc": end.isoformat(),
        "session_close_utc": closing.isoformat(),
        "full_minutes_inside_scheduled_pause": len(paused),
        "usable_minutes_inside_scheduled_pause": sum(stamp in usable for stamp in paused),
        "warmup_minutes_inside_session": len(warmup),
        "usable_warmup_minutes": len(warmup) - len(missing),
        "missing_or_zero_volume_warmup_minutes_utc": [stamp.isoformat() for stamp in missing],
        "initial_complete_candles": int(
            max(uninterrupted_through - start, pd.Timedelta(0)) // FIVE_MINUTES
        ),
        "seven_candles_covered": end <= closing and not len(missing),
    }


def read_history(path, kind, request, client, *, completed_at):
    raw = archived_response_bytes(path, kind, request, client)
    response = json.loads(raw)
    pages = list(decode_archived_pages(response, path.name, kind, request))
    clocks = [utc_timestamp(page["retrieved_at_utc"]) for page in response["pages"]]
    if clocks[0] < completed_at or clocks != sorted(clocks):
        raise ValueError(f"Historical {kind} response clocks disagree with the completed interval")
    rows = market_rows(pages, kind, symbols=(request["symbols"],))[request["symbols"]]
    return rows, {
        "archive_sha256": sha256(raw).hexdigest(),
        "pages": len(pages),
        "records": len(rows),
        "first_historical_response_at_utc": clocks[0].isoformat(),
        "last_historical_response_at_utc": clocks[-1].isoformat(),
    }


def missing_bar_trade_coverage(rows, missing, *, start, end):
    trades = history_index(rows, start, end)
    by_minute = defaultdict(list)
    for stamp, terms in trades.values():
        by_minute[stamp.floor("min")].append(terms)

    minutes = {}
    for timestamp in missing:
        reports = by_minute[pd.Timestamp(timestamp)]
        if not reports:
            status = "no_trade_reports"
        elif all("I" in report.conditions for report in reports):
            status = "odd_lot_only"
        else:
            status = "other_conditions_present"
        minutes[timestamp] = {
            "status": status,
            "trade_reports": len(reports),
            "price_and_volume_updating_reports": sum(
                report.shares > 0 and tape_b_updates("B", report.conditions)[1]
                for report in reports
            ),
            "condition_counts": dict(
                Counter(code for report in reports for code in report.conditions)
            ),
        }
    return {
        "missing_bar_minutes_by_trade_evidence": dict(
            Counter(row["status"] for row in minutes.values())
        ),
        "missing_bar_minutes_with_price_and_volume_updates": sum(
            row["price_and_volume_updating_reports"] > 0 for row in minutes.values()
        ),
        "missing_bar_minutes": minutes,
    }


def audit(notices_root, archive, client, *, include_trade_evidence=False, trade_client=None):
    results = []
    for session, symbol in CASES.items():
        notices, rss_hash = load_notices(notices_root, session)
        matches = [
            row for row in notices if (row.symbol, row.market, row.reason) == (symbol, "P", "M")
        ]
        if len(matches) != 1 or matches[0].trade_at is None:
            raise ValueError(
                f"Expected one dated Arca volatility pause with a trade schedule for {symbol}"
            )
        notice = matches[0]
        day = session.isoformat()
        request = bar_parameters(symbol, "sip", day, day)
        opening = pd.Timestamp(request["start"])
        closing = pd.Timestamp(request["end"]) + pd.Timedelta(nanoseconds=1)
        path = checked_archive(archive, f"{symbol}-{day}-bars.json")
        rows, evidence = read_history(path, "bars", request, client, completed_at=closing)
        result = {
            "session_date_et": day,
            "symbol": symbol,
            "halt_at_utc": notice.halt_at.isoformat(),
            "scheduled_trade_resumption_utc": notice.trade_at.isoformat(),
            "nasdaq_rss_sha256": rss_hash,
            "bar_archive_sha256": evidence["archive_sha256"],
            "bar_pages": evidence["pages"],
            "bar_records": evidence["records"],
            "first_historical_response_at_utc": evidence["first_historical_response_at_utc"],
            "last_historical_response_at_utc": evidence["last_historical_response_at_utc"],
            **warmup_coverage(
                rows,
                opening=opening,
                closing=closing,
                halt=notice.halt_at,
                scheduled_resume=notice.trade_at,
            ),
        }
        if include_trade_evidence:
            start = pd.Timestamp(result["first_whole_candle_start_utc"])
            end = min(closing, pd.Timestamp(result["seven_candle_end_utc"]))
            trade_request = {**history_request(start, end), "symbols": symbol}
            trade_path = checked_archive(archive, f"{symbol}-{day}-warmup-trades.json")
            trades, trade_proof = read_history(
                trade_path, "trades", trade_request, trade_client, completed_at=end
            )
            result["trade_evidence"] = {
                "response": trade_proof,
                **missing_bar_trade_coverage(
                    trades,
                    result["missing_or_zero_volume_warmup_minutes_utc"],
                    start=start,
                    end=end,
                ),
            }
        results.append(result)
    report = {
        "scope": "historical_sip_bars_at_scheduled_arca_halt_resumptions",
        "original_status_and_bar_receipt_times": "unobserved",
        "cases": results,
    }
    if include_trade_evidence:
        report["scope"] = "historical_sip_bars_and_trades_at_scheduled_arca_halt_resumptions"
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--trade-evidence", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        archive = _check(root / ARCHIVE, collection=True)
        if not root.is_dir() or archive != root / ARCHIVE:
            raise ValueError("Expected an existing private archive root without archive symlinks")
        credentials = Credentials.from_environment() if args.fetch else None
        client = HistoricalClient(credentials) if credentials else None
        trade_client = SipTradeHistory(credentials) if credentials and args.trade_evidence else None
        notices_root = _check(Path(__file__).resolve().parents[1] / NOTICE_ARCHIVE, collection=True)
        report = audit(
            notices_root,
            archive,
            client,
            include_trade_evidence=args.trade_evidence,
            trade_client=trade_client,
        )
        filename = "trade-condition-coverage.json" if args.trade_evidence else "coverage.json"
        publish(checked_archive(archive, filename), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
