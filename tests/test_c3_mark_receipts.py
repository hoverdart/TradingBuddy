import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.data.snapshots import fetch_snapshot, verify_snapshot

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_c3_historical_trade_counts as historical_counts  # noqa: E402
import audit_c3_mark_receipts as c3  # noqa: E402
import audit_c3_quote_cadence as cadence  # noqa: E402
import audit_iex_queue_coverage as queues  # noqa: E402
import audit_iex_quote_order as order  # noqa: E402
import audit_iex_spread_units as spreads  # noqa: E402
import c3_opening_trade_counts as trade_counts  # noqa: E402
import check_c3_action_receipts as actions  # noqa: E402
import observe_c3_late_iex_quotes as late_stream  # noqa: E402
import observe_c3_opening_counts as opening_counts  # noqa: E402
import reconcile_c3_late_quotes as reconciliation  # noqa: E402
from probe_alpaca_stream import CAPTURE_START_FILE, opening_archive  # noqa: E402


def test_quote_order_preserves_same_clock_conflicts_and_their_local_visibility():
    start = pd.Timestamp("2026-12-04T16:10:00Z")
    book = {"bp": 100, "bs": 20, "bx": "V", "ap": 101, "as": 15, "ax": "V"}

    def record(event, received, **changes):
        return (
            start + pd.Timedelta(milliseconds=event),
            {**book, **changes},
            start + pd.Timedelta(milliseconds=received),
        )

    result = order.quote_order(
        [
            record(10, 15),
            record(10, 16),
            record(20, 25),
            record(10, 25, bs=25),
            record(20, 25, ap=102),
            record(30, 32, ap=100),
            record(10, 35, bs=25),
            record(40, 41),
        ]
    )
    assert result == {
        "distinct_event_timestamps": 4,
        "counts": {
            "quote_records": 8,
            "conflicting_timestamps_initially_with_one_visible_book": 1,
            "conflicting_timestamps_price_or_venue": 1,
            "conflicting_timestamps_sizes_only": 1,
            "conflicting_timestamps_with_distinct_first_receipt_times": 1,
            "older_event_at_later_receipt_time": 1,
            "older_event_at_same_receipt_time": 1,
            "repeated_books_at_same_event_time": 2,
            "unusable_single_book_timestamps": 1,
            "usable_single_book_timestamps": 1,
        },
    }
    with pytest.raises(ValueError, match="quote event or receipt clock is invalid"):
        order.quote_order([record(20, 19)])


def test_queue_size_coverage_uses_only_quotes_visible_at_each_second_boundary():
    start = pd.Timestamp("2026-12-04T20:29:00Z")
    book = {"bp": 100, "bs": 20, "bx": "V", "ap": 101, "as": 15, "ax": "V"}

    def record(event_ms, receipt_ms, **changes):
        return (
            start + pd.Timedelta(milliseconds=event_ms),
            {**book, **changes},
            (start + pd.Timedelta(milliseconds=receipt_ms)).to_pydatetime(),
        )

    records = [
        record(750, 1000),
        record(1000, 1000, ap=100),
        record(2100, 2200),
        record(2100, 2900, bs=40),
        record(3500, 3600),
        record(4600, 5001),
    ]
    result = queues.queue_coverage(records, start, start + pd.Timedelta(seconds=5))
    assert result["quote_receipts_by_minute_cutoff"] == 5
    assert result["boundary_status_counts"] == {
        "current_second": 2,
        "earlier_second": 1,
        "unusable_quote": 1,
        "conflicting_quotes": 1,
    }
    assert result["largest_usable_event_age_ns"] == 1_500_000_000


def test_displayed_size_grid_preserves_earliest_duplicate_receipt_for_unsorted_input():
    start = pd.Timestamp("2026-12-04T20:29:00Z")
    end = start + pd.Timedelta(seconds=2)
    event = start + pd.Timedelta(milliseconds=50)
    early = start + pd.Timedelta(milliseconds=100)
    book = {"bp": 100, "bs": 20, "bx": "V", "ap": 101, "as": 15, "ax": "V"}
    records = [(event, book, early + pd.Timedelta(milliseconds=10)), (event, book, early)]
    count, grid = queues.boundary_books(iter(records), start, end)
    assert count == 2
    assert grid[0][0]["first_receipt_at_utc"] == early.isoformat()
    assert queues.boundary_books(reversed(records), start, end) == (count, grid)


def test_spread_units_keep_price_agreements_and_exclude_unavailable_or_invalid_books():
    start = pd.Timestamp("2026-12-04T20:29:00Z")
    cutoff = start + pd.Timedelta(seconds=6)
    book = {"bp": 100, "bs": 20, "bx": "V", "ap": Decimal("100.01"), "as": 15, "ax": "V"}

    def record(event_ms, receipt_ms, **changes):
        return (
            start + pd.Timedelta(milliseconds=event_ms),
            {**book, **changes},
            start + pd.Timedelta(milliseconds=receipt_ms),
        )

    records = [
        record(1100, 1200),
        record(1100, 1900, bs=40),
        record(3100, 3200, ap=100),
        record(4100, 4200),
        record(4100, 4300, ap=Decimal("100.02")),
        record(5100, 5200, bp=500, ap=Decimal("500.005")),
        record(5900, 6001),
    ]
    result = spreads.summarize_spreads(queues.receipt_grid(records, start, cutoff))
    assert result == {
        "boundary_statuses": {
            "conflicting_quotes": 1,
            "no_visible_quote": 1,
            "two_sided_quote": 3,
            "unusable_quote": 1,
        },
        "price_agreements_despite_full_book_conflicts": 2,
        "measured_boundaries_carried_from_an_earlier_second": 1,
        "measured_boundaries_with_both_prices_on_penny_grid": 2,
        "spread_width_counts_by_cents": {"0.5": 1, "1": 2},
        "median_midpoint_spread_bps": "0.999950",
    }


