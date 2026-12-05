"""Audit SPY calendar and close evidence for a proposed month-turn study."""

import argparse
import json
from collections import Counter
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_approved_replay_clock import SPLITS, context_snapshot
from audit_expiration_close_auctions import read_pages
from audit_sector_close_auctions import arca_close, closing_rows
from audit_sector_high_coverage import day_label
from audit_spy_official_close_coverage import ARCHIVE as PRIOR_ARCHIVE
from audit_spy_official_close_coverage import official_close_evidence
from audit_spy_volatility_inputs import SOURCE, SYMBOL
from observe_opening_auction_receipt import historical_auction_pages
from probe_sector_quote_clock import checked_path
from spy_arca_close_marks import arca_mark_comparison, first_minute_arca_records

from tradingbuddy.config import parse_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.approved_replay import HISTORICAL_BAR_AVAILABILITY
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-month-turn-coverage-v1")
PRIOR_CLOSE_SHA256 = "80bddd4b1f128040527073dce8a6f25bcdbee50a07e437c66270ece3576c8e95"
MINUTE = pd.Timedelta(minutes=1)
REGULAR_LENGTH = 390 * MINUTE
HORIZON = 4
CONTROL_LAG = HORIZON + 1


class AuctionHistory:
    def __init__(self, credentials):
        self.credentials = credentials

    def pages(self, kind, request):
        if kind != "auctions" or any(request.get(key) != value for key, value in SOURCE.items()):
            raise ValueError("Expected a SIP SPY auction request")
        return historical_auction_pages(request, self.credentials)


def window(sessions, index):
    entry, exit_ = sessions[index], sessions[index + HORIZON]
    return {
        "entry_session_et": entry.Index.date().isoformat(),
        "exit_session_et": exit_.Index.date().isoformat(),
        "entry_close_utc": entry.close.isoformat(),
        "exit_close_utc": exit_.close.isoformat(),
        "elapsed_seconds": int((exit_.close - entry.close).total_seconds()),
        "shortened_exposure_sessions_et": [
            row.Index.date().isoformat()
            for row in sessions[index + 1 : index + HORIZON + 1]
            if row.close - row.open < REGULAR_LENGTH
        ],
    }


def month_turn_pairs(start, end):
    padded_start = (pd.Timestamp(start) - pd.Timedelta(days=14)).date().isoformat()
    padded_end = (pd.Timestamp(end) + pd.Timedelta(days=31)).date().isoformat()
    sessions = list(schedule(padded_start, padded_end).itertuples())
    pairs = {}
    for index in range(1, len(sessions) - CONTROL_LAG - HORIZON + 1):
        day, following = sessions[index].Index, sessions[index + 1].Index
        if day.month == following.month or not start <= day.date().isoformat() <= end:
            continue
        turn = window(sessions, index - 1)
        control = window(sessions, index - 1 + CONTROL_LAG)
        paired = start <= turn["entry_session_et"] and control["exit_session_et"] <= end
        pairs[day.date().isoformat()] = {
            "status": "within_scope" if paired else "crosses_scope_boundary",
            "turn": turn,
            "control": control,
        }
    return pairs


def final_minutes(frame, closes):
    expected = {close - MINUTE: (day, close) for day, close in closes.items()}
    matches = frame.loc[frame.event_time.isin(expected)]
    coverage = {day: False for day in closes}
    for start, rows in matches.groupby("event_time"):
        day, close = expected[start]
        if len(rows) != 1:
            continue
        row = rows.iloc[0]
        coverage[day] = bool(
            row.session_date == day
            and row.regular_session
            and row.bar_start == start
            and row.bar_end == close == row.available_at
            and row.availability_basis == HISTORICAL_BAR_AVAILABILITY
        )
    return coverage


def summarize(pairs, observations):
    counts = Counter()
    for pair in pairs.values():
        counts[pair["status"]] += 1
        if pair["status"] != "within_scope":
            continue
        windows = (pair["turn"], pair["control"])
        if pair["turn"]["elapsed_seconds"] != pair["control"]["elapsed_seconds"]:
            counts["different_elapsed_time"] += 1
        if any(item["shortened_exposure_sessions_et"] for item in windows):
            counts["has_shortened_exposure_session"] += 1
        marks = []
        for item in windows:
            item["entry_evidence"] = observations[item["entry_session_et"]]
            item["exit_evidence"] = observations[item["exit_session_et"]]
            marks.extend((item["entry_evidence"], item["exit_evidence"]))
        for field in marks[0]:
            if all(mark[field] for mark in marks):
                counts[f"paired_{field}"] += 1
    return {"counts": dict(counts), "month_end_sessions": pairs}


def close_marks(closing_status, official_events):
    return {
        "arca_closing_trade": closing_status == "present",
        "arca_official_close_event": len(official_events) == 1,
    }


def prior_coverage(root):
    raw = checked_path(root / PRIOR_ARCHIVE / "coverage-v2.json").read_bytes()
    if sha256(raw).hexdigest() != PRIOR_CLOSE_SHA256:
        raise ValueError("Changed archived SPY close coverage")
    sessions = json.loads(raw)["sessions"]
    span = {"start": min(sessions), "end": max(sessions)}
    observations = {
        day: close_marks(
            row["closing_trade_status"],
            row["official_close_first_minute_events_utc"] + row["official_close_later_events_utc"],
        )
        for day, row in sessions.items()
    }
    return {
        "dates": span,
        "source_sha256": PRIOR_CLOSE_SHA256,
        **summarize(month_turn_pairs(**span), observations),
    }


