import sys
from datetime import date
from itertools import pairwise, permutations
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_iex_quote_path_coverage as coverage  # noqa: E402
from audit_iex_quote_path_coverage import path_coverage  # noqa: E402

START = pd.Timestamp("2026-12-04T16:10:00Z")
BOOK = {"bx": "V", "bp": 100, "bs": 20, "ax": "V", "ap": 101, "as": 10}


def quote(event_ms, received_ms, **changes):
    return (
        START + pd.Timedelta(milliseconds=event_ms),
        {**BOOK, **changes},
        START + pd.Timedelta(milliseconds=received_ms),
    )


def test_path_coverage_uses_the_receipt_cutoff_and_half_open_event_window():
    records = [
        quote(750, 750),
        quote(750, 1001, bs=30),
        quote(1000, 1000),
        quote(1000, 1050),
        quote(1600, 1600),
        quote(2200, 2300),
        quote(2200, 2400, bs=40),
        quote(2800, 2900),
        quote(3999, 4001),
        quote(4500, 5000),
    ]
    first_second = path_coverage(records[:2], START, START + pd.Timedelta(seconds=1))
    assert first_second["seconds_with_unambiguous_latest_book"] == 1
    assert first_second["seconds_with_conflicting_update"] == 0

    result = path_coverage(records, START, START + pd.Timedelta(seconds=5))
    assert result == {
        "seconds": 5,
        "seconds_with_conflicting_seed": 1,
        "seconds_with_conflicting_update": 1,
        "seconds_with_unambiguous_latest_book": 5,
        "seconds_with_unambiguous_path": 1,
        "seconds_with_unusable_seed": 0,
        "seconds_with_unusable_update": 0,
        "seconds_without_visible_seed": 1,
        "seconds_without_visible_update": 1,
    }


def test_path_coverage_counts_unusable_books_and_rejects_future_event_clocks():
    end = START + pd.Timedelta(seconds=2)
    records = [quote(900, 1000, ax="P"), quote(1100, 1100)]
    result = path_coverage(records, START, end)
    assert result["seconds_with_unusable_update"] == 1
    assert result["seconds_with_unusable_seed"] == 1
    assert result["seconds_with_unambiguous_path"] == 0
    with pytest.raises(ValueError, match="receipt clock"):
        path_coverage([quote(1000, 900)], START, end)


@pytest.mark.parametrize(
    ("following_bid", "following_received", "accepted_seconds"),
    [(100, 1600, 1), (101, 1600, 0), (100, 2001, 0)],
)
def test_fixed_price_tie_requires_visible_unchanged_prices_on_both_sides(
    following_bid, following_received, accepted_seconds
):
    records = [
        quote(900, 900, bs=10, ap=102),
        quote(1100, 1150, bs=20, ap=102),
        quote(1100, 1175, bs=30, ap=102),
        quote(1500, following_received, bp=following_bid, bs=50, ap=102),
    ]

    result = path_coverage(
        records, START, START + pd.Timedelta(seconds=2), count_fixed_price_ties=True
    )

    assert result["seconds_with_unambiguous_path"] == 0
    assert result["seconds_with_path_or_bracketed_fixed_price_ties"] == accepted_seconds


@pytest.mark.parametrize(
    ("earlier", "later", "competing", "accepted"),
    [
        ({"bp": 99, "ap": 104}, {"bp": 99, "ap": 104}, {"bs": 30, "as": 15}, True),
        ({"bp": 101, "ap": 104}, {"bp": 99, "ap": 104}, {"bs": 30, "as": 15}, False),
        ({"bp": 99, "ap": 104}, {"bp": 99, "ap": 102}, {"bs": 30, "as": 15}, False),
        ({"bp": 99, "ap": 102}, {"bp": 100, "ap": 102}, {"bs": 30}, True),
        ({"bp": 99, "ap": 104}, {"bp": 99, "ap": 104}, {"bp": 101, "bs": 30}, False),
    ],
)
def test_size_only_ties_use_each_variable_sizes_price_against_both_neighbors(
    earlier, later, competing, accepted
):
    records = [
        quote(900, 900, **earlier),
        quote(1100, 1150, ap=103),
        quote(1100, 1175, **{"ap": 103, **competing}),
        quote(1500, 1600, **later),
    ]

    result = path_coverage(
        records,
        START,
        START + pd.Timedelta(seconds=2),
        count_fixed_price_ties=True,
        count_size_only_ties=True,
    )
    assert result["seconds_with_path_or_bracketed_fixed_price_ties"] == 0
    assert result["seconds_with_path_or_resolved_size_only_ties"] == accepted

    def event_change(old, new):
        return (
            (new["bp"] >= old["bp"]) * new["bs"]
            - (new["bp"] <= old["bp"]) * old["bs"]
            - (new["ap"] <= old["ap"]) * new["as"]
            + (new["ap"] >= old["ap"]) * old["as"]
        )

    if accepted:
        seed, first, second, end = (row for _, row, _ in records)
        totals = {
            sum(event_change(old, new) for old, new in pairwise((seed, *order, end)))
            for order in permutations((first, second))
        }
        assert len(totals) == 1


def test_opening_audit_waits_for_a_verified_quote_capture(tmp_path, monkeypatch):
    session = date(2026, 12, 7)
    opening, deadline = coverage.opening_bounds(session, minutes=coverage.MODEL_MINUTES)
    finished = pd.Timestamp(deadline) + pd.Timedelta(seconds=1)
    assert coverage.audit_opening(tmp_path, session, as_of=opening)["status"] == "pending"

    monkeypatch.setattr(coverage, "opening_quote_archive", lambda *args: (tmp_path, None))

    def verify(path, day, start, end, minutes, *, preflight):
        assert (path, day, start, end, minutes) == (tmp_path, session, opening, deadline, 30)
        assert not preflight
        proof = {"quote_observations": {"frames_sha256": "frame-hash"}}
        return b"", proof, finished, "proof-hash"

    monkeypatch.setattr(coverage, "verified_quote_capture", verify)
    assert coverage.audit_opening(tmp_path, session, as_of=deadline)["status"] == "pending"
    verified = coverage.audit_opening(tmp_path, session, as_of=finished)
    assert verified["status"] == "verified"
    (window,) = verified["windows"]
    assert window["frames_sha256"] == "frame-hash"
    assert window["archive_available_at_utc"] == finished.isoformat()
    assert {symbol: item["seconds"] for symbol, item in window["symbols"].items()} == {
        "SPY": 1800,
        "XLF": 1800,
    }