def test_spread_comparison_uses_matched_seconds_and_distinguishes_ties():
    start = pd.Timestamp("2026-12-04T16:10:00Z")
    cutoff = start + pd.Timedelta(seconds=4)
    book = {"bs": 20, "bx": "V", "as": 15, "ax": "V"}

    def samples(quotes):
        records = []
        for second, bid, ask in quotes:
            event = start + pd.Timedelta(seconds=second, milliseconds=10)
            receipt = event + pd.Timedelta(milliseconds=10)
            records.append((event, {**book, "bp": bid, "ap": Decimal(ask)}, receipt))
        return spreads.spread_samples(queues.receipt_grid(records, start, cutoff))

    result = spreads.paired_spreads(
        {
            "XLF": samples([(0, 100, "100.01"), (2, 100, "100.02")]),
            "SPY": samples([(1, 500, "500.02"), (3, 500, "500.01")]),
        }
    )
    assert result == {
        "paired_usable_boundaries": 3,
        "paired_boundaries_with_both_events_in_current_second": 0,
        "narrower_spread_by_cents": {"XLF": 1, "SPY": 1, "tie": 1},
        "narrower_spread_by_midpoint_bps": {"SPY": 3},
        "strictly_opposite_rankings": 1,
    }


def test_effective_tick_spreads_use_the_same_eligible_boundaries_for_both_ranks():
    start = pd.Timestamp("2026-12-07T14:30:00Z")
    cutoff = start + pd.Timedelta(seconds=3)
    book = {"bs": 20, "bx": "V", "as": 15, "ax": "V"}

    def grid(levels):
        records = []
        for second, (bid, ask) in enumerate(levels):
            event = start + pd.Timedelta(seconds=second, milliseconds=10)
            row = {**book, "bp": Decimal(bid), "ap": Decimal(ask)}
            records.append((event, row, event + pd.Timedelta(milliseconds=10)))
        return queues.receipt_grid(records, start, cutoff)

    result = spreads.compare_grids(
        {
            "XLF": grid([("50", "50.01"), ("50", "50.01"), ("0.995", "1.005")]),
            "SPY": grid([("500", "500.01"), ("500.005", "500.015"), ("500", "500.01")]),
        },
        increments={"XLF": Decimal("0.005"), "SPY": Decimal("0.01")},
    )
    symbols = result["symbols"]
    assert symbols["XLF"]["effective_tick_spreads"] == {
        "tick_statuses_for_usable_quotes": {"measured": 2, "price_below_one_dollar": 1},
        "spread_width_counts_by_effective_ticks": {"2": 2},
    }
    assert symbols["SPY"]["effective_tick_spreads"] == {
        "tick_statuses_for_usable_quotes": {"measured": 2, "price_off_assigned_grid": 1},
        "spread_width_counts_by_effective_ticks": {"1": 2},
    }
    assert result["paired_spreads"]["narrower_spread_by_cents"] == {"tie": 3}
    assert result["paired_effective_tick_spreads"] == {
        "paired_usable_boundaries": 1,
        "paired_boundaries_with_both_events_in_current_second": 1,
        "narrower_spread_by_effective_ticks": {"SPY": 1},
        "narrower_spread_by_midpoint_bps": {"SPY": 1},
        "strictly_opposite_rankings": 0,
    }


def test_queue_history_comparison_waits_for_terminal_page(tmp_path, monkeypatch):
    session = date(2026, 12, 3)
    start, cutoff = (pd.Timestamp(stamp) for stamp in late_stream.bounds(session))
    first_page = cutoff + timedelta(minutes=20)
    terminal_page = first_page + timedelta(milliseconds=1)
    event = start + pd.Timedelta(milliseconds=900)
    book = {
        "t": event.isoformat(),
        "bp": 100,
        "bs": 20,
        "bx": "V",
        "ap": 101,
        "as": 15,
        "ax": "V",
    }

    class History:
        def pages(self, kind, request):
            yield Page(
                json.dumps({"quotes": {"SPY": [book]}, "next_page_token": "next"}).encode(),
                {},
                request,
                first_page.isoformat(),
            )
            yield Page(
                json.dumps({"quotes": {}, "next_page_token": None}).encode(),
                {},
                {**request, "page_token": "next"},
                terminal_page.isoformat(),
            )

    archive = reconciliation.historical_archive(tmp_path, session)
    reconciliation.history_rows(archive, "SPY", start, cutoff, cutoff, History())
    source = {
        "transport_status": "verified",
        "finished_at_utc": (cutoff + timedelta(seconds=12)).isoformat(),
        "frames_sha256": "fixture",
        "in_window_event_after_receipt_conflicts": 0,
    }
    records = [(event, book, (start + timedelta(milliseconds=1001)).to_pydatetime())]
    monkeypatch.setattr(late_stream, "read_window", lambda *_: (source, records))
    assert queues.audit(tmp_path, session, history_as_of=first_page)["history_comparison"] == {
        "status": "pending"
    }
    complete = queues.audit(tmp_path, session, history_as_of=terminal_page)["history_comparison"]
    assert complete["status"] == "verified"
    assert complete["boundary_comparison_counts"] == {
        "different_book_availability": 1,
        "same_event_and_books": 59,
    }
    (difference,) = complete["differences"]
    assert difference["boundary_utc"] == (start + timedelta(seconds=1)).isoformat()
    assert difference["stream"]["status"] == "no_visible_quote"
    assert difference["historical_event_only"]["status"] == "two_sided_quote"
    assert "first_receipt_at_utc" not in difference["historical_event_only"]