def modern_auction_rows(root, start, end, credentials):
    calendar = schedule(start, end)
    closes = {row.Index.date().isoformat(): row.close for row in calendar.itertuples()}
    through = day_label(pd.Timestamp(end) + pd.Timedelta(days=1)) - pd.Timedelta(nanoseconds=1)
    request = {
        **SOURCE,
        "start": day_label(pd.Timestamp(start)).isoformat(),
        "end": through.isoformat(),
    }
    client = AuctionHistory(credentials) if credentials else None
    path = checked_path(root / ARCHIVE / "approved-auctions.json")
    pages, evidence = read_pages(path, "auctions", request, through, client)
    rows = closing_rows(pages, closes, symbols=(SYMBOL,))[SYMBOL]
    return closes, rows, evidence


def modern_close_marks(root, start, end, credentials):
    closes, rows, evidence = modern_auction_rows(root, start, end, credentials)
    observations = {}
    for day, close in closes.items():
        records = rows.get(day, [])
        status, _, _ = arca_close(records, close)
        official = official_close_evidence(records, close, None)
        observations[day] = close_marks(
            status,
            official["official_close_first_minute_events_utc"]
            + official["official_close_later_events_utc"],
        )
    return closes, observations, evidence


def approved_bounds(root):
    raw = _check(root / "configs/experiment_v0.yaml").read_bytes()
    config = parse_config(raw)
    bounds = {
        split: {key: str(config["date_splits"][split][key]) for key in ("start", "end")}
        for split in SPLITS
    }
    return bounds, sha256(raw).hexdigest()


def audit(root, credentials=None):
    bounds, config_hash = approved_bounds(root)
    start = min(span["start"] for span in bounds.values())
    end = max(span["end"] for span in bounds.values())
    closes, auction_marks, evidence = modern_close_marks(root, start, end, credentials)
    splits = {}
    for split, span in bounds.items():
        frame, _, proof = context_snapshot(root / "data", split, span)
        split_closes = {
            day: close for day, close in closes.items() if span["start"] <= day <= span["end"]
        }
        observations = {
            day: {**auction_marks[day], "scheduled_final_minute": present}
            for day, present in final_minutes(frame, split_closes).items()
        }
        splits[split] = {
            "dates": span,
            "bar_source": proof,
            **summarize(month_turn_pairs(**span), observations),
        }
    return {
        "scope": "spy_month_turn_calendar_and_close_coverage",
        "symbol": SYMBOL,
        "feed": "sip",
        "original_market_receipt_times": "unknown",
        "sessions_held": HORIZON,
        "control_entry_lag_sessions": CONTROL_LAG,
        "experiment_config_sha256": config_hash,
        "prior_auction_coverage": prior_coverage(root),
        "approved_auction_source": evidence,
        "approved_splits": splits,
    }


def audit_close_mark_identity(root, credentials=None):
    bounds, config_hash = approved_bounds(root)
    start = min(span["start"] for span in bounds.values())
    end = max(span["end"] for span in bounds.values())
    closes, rows, evidence = modern_auction_rows(root, start, end, credentials)
    splits = {}
    for split, span in bounds.items():
        pairs = {}
        pair_counts, relation_counts = Counter(), Counter()
        for month_end, pair in month_turn_pairs(**span).items():
            if pair["status"] != "within_scope":
                continue
            marks = {}
            for window_name in ("turn", "control"):
                for endpoint in ("entry", "exit"):
                    day = pair[window_name][f"{endpoint}_session_et"]
                    close = closes[day]
                    comparison = arca_mark_comparison(
                        first_minute_arca_records(rows.get(day, []), close)
                    )
                    marks[f"{window_name}_{endpoint}"] = {"session_date_et": day, **comparison}
                    relation_counts[comparison["price_relation"]] += 1
            pair_counts["calendar_pairs"] += 1
            if all(row["closing_trade"]["status"] == "unique" for row in marks.values()):
                pair_counts["all_four_have_unique_closing_trade"] += 1
            if all(row["official_close"]["status"] == "unique" for row in marks.values()):
                pair_counts["all_four_have_unique_official_close"] += 1
            if all(row["price_relation"] == "agree" for row in marks.values()):
                pair_counts["all_four_prices_agree"] += 1
            pairs[month_end] = marks
        splits[split] = {
            "pairs": pairs,
            "pair_counts": dict(pair_counts),
            "endpoint_price_relations": dict(relation_counts),
        }
    return {
        "scope": "spy_month_turn_first_minute_arca_close_marks",
        "symbol": SYMBOL,
        "feed": "sip",
        "original_market_receipt_times": "unknown",
        "experiment_config_sha256": config_hash,
        "approved_auction_source": evidence,
        "approved_splits": splits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--fetch", action="store_true", help="retrieve the missing SIP auction archive"
    )
    parser.add_argument(
        "--close-mark-identity",
        action="store_true",
        help="compare first-minute Arca closing trades and official-close records",
    )
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        credentials = Credentials.from_environment() if args.fetch else None
        if args.close_mark_identity:
            filename = "close-mark-identity.json"
            report = audit_close_mark_identity(root, credentials)
        else:
            filename = "coverage.json"
            report = audit(root, credentials)
        publish(checked_path(root / ARCHIVE / filename), report)
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
