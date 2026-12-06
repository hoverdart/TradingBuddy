import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from audit_iex_quote_market_conditions import summarize  # noqa: E402
from opening_quote_clock import quote_clock  # noqa: E402


def test_second_sampling_respects_receipts_and_withholds_a_conflicting_book():
    opening = pd.Timestamp("2026-12-04T16:10:00Z")

    def at(milliseconds):
        return opening + pd.Timedelta(milliseconds=milliseconds)

    def quote(event, bid, ask):
        return {
            "T": "q",
            "S": "XLF",
            "t": at(event).isoformat(),
            "bx": "V",
            "bp": bid,
            "bs": 10,
            "ax": "V",
            "ap": ask,
            "as": 10,
        }

    sequence = [
        (200, [quote(100, 99, 101)]),
        (1001, [quote(900, 100, 100)]),
        (3000, [quote(3000, 99, 101)]),
        (3300, [quote(3200, 99, 101), quote(3200, 98, 102)]),
    ]
    raw = b"".join(
        (
            json.dumps({"received_at": at(stamp).isoformat(), "raw": json.dumps(rows)}) + "\n"
        ).encode()
        for stamp, rows in sequence
    )
    projection = quote_clock(
        raw,
        opening=opening,
        minutes=1,
        started=opening,
        finished=at(60_000),
        subscriptions=[opening],
        continuous=True,
        allowed_channels={"q"},
        mixed_frames=(),
        expected_frame_count=len(sequence),
        sample_by_second=True,
    )
    assert len(projection["cutoffs"]) == 60
    windows = projection["cutoffs"][:4]
    assert [row["symbols"]["XLF"].get("spread_bps") for row in windows] == ["200", "0", "0", None]
    description = summarize(windows)
    assert description["XLF"] == {
        "second_boundaries": 4,
        "book_states": {"two_sided_quote": 3, "conflicting_quotes": 1},
        "event_age_ns": {"count": 3, "p50": "1100000000", "p95": "2100000000", "max": "2100000000"},
        "spread_bps": {"count": 3, "p50": "0", "p95": "200", "max": "200"},
    }
    assert description["SPY"] == {
        "second_boundaries": 4,
        "book_states": {"no_visible_quote": 4},
        "event_age_ns": {"count": 0},
        "spread_bps": {"count": 0},
    }