def test_displayed_size_preflight_keeps_symbols_and_historical_receipts_separate(
    tmp_path, monkeypatch
):
    start = queues.PREFLIGHT_START
    end = start + pd.Timedelta(minutes=1)
    finished = end + pd.Timedelta(seconds=6)
    books = {
        symbol: {
            "T": "q",
            "S": symbol,
            "t": (start + pd.Timedelta(milliseconds=10)).isoformat(),
            "bp": 100,
            "ap": 101,
            "bs": 20,
            "as": size,
            "bx": "V",
            "ax": "V",
        }
        for symbol, size in (("SPY", 15), ("XLF", 30))
    }
    payload = [*books.values(), {**books["XLF"], "as": 31}]
    frames = json.dumps(
        {
            "received_at": (start + pd.Timedelta(milliseconds=30)).isoformat(),
            "raw": json.dumps(payload),
        }
    ).encode()
    checks = []

    def verify(*args, **kwargs):
        checks.append((args, kwargs))
        return frames, {"quote_observations": {"frames_sha256": "fixture"}}, finished, "fixture"

    monkeypatch.setattr(queues, "verified_quote_capture", verify)
    assert queues.audit_preflight(tmp_path, history_as_of=end)["status"] == "pending"
    assert not checks
    archive = tmp_path / queues.PREFLIGHT / "same-feed-history"

    class History:
        def pages(self, kind, request):
            symbol = request["symbols"]
            offset = 2 if symbol == "SPY" else 1
            body = json.dumps({"quotes": {symbol: [books[symbol]]}, "next_page_token": None})
            yield Page(
                body.encode(), {}, request, (finished + timedelta(minutes=offset)).isoformat()
            )

    for symbol in books:
        reconciliation.history_rows(
            archive / f"{symbol}.json", symbol, start, end, finished, History()
        )

    middle = queues.audit_preflight(tmp_path, history_as_of=finished + timedelta(minutes=1))
    spy, xlf = (middle["symbols"][symbol] for symbol in ("SPY", "XLF"))
    assert spy["boundary_status_counts"] == {"current_second": 1, "earlier_second": 59}
    assert spy["history_comparison"] == {"status": "pending"}
    assert xlf["boundary_status_counts"] == {"conflicting_quotes": 60}
    result = xlf["history_comparison"]
    assert result["status"] == "verified"
    assert result["boundary_comparison_counts"] == {"different_book_availability": 60}


def test_full_opening_audit_waits_for_quote_capture_and_uses_all_boundaries(tmp_path, monkeypatch):
    session = date(2026, 12, 4)
    opening, deadline = queues.opening_bounds(session, minutes=queues.MODEL_MINUTES)
    start = pd.Timestamp(opening)
    finish = deadline + timedelta(seconds=1)
    archive = opening_archive(tmp_path, session, queues.MODEL_MINUTES) / "iex-fixture"
    archive.mkdir(parents=True)
    began = opening - timedelta(seconds=10)
    (archive / CAPTURE_START_FILE).write_text(
        json.dumps(
            {"session_date_et": str(session), "started_at": began.isoformat(), "feed": "iex"}
        )
    )
    manifest = {"started_at": began.isoformat(), "finished_at": finish.isoformat()}
    marker = archive / "manifest.json"
    marker.write_text(json.dumps({**manifest, "subscription": ["bars"]}))
    assert (
        queues.audit_opening(tmp_path, session, history_as_of=pd.Timestamp(deadline))["status"]
        == "capture_unfinished"
    )
    assert (
        queues.audit_opening(tmp_path, session, history_as_of=pd.Timestamp(finish))["status"]
        == "quotes_not_subscribed"
    )
    assert spreads.audit_opening(tmp_path, session, as_of=pd.Timestamp(finish))["status"] == (
        "quotes_not_subscribed"
    )
    marker.write_text(json.dumps({**manifest, "subscription": ["quotes"]}))
    assert (
        queues.audit_opening(tmp_path, session, history_as_of=pd.Timestamp(finish))["status"]
        == "verification_not_observed"
    )
    assert spreads.audit_opening(tmp_path, session, as_of=pd.Timestamp(finish))["status"] == (
        "verification_not_observed"
    )
    (archive / "verification.json").write_text("{}")
    book = {"bp": 100, "bs": 20, "bx": "V", "ap": 101, "as": 15, "ax": "V"}

    def verify(path, session_date, begin, stop, minutes, *, preflight):
        assert (path, session_date, begin, stop, minutes) == (
            archive,
            session,
            opening,
            deadline,
            30,
        )
        assert preflight is False
        frames = json.dumps(
            {
                "received_at": (start + timedelta(seconds=1)).isoformat(),
                "raw": json.dumps([{"T": "q", "S": "SPY", "t": start.isoformat(), **book}]),
            }
        ).encode()
        return (
            frames,
            {"quote_observations": {"frames_sha256": "fixture"}},
            pd.Timestamp(finish),
            "fixture",
        )

    monkeypatch.setattr(queues, "verified_quote_capture", verify)
    monkeypatch.setattr(spreads, "verified_quote_capture", verify)
    result = queues.audit_opening(tmp_path, session, history_as_of=pd.Timestamp(finish))
    assert result["status"] == "verified"
    spy, xlf = (result["symbols"][symbol] for symbol in ("SPY", "XLF"))
    assert spy["second_boundaries"] == xlf["second_boundaries"] == 1800
    assert spy["quote_receipts_by_window_cutoff"] == 1
    assert spy["boundary_status_counts"] == {"current_second": 1, "earlier_second": 1799}
    assert xlf["boundary_status_counts"] == {"no_visible_quote": 1800}
    assert all(report["history_comparison"] == {"status": "pending"} for report in (spy, xlf))
    spread_report = spreads.audit_opening(tmp_path, session, as_of=pd.Timestamp(finish))
    assert spread_report["status"] == "verified"
    assert spread_report["symbols"]["SPY"]["boundary_statuses"] == {"two_sided_quote": 1800}
    assert spread_report["symbols"]["XLF"]["boundary_statuses"] == {"no_visible_quote": 1800}
    assert spread_report["paired_spreads"]["paired_usable_boundaries"] == 0
    assert spread_report["effective_tick_reference"]["status"] == "listing_unobserved"
    assert spread_report["symbols"]["SPY"]["effective_tick_spreads"][
        "tick_statuses_for_usable_quotes"
    ] == {"assignment_unavailable": 1800}
    assert spread_report["paired_effective_tick_spreads"]["paired_usable_boundaries"] == 0


