"""Measure historical SIP bar coverage after two scheduled NYSE Arca resumptions."""

import argparse
import json
from datetime import date
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_halt_resumption import ROOT as NOTICE_ARCHIVE
from audit_halt_resumption import checked_archive, load_notices
from check_forward_coverage import DEFAULT_ROOT
from check_sector_data_pilot import archived_response_bytes, decode_archived_pages, market_rows

from buddycore.contracts import Bar
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.features import FIVE_MINUTES, MINUTE
from tradingbuddy.research.alpaca_trade_window import utc_timestamp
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


def audit(notices_root, archive, client):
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
        raw = archived_response_bytes(path, "bars", request, client)
        response = json.loads(raw)
        pages = list(decode_archived_pages(response, path.name, "bars", request))
        clocks = [utc_timestamp(page["retrieved_at_utc"]) for page in response["pages"]]
        if clocks[0] < closing or clocks != sorted(clocks):
            raise ValueError("Historical bar response clocks disagree with the completed session")
        rows = market_rows(pages, "bars", symbols=(symbol,))[symbol]
        results.append(
            {
                "session_date_et": day,
                "symbol": symbol,
                "halt_at_utc": notice.halt_at.isoformat(),
                "scheduled_trade_resumption_utc": notice.trade_at.isoformat(),
                "nasdaq_rss_sha256": rss_hash,
                "bar_archive_sha256": sha256(raw).hexdigest(),
                "bar_pages": len(pages),
                "bar_records": len(rows),
                "first_historical_response_at_utc": clocks[0].isoformat(),
                "last_historical_response_at_utc": clocks[-1].isoformat(),
                **warmup_coverage(
                    rows,
                    opening=opening,
                    closing=closing,
                    halt=notice.halt_at,
                    scheduled_resume=notice.trade_at,
                ),
            }
        )
    return {
        "scope": "historical_sip_bars_at_scheduled_arca_halt_resumptions",
        "original_status_and_bar_receipt_times": "unobserved",
        "cases": results,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        archive = _check(root / ARCHIVE, collection=True)
        if not root.is_dir() or archive != root / ARCHIVE:
            raise ValueError("Expected an existing private archive root without archive symlinks")
        client = HistoricalClient(Credentials.from_environment()) if args.fetch else None
        notices_root = _check(Path(__file__).resolve().parents[1] / NOTICE_ARCHIVE, collection=True)
        report = audit(notices_root, archive, client)
        publish(checked_archive(archive, "coverage.json"), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