def test_historical_counts_withhold_all_windows_until_later_page(tmp_path, monkeypatch):
    session = date(2026, 12, 2)
    _, market = c3.market_sessions(session)
    day = str(session)
    folder = tmp_path / historical_counts.ARCHIVE / day / "SPY"
    snapshot = folder / "bars-SPY-example"
    snapshot.mkdir(parents=True)
    (folder / "snapshot.json").write_text(
        json.dumps({"path": str(snapshot.relative_to(tmp_path)), "checksum": "fixture"})
    )
    first = market.close + timedelta(minutes=1)
    last = first + timedelta(microseconds=1)
    pages = [{"retrieval_time_utc": stamp.isoformat()} for stamp in (first, last)]
    (snapshot / "manifest.json").write_text(json.dumps({"pages": pages}))

    monkeypatch.setattr(
        historical_counts, "verify_snapshot", lambda *_: pytest.fail("Snapshot checked too early")
    )
    assert historical_counts.session_counts(tmp_path, market, first) == {
        "status": "not_observed",
        "reason": "snapshot_pages_after_check",
    }


def test_historical_counts_keep_missing_and_invalid_values_out_of_subtotals():
    minutes = pd.date_range("2026-12-02T14:30:00Z", periods=5, freq="min")
    counts = {minutes[0]: 0, minutes[1]: 11, minutes[2]: None, minutes[3]: True}
    assert historical_counts.summarize(counts, minutes) == {
        "expected_minutes": 5,
        "minutes_with_valid_counts": 2,
        "missing_bar_minutes_utc": [minutes[4].isoformat()],
        "missing_count_minutes_utc": [minutes[2].isoformat()],
        "invalid_count_minutes_utc": [minutes[3].isoformat()],
        "reported_trade_subtotal": 11,
    }


def test_first_opening_crosscheck_preserves_changed_and_unpaired_minutes():
    minutes = pd.date_range("2026-12-01T14:30:00Z", periods=4, freq="min")
    early = {minutes[0]: 10, minutes[1]: 0, minutes[2]: None}
    final = {minutes[0]: 10, minutes[1]: 2, minutes[2]: 0, minutes[3]: 0}
    assert historical_counts.compare_opening_minutes(early, final, minutes) == {
        "exact_count_minutes": 1,
        "changed_count_minutes_utc": [minutes[1].isoformat()],
        "unpaired_minutes_utc": [minutes[2].isoformat(), minutes[3].isoformat()],
    }


def test_scheduled_opening_counts_capture_once_and_compare_after_full_snapshot(
    tmp_path, monkeypatch
):
    session = opening_counts.SESSIONS[0]
    _, market = c3.market_sessions(session)
    end = market.open + c3.HALF_HOUR
    now = end + timedelta(minutes=17, seconds=3)
    clock = end + timedelta(minutes=14)
    monkeypatch.setattr(opening_counts, "now_utc", lambda: clock)

    class Feed:
        def __init__(self, after_close=False):
            self.requests = 0
            self.after_close = after_close

        def pages(self, kind, request):
            assert kind == "bars" and request["feed"] == "sip" and request["symbols"] == "SPY"
            self.requests += 1
            finish = market.close if self.after_close else end
            assert pd.Timestamp(request["end"]) == finish - pd.Timedelta(nanoseconds=1)
            rows = []
            for index, stamp in enumerate(
                pd.date_range(market.open, finish, freq="min", inclusive="left")
            ):
                count = 11 if self.after_close and index == 29 else 10
                rows.append(
                    {
                        "t": stamp.isoformat(),
                        "o": 100,
                        "h": 101,
                        "l": 99,
                        "c": 100,
                        "v": 30,
                        "n": count,
                    }
                )
            raw = {"bars": {"SPY": rows}, "next_page_token": None}
            retrieved = (
                market.close + timedelta(hours=1)
                if self.after_close
                else now - timedelta(seconds=1)
            )
            yield Page(json.dumps(raw).encode(), raw, request, retrieved.isoformat())

    feed = Feed()
    with pytest.raises(ValueError, match="completed delayed window"):
        opening_counts.audit(tmp_path, session, client=feed)
    assert feed.requests == 0
    clock = now
    observed = opening_counts.audit(tmp_path, session, client=feed)
    assert observed["opening_snapshot"]["registered_by_late_cutoff"]
    assert observed["opening_snapshot"]["opening_counts"]["reported_trades"] == 300
    assert observed["end_of_day_snapshot"]["status"] == "pending"
    assert opening_counts.audit(tmp_path, session, client=feed) == observed
    assert feed.requests == 1
    earlier = opening_counts.audit(tmp_path, session, as_of=now - timedelta(microseconds=1))
    assert earlier["opening_snapshot"] == {
        "status": "not_observed",
        "reason": "snapshot_registered_after_check",
    }

    folder = tmp_path / historical_counts.ARCHIVE / str(session) / "SPY"
    request = bar_parameters("SPY", "sip", str(session), str(session))
    full = fetch_snapshot(Feed(after_close=True), folder, "bars", request)
    marker = {
        "path": str(full.relative_to(tmp_path)),
        "checksum": verify_snapshot(full)["checksum"],
    }
    (folder / "snapshot.json").write_text(json.dumps(marker))
    later = opening_counts.audit(tmp_path, session, as_of=market.close + timedelta(hours=2))
    assert later["end_of_day_snapshot"]["opening_counts"]["reported_trades"] == 301
    assert later["comparison"] == {
        "exact_count_minutes": 29,
        "changed_count_minutes_utc": [(end - c3.MINUTE).isoformat()],
        "unpaired_minutes_utc": [],
    }


def test_prior_close_selects_previous_exchange_session_and_only_visible_versions():
    previous, current = c3.market_sessions(date(2026, 12, 7))
    assert previous.Index.date() == date(2026, 12, 4)
    cutoff = current.open + c3.HALF_HOUR
    entries = [
        {"available_at_utc": at.isoformat(), "source_sha256": label}
        for at, label in (
            (previous.close - timedelta(seconds=1), "before_scheduled_close"),
            (previous.close + timedelta(hours=2), "first_visible_close"),
            (cutoff + timedelta(microseconds=1), "later_revision"),
        )
    ]
    versions = {"2026-12-04": {"SPY": entries}}
    assert c3.current_close(versions, previous, previous.close)["status"] == "not_observed"
    assert c3.current_close(versions, previous, cutoff)["source_sha256"] == "first_visible_close"
    assert (
        c3.current_close(versions, previous, cutoff + timedelta(microseconds=1))["source_sha256"]
        == "later_revision"
    )
    assert c3.current_close(versions, current, cutoff)["status"] == "pending"


@pytest.mark.parametrize(
    ("session", "boundary_hour"), [(date(2026, 12, 4), 20), (date(2027, 7, 8), 19)]
)
def test_closing_auction_clock_keeps_broker_boundary_separate_from_arca_freeze(
    session, boundary_hour
):
    _, market = c3.market_sessions(session)
    boundary = datetime(session.year, session.month, session.day, boundary_hour, 50, tzinfo=UTC)
    tick = timedelta(microseconds=1)
    before = c3.closing_auction_clock(market, boundary - tick)
    assert before == {
        "scheduled_arca_close_utc": (boundary + timedelta(minutes=10)).isoformat(),
        "scheduled_arca_freeze_utc": (boundary + timedelta(minutes=9)).isoformat(),
        "alpaca_documented_cls_boundary_utc": boundary.isoformat(),
        "alpaca_boundary_at_audit_as_of": "before_boundary",
    }
    assert (
        c3.closing_auction_clock(market, boundary)["alpaca_boundary_at_audit_as_of"]
        == "boundary_inclusivity_unresolved"
    )
    assert (
        c3.closing_auction_clock(market, boundary + tick)["alpaca_boundary_at_audit_as_of"]
        == "after_boundary"
    )


def test_closing_auction_clock_leaves_early_close_broker_boundary_unresolved():
    _, market = c3.market_sessions(date(2026, 12, 24))
    assert c3.closing_auction_clock(market, market.close - timedelta(minutes=30)) == {
        "scheduled_arca_close_utc": "2026-12-24T18:00:00+00:00",
        "scheduled_arca_freeze_utc": "2026-12-24T17:59:00+00:00",
        "alpaca_documented_cls_boundary_utc": None,
        "alpaca_boundary_at_audit_as_of": "nonstandard_session_unresolved",
    }


@pytest.mark.parametrize(
    ("event", "status", "age_at_cutoff_ns"),
    [
        ("2026-12-04T20:29:59.998999999Z", "two_sided", 1_000_001),
        ("2026-12-04T19:58:59.999999999Z", "two_sided", 1_860_000_000_001),
        ("2026-12-04T14:30:00Z", "two_sided", 21_600_000_000_000),
        ("2026-12-04T14:29:59.999999999Z", "before_regular_open", 21_600_000_000_001),
    ],
)
def test_late_window_quote_keeps_session_membership_separate_from_age_and_receipt(
    tmp_path, event, status, age_at_cutoff_ns
):
    session = date(2026, 12, 4)
    _, market = c3.market_sessions(session)
    cutoff = market.close - c3.HALF_HOUR
    path = tmp_path / "quote.json"
    quote = {"t": event, "bp": 100, "ap": 101, "bs": 1, "as": 1}
    body = json.dumps({"quotes": {"SPY": quote}}).encode()
    raw = {
        "endpoint": c3.entry_quote.URL,
        "parameters": c3.entry_quote.PARAMETERS,
        "session_date_et": session.isoformat(),
        "request_started_at_utc": (cutoff - timedelta(seconds=2)).isoformat(),
        "response_received_at_utc": (cutoff - timedelta(milliseconds=1)).isoformat(),
        "http_status": 200,
        "transport_error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }
    path.write_text(json.dumps(raw))
    assert (
        c3.quote_mark(path, session, cutoff, cutoff - timedelta(microseconds=1), "c3_late_mark")[
            "status"
        ]
        == "pending"
    )
    report = c3.quote_mark(path, session, cutoff, cutoff, "c3_late_mark")
    assert report["status"] == status
    assert report["response_margin_to_cutoff_ns"] == 1_000_000
    assert report["quote_age_at_receipt_ns"] == age_at_cutoff_ns - 1_000_000
    assert report["quote_age_at_cutoff_ns"] == age_at_cutoff_ns
    late = cutoff + timedelta(microseconds=1)
    raw["response_received_at_utc"] = late.isoformat()
    path.write_text(json.dumps(raw))
    assert c3.quote_mark(path, session, cutoff, cutoff, "c3_late_mark")["status"] == "not_observed"
    report = c3.quote_mark(path, session, cutoff, late, "c3_late_mark")
    assert report["status"] == "response_after_cutoff"
    assert report["response_margin_to_cutoff_ns"] == -1_000
    assert report["quote_event_at_utc"] is None
    assert report["quote_age_at_cutoff_ns"] is None


def test_historical_cadence_counts_unique_books_and_keeps_the_latest_conflict_visible():
    cutoff = pd.Timestamp("2026-12-04T15:00:00Z")
    start = cutoff - c3.MINUTE
    second = start + pd.Timedelta(seconds=2, nanoseconds=4)
    tick = pd.Timedelta(nanoseconds=1)
    row = {"bp": 100, "ap": 101, "bx": "V", "ax": "V", "bs": 1, "as": 1}
    rows = [
        (start, row),
        (start, row),
        (second, row),
        (cutoff - tick, row),
        (cutoff - tick, {**row, "as": 2}),
    ]
    report = cadence.checkpoint_cadence(rows, cutoff)
    assert report["records"] == 5
    assert report["conflicting_timestamps"] == 1
    assert report["unambiguous_two_sided_timestamps"] == 2
    assert report["seconds_with_unambiguous_two_sided_update"] == 2
    assert report["max_gap_including_window_edges_ms"] == 57_999.999996
    assert report["latest_event"]["status"] == "conflicting_quotes"
    assert report["latest_event"]["event_age_ns"] == 1
    assert report["latest_event_price_agreement"]["status"] == "two_sided_quote"
    assert "first_receipt_at_utc" not in report["latest_event"]
    with pytest.raises(ValueError, match="half-open"):
        cadence.checkpoint_cadence([*rows, (cutoff, row)], cutoff)


def test_historical_cadence_keeps_future_windows_out_of_the_fetch(tmp_path, monkeypatch):
    cutoff = pd.Timestamp("2026-12-04T20:30:00Z")
    fetched = []

    def retained_window(path, symbol, start, end, finished, client):
        assert symbol == "SPY"
        assert start == end - c3.MINUTE
        assert end == finished < cutoff
        assert path.is_relative_to(tmp_path / c3.ARCHIVE)
        fetched.append(end)
        return [], {"page_receipts_utc": [(end + pd.Timedelta(seconds=1)).isoformat()]}

    monkeypatch.setattr(cadence, "history_rows", retained_window)
    report = cadence.audit(tmp_path, object(), cutoff)
    assert report["original_quote_receipt_times"] == "unobserved"
    assert len(fetched) == 7
    assert report["sessions"]["2026-12-04"]["late_window_start"]["status"] == "pending"
    assert report["sessions"]["2026-12-04"]["opening_end"]["latest_event"] == {
        "status": "no_visible_quote"
    }


def test_late_stream_uses_original_receipts_and_requires_continuous_transport(tmp_path):
    day = date(2025, 11, 3)
    start, cutoff = late_stream.bounds(day)
    tick = timedelta(microseconds=1)
    began = start - timedelta(minutes=1)
    finished = cutoff + late_stream.transport.GRACE
    book = {"T": "q", "S": "SPY", "bx": "V", "ax": "V", "bp": 100, "ap": 101, "bs": 1, "as": 1}
    incoming = [
        (began, {"T": "success", "msg": "connected"}),
        (began + tick, {"T": "success", "msg": "authenticated"}),
        (start, {"T": "subscription", "quotes": list(late_stream.SYMBOLS)}),
        (cutoff - 5 * tick, {**book, "t": (cutoff - 4 * tick).isoformat()}),
        (cutoff, {**book, "t": (cutoff - 3 * tick).isoformat()}),
        (cutoff, {**book, "t": cutoff.isoformat()}),
        (cutoff + tick, {**book, "t": (cutoff - tick).isoformat()}),
    ]
    raw = "".join(
        json.dumps({"received_at": at.isoformat(), "raw": json.dumps([message])}) + "\n"
        for at, message in incoming
    ).encode()
    attempt = tmp_path / c3.ARCHIVE / day.isoformat() / "late-stream-v1"
    attempt.mkdir(parents=True)
    (attempt / "frames.jsonl").write_bytes(raw)
    manifest = {
        "endpoint": late_stream.URL,
        "feed": late_stream.FEED,
        "session_date_et": day.isoformat(),
        "requested_quotes": ["SPY", "XLF"],
        "mode": "capture",
        "started_at": began.isoformat(),
        "finished_at": finished.isoformat(),
        "window_start_at": start.isoformat(),
        "window_end_at": cutoff.isoformat(),
        "websockets_version": "fixture",
        "frame_count": len(incoming),
        "frames_sha256": sha256(raw).hexdigest(),
        "interruption": None,
    }
    source = attempt / "manifest.json"
    source.write_text(json.dumps(manifest))
    result = late_stream.verify(attempt, day, start, cutoff)
    assert result["transport_status"] == "verified"
    assert result["in_window_records_received_after_cutoff"] == 1
    assert result["in_window_event_after_receipt_conflicts"] == 1
    visible = result["received_by_cutoff"]
    assert visible["records"] == 1
    assert visible["first_receipt_of_latest_event_at_utc"] == cutoff.isoformat()
    assert visible["latest_event"]["event_age_ns"] == 3000
    source.write_text(json.dumps({**manifest, "requested_quotes": ["XLF", "XLF"]}))
    with pytest.raises(ValueError, match="stream provenance disagrees"):
        late_stream.verify(attempt, day, start, cutoff)
    source.write_text(json.dumps(manifest))

    snapshot = {**book, "t": (cutoff - 3 * tick).isoformat()}
    body = json.dumps({"quotes": {"SPY": snapshot}}).encode()
    c3.late_path(tmp_path, day).write_text(
        json.dumps(
            {
                "endpoint": c3.entry_quote.URL,
                "parameters": c3.entry_quote.PARAMETERS,
                "session_date_et": day.isoformat(),
                "request_started_at_utc": (cutoff - timedelta(seconds=2)).isoformat(),
                "response_received_at_utc": (cutoff - tick).isoformat(),
                "http_status": 200,
                "transport_error": None,
                "body_sha256": sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode(),
            }
        )
    )

    class RetainedHistory:
        def pages(self, kind, request):
            assert kind == "quotes" and request["feed"] == "iex"
            quotes = [snapshot, {**book, "t": (cutoff - tick).isoformat()}]
            for index, row in enumerate(quotes):
                token = "next" if index == 0 else None
                params = request if index == 0 else {**request, "page_token": "next"}
                body = json.dumps({"quotes": {"SPY": [row]}, "next_page_token": token}).encode()
                yield Page(body, {}, params, (finished + (index + 1) * tick).isoformat())

    reconciliation.history_rows(
        reconciliation.historical_archive(tmp_path, day),
        "SPY",
        start,
        cutoff,
        cutoff,
        RetainedHistory(),
    )
    partial = reconciliation.audit(tmp_path, day, finished + tick)
    assert partial["status"] == "historical_archive_after_check"
    assert partial["stream"]["transport_status"] == "verified"
    assert "historical_event_clock" not in partial
    assert "history_vs_stream" not in partial
    checked_at = finished + 2 * tick
    report = reconciliation.audit(tmp_path, day, checked_at)
    assert report["status"] == "reconciled"
    assert report["history_vs_stream"]["matched_stream_by_cutoff"] == 1
    assert report["history_vs_stream"]["matched_stream_after_cutoff"] == 1
    assert report["rest_snapshot_comparison"]["exact_historical_records"] == 1
    assert not report["rest_snapshot_comparison"]["exact_stream_record_visible_at_rest_receipt"]
    assert reconciliation.audit(tmp_path, day, checked_at) == report

    source.write_text(json.dumps({**manifest, "interruption": "ConnectionClosedError"}))
    interrupted = late_stream.verify(attempt, day, start, cutoff)
    assert interrupted["transport_status"] == "incomplete"
    assert "received_by_cutoff" not in interrupted
    assert reconciliation.audit(tmp_path, day, checked_at)["status"] == "stream_unavailable"
    source.write_text(json.dumps(manifest))
    c3.late_path(tmp_path, day).write_text("invalid receipt")
    partial = reconciliation.audit(tmp_path, day, checked_at)
    assert partial["status"] == "snapshot_unavailable"
    assert partial["rest_snapshot"]["status"] == "unverifiable"
    assert partial["history_vs_stream"] == report["history_vs_stream"]


def test_late_reconciliation_preserves_record_identity_multiplicity_and_receipt_clocks():
    cutoff = pd.Timestamp("2026-12-04T20:30:00Z")
    tick = pd.Timedelta(microseconds=1)
    first, second, third = cutoff - 4 * tick, cutoff - 3 * tick, cutoff - 2 * tick
    book = {"bp": 100, "ap": 101, "bx": "V", "ax": "V", "bs": 1, "as": 1, "c": ["R"]}
    history = [(first, book), (first, book), (second, book), (third, book)]
    stream = [
        (first, book, cutoff),
        (first, book, cutoff + tick),
        (second, {**book, "c": ["I"]}, cutoff),
    ]
    report = reconciliation.classify_historical_records(history, stream, cutoff)
    assert report["historical_records"] == 4
    assert report["matched_stream_by_cutoff"] == 1
    assert report["matched_stream_after_cutoff"] == 1
    assert report["unmatched_in_captured_stream"] == 2
    assert report["stream_records_without_historical_match"] == 1
    multiplicity = report["all_captured_stream_vs_history"]
    assert multiplicity["timestamps_with_unmatched_quotes_in_both_sources"] == 1
    assert (multiplicity["exact_matches"], multiplicity["stream_only"]) == (2, 1)

    rest = {**book, "t": first.isoformat()}
    evidence = {"response_received_at_utc": (cutoff - tick).isoformat()}
    start = cutoff - c3.MINUTE
    assert reconciliation.match_snapshot(rest, evidence, stream, history, start, cutoff) == {
        "status": "compared",
        "exact_historical_records": 2,
        "first_exact_stream_receipt_utc": cutoff.isoformat(),
        "exact_stream_record_visible_at_rest_receipt": False,
        "exact_stream_record_visible_at_cutoff": True,
    }


@pytest.mark.parametrize("different_source", ["history", "stream", "snapshot", None])
def test_late_reconciliation_requires_exact_records_across_sources(
    tmp_path, monkeypatch, different_source
):
    session = date(2026, 12, 4)
    _, cutoff = late_stream.bounds(session)
    event = pd.Timestamp(cutoff - timedelta(seconds=1))
    received = cutoff - timedelta(milliseconds=500)
    finished = cutoff + late_stream.transport.GRACE
    book = {"t": event.isoformat(), "bp": 100, "ap": 101, "bs": 1, "as": 1, "bx": "V", "ax": "V"}
    different_book = {**book, "as": 2}
    history = [(event, book)]
    stream = [(event, book, received), (event, book, received)]
    snapshot = book
    if different_source == "history":
        history.append((event, different_book))
    if different_source == "stream":
        stream.append((event, different_book, received))
    if different_source == "snapshot":
        snapshot = different_book

    history_path = reconciliation.historical_archive(tmp_path, session)
    history_path.parent.mkdir(parents=True)
    history_path.touch()
    attempt = tmp_path / c3.ARCHIVE / session.isoformat() / "late-stream-v1"
    attempt.mkdir()
    (attempt / "manifest.json").touch()
    monkeypatch.setattr(reconciliation, "history_rows", lambda *_, **__: (history, {}))
    monkeypatch.setattr(
        late_stream,
        "read_window",
        lambda *_: (
            {"transport_status": "verified", "finished_at_utc": finished.isoformat()},
            stream,
        ),
    )
    monkeypatch.setattr(
        reconciliation,
        "snapshot_record",
        lambda *_: ({"response_received_at_utc": received.isoformat()}, snapshot),
    )
    result = reconciliation.audit(tmp_path, session, finished)
    coverage = result["history_vs_stream"]
    comparison = result["rest_snapshot_comparison"]
    assert coverage["unmatched_in_captured_stream"] == (different_source == "history")
    assert coverage["stream_records_without_historical_match"] == (different_source == "stream")
    assert comparison["exact_historical_records"] == int(different_source != "snapshot")
    assert result["status"] == ("source_records_unmatched" if different_source else "reconciled")


def vendor_snapshot(path, session, pages):
    request = actions.action_request(session)
    items = []
    for index, (at, groups) in enumerate(pages):
        body = json.dumps(
            {
                "corporate_actions": groups,
                "next_page_token": f"page-{index + 1}" if index + 1 < len(pages) else None,
            }
        ).encode()
        items.append(
            {
                "request": request if index == 0 else {**request, "page_token": f"page-{index}"},
                "body": base64.b64encode(body).decode(),
                "sha256": sha256(body).hexdigest(),
                "retrieved_at_utc": at.isoformat(),
            }
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"request": request, "kind": actions.KIND, "pages": items}))


def test_action_audit_filters_effective_dates_and_keeps_a_late_page_out_of_the_cutoff(tmp_path):
    session = date(2026, 12, 7)
    previous, current = c3.market_sessions(session)
    cutoff = current.open + c3.HALF_HOUR
    folder = actions.vendor_folder(tmp_path, session)
    vendor_snapshot(
        folder / "early.json",
        session,
        [
            (
                cutoff - timedelta(minutes=1),
                {
                    "cash_dividends": [{"ex_date": "2026-12-07", "process_date": "2026-11-15"}],
                    "forward_splits": [{"effective_date": "2026-12-04"}],
                    "stock_dividends": [{"ex_date": None}],
                },
            )
        ],
    )
    after = cutoff + timedelta(microseconds=1)
    vendor_snapshot(
        folder / "latest.json",
        session,
        [
            (
                cutoff - timedelta(microseconds=1),
                {"forward_splits": [{"effective_date": "2026-12-07"}]},
            ),
            (after, {}),
        ],
    )
    early = actions.audit(tmp_path, previous.Index.date(), session, cutoff, cutoff)
    assert early["effective_date_interval_et"] == ["2026-12-05", "2026-12-07"]
    assert early["vendor"]["by_opening_cutoff"]["candidate_records_by_type"] == {
        "cash_dividends": 1
    }
    assert early["vendor"]["by_opening_cutoff"]["undated_records_by_type"] == {"stock_dividends": 1}
    assert "later_observation" not in early["vendor"]
    final = actions.audit(tmp_path, previous.Index.date(), session, cutoff, after)
    assert final["vendor"]["by_opening_cutoff"] == early["vendor"]["by_opening_cutoff"]
    assert final["vendor"]["later_observation"]["candidate_records_by_type"] == {
        "forward_splits": 1
    }
    assert final["price_normalization_policy"] == "unresolved"


def test_empty_matching_issuer_observation_retains_its_receipt(tmp_path):
    session = date(2026, 12, 7)
    _, current = c3.market_sessions(session)
    cutoff = current.open + c3.HALF_HOUR
    path = tmp_path / actions.issuer.SPY_ARCHIVE / str(session) / "capture" / "SPY.json"
    path.parent.mkdir(parents=True)
    body = json.dumps(
        [
            {
                "exDate": "09/18/2026",
                "payableDate": "10/16/2026",
                "dividend": "1",
                "shortTeamCapital": "-",
                "longTeamCapital": "-",
            }
        ]
    ).encode()
    received = cutoff - timedelta(minutes=1)
    digest = sha256(body).hexdigest()
    path.write_text(
        json.dumps(
            {
                "url": actions.issuer.SOURCE,
                "request": actions.issuer.issuer_request("SPY"),
                "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
                "observed_at_utc": received.isoformat(),
                "status_code": 200,
                "transport_error": None,
                "sha256": digest,
                "body": base64.b64encode(body).decode(),
            }
        )
    )
    first = date(2026, 12, 5)
    assert (
        actions.observed_issuer_actions(
            tmp_path, first, session, received - timedelta(microseconds=1)
        )["status"]
        == "not_observed"
    )
    report = actions.observed_issuer_actions(tmp_path, first, session, cutoff)
    assert report["status"] == "no_matching_record_in_observation"
    assert report["available_at_utc"] == received.isoformat()
    assert report["source_sha256"] == digest


def test_opening_count_retains_initial_receipts_and_versions_at_their_cutoffs(tmp_path):
    session = date(2026, 12, 4)
    _, market = c3.market_sessions(session)
    opening = market.open
    cutoff = opening + c3.HALF_HOUR
    tick = timedelta(microseconds=1)
    deadline = cutoff + timedelta(seconds=45)

    def bar(tag, start, **fields):
        return {
            "T": tag,
            "S": "SPY",
            "t": start.isoformat(),
            "o": 100,
            "h": 101,
            "l": 99,
            "c": 100,
            "v": 100,
            **fields,
        }

    rows = [
        (opening + c3.MINUTE, bar("b", opening, n=7)),
        (opening + 2 * c3.MINUTE, bar("b", opening + c3.MINUTE)),
        (cutoff + tick, bar("u", opening, n=2)),
        (cutoff + 2 * tick, bar("b", cutoff - c3.MINUTE, n=5)),
        (cutoff + 3 * tick, bar("u", opening + c3.MINUTE, n=-1)),
        (cutoff + c3.MINUTE, bar("b", cutoff, n=900)),
    ]
    frames = tmp_path / "frames.jsonl"
    frames.write_bytes(
        b"".join(
            (json.dumps({"received_at": at.isoformat(), "raw": json.dumps([row])}) + "\n").encode()
            for at, row in rows
        )
    )
    verification = {"frames_sha256": sha256(frames.read_bytes()).hexdigest(), "bar_revisions": {}}
    report = trade_counts.audit(tmp_path, session, opening, cutoff, deadline, "SPY", verification)
    early = report["checkpoints"]["opening_mark"]
    assert early["first_published"] == early["latest_visible"]
    assert early["first_published"]["reported_trades"] == 7
    assert early["first_published"]["invalid_count_minutes_utc"] == []
    assert early["first_published"]["missing_count_minutes_utc"] == [
        (opening + c3.MINUTE).isoformat()
    ]
    late = report["checkpoints"]["capture_deadline"]
    assert late["first_published"]["reported_trades"] == 12
    assert late["latest_visible"]["reported_trades"] == 7
    assert late["latest_visible"]["invalid_count_minutes_utc"] == [
        (opening + c3.MINUTE).isoformat()
    ]
    frames.write_bytes(frames.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="disagree with the verified bar frames"):
        trade_counts.audit(tmp_path, session, opening, cutoff, deadline, "SPY", verification)
