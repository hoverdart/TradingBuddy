import json
import sys
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Credentials
from tradingbuddy.data.calendar import expected_minutes, schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_approved_feed_coverage as audit  # noqa: E402
import audit_iex_dst_bar_coverage as dst  # noqa: E402
import audit_iex_gap_bar_timeframes as timeframes  # noqa: E402
import audit_iex_gap_request_shapes as shapes  # noqa: E402
import audit_iex_gap_screen_trades as screen_trades  # noqa: E402
import audit_iex_gap_session_quote_grid as gap_grid  # noqa: E402
import audit_iex_opening_gap_quotes as quotes  # noqa: E402
import audit_iex_opening_gap_trades as gaps  # noqa: E402
import audit_soxx_sip_minute_gaps as soxx  # noqa: E402
import compare_delayed_sip_trades as trade_history  # noqa: E402


def test_feed_coverage_keeps_opening_and_closing_gaps_separate():
    day = "2026-05-29"
    minutes = expected_minutes(day, day)
    end = minutes + pd.Timedelta(minutes=1)
    bars = pd.DataFrame(
        {
            "event_time": minutes,
            "bar_start": minutes,
            "bar_end": end,
            "available_at": end,
            "availability_basis": "historical_bar_end_assumption",
            "received_time": None,
            "retrieval_time": end.max(),
            "regular_session": True,
            "session_date": day,
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 1,
        }
    )
    iex_xlf = bars.copy()
    iex_xlf.loc[32, "volume"] = 0
    feeds = {
        "sip": {"XLF": bars, "SPY": bars},
        "iex": {"XLF": iex_xlf, "SPY": bars.iloc[:-1]},
    }
    calendar = schedule(day, day)
    result = audit.compare_coverage(calendar, feeds, day, day)

    assert result["sip"]["paired"]["sessions"][day]["complete_session"]
    iex = result["iex"]
    assert iex["XLF"]["sessions"][day]["closing_minute"]
    assert iex["SPY"]["sessions"][day]["first_35"]
    assert iex["paired"]["sessions"][day] == {
        "expected_minutes": 390,
        "missing_usable_minutes": 2,
        "first_30": True,
        "first_35": False,
        "closing_minute": False,
        "complete_session": False,
    }
    assert gaps.first_unusable_each_day(iex_xlf, calendar) == [(day, minutes[32], True)]
    assert gaps.first_unusable_each_day(bars.iloc[:-1], calendar) == []

    references = audit.compare_coverage(calendar, feeds, day, day, opening_references=True)
    paired = references["iex"]["paired"]
    windows = paired["sessions"][day]["opening_reference_windows"]
    assert windows["31"]["max_complete_trailing_lookback_minutes"] == 29
    assert windows["33"]["cutoff_utc"] == "2026-05-29T14:03:00+00:00"
    assert windows["33"]["opening_range_and_test_pair_complete"] is False
    assert windows["35"]["opening_range_and_test_pair_complete"] is True
    assert windows["35"]["max_complete_trailing_lookback_minutes"] == 0
    assert paired["opening_reference_summary"]["35"] == {
        "sessions": 1,
        "opening_range_and_test_pair_complete_sessions": 1,
        "sessions_by_trailing_lookback_capacity": {0: 1},
        "opening_range_and_pair_sessions_by_trailing_lookback_capacity": {0: 1},
    }

    feeds["iex"]["XLF"] = iex_xlf.assign(available_at=end + pd.Timedelta(microseconds=1))
    with pytest.raises(ValueError, match="historical bar-end availability assumption"):
        audit.compare_coverage(calendar, feeds, day, day)


def test_opening_reference_capacity_can_survive_a_gap_in_the_opening_range():
    minutes = expected_minutes("2026-05-29", "2026-05-29")
    windows = audit.day_coverage(minutes, minutes.delete(5), opening_references=True)
    opening_reference = windows["opening_reference_windows"]["31"]
    assert opening_reference["opening_range_and_test_pair_complete"] is False
    assert opening_reference["max_complete_trailing_lookback_minutes"] == 23


def test_entry_inputs_keep_h1_after_a_gap_and_require_the_h2_session_prefix():
    minutes = expected_minutes("2026-05-29", "2026-05-29")
    present = minutes.delete(100)
    positive = present.difference(minutes[[34]])
    assert audit.entry_input_coverage(minutes, present, positive) == {
        "h1_cutoffs": 329,
        "h1_ready": 326,
        "h2_cutoffs": 65,
        "h1_ready_at_h2_cutoffs": 64,
        "h2_complete_prefix": 14,
        "h2_ready": 13,
    }

    early = expected_minutes("2024-11-29", "2024-11-29")
    assert not any(audit.entry_input_coverage(early, early, early).values())


def test_trade_classification_keeps_a_half_open_iex_minute():
    minute = pd.Timestamp("2026-05-29T13:30:00Z")
    odd = {"x": "V", "c": ["@", "I"]}
    other = {"x": "V", "c": ["@"]}
    assert gaps.trade_conditions([], minute) == ("no_trades", 0, 0)
    assert gaps.trade_conditions([(minute, odd)], minute) == ("odd_lot_only", 1, 0)
    assert gaps.trade_conditions([(minute, odd), (minute, other)], minute) == (
        "other_conditions_present",
        1,
        1,
    )
    with pytest.raises(ValueError, match="IEX opening-minute request"):
        gaps.trade_conditions([(minute + gaps.MINUTE, odd)], minute)
    with pytest.raises(ValueError, match="IEX opening-minute request"):
        gaps.trade_conditions([(minute, {**odd, "x": "P"})], minute)


def test_opening_trade_transport_stays_on_the_requested_iex_minute(monkeypatch):
    request = {
        "symbols": "SPY",
        "feed": "iex",
        "start": "2026-05-29T13:30:00+00:00",
        "end": "2026-05-29T13:30:59.999999999+00:00",
        "asof": "-",
        "sort": "asc",
        "limit": 10000,
    }
    calls = []

    class Session:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def mount(self, *args):
            pass

        def get(self, url, *, params, headers, allow_redirects, timeout):
            calls.append((url, params, allow_redirects))
            token = "second" if len(calls) == 1 else None
            payload = {"trades": {}, "next_page_token": token}
            return SimpleNamespace(status_code=200, json=lambda: payload, content=b"{}")

    monkeypatch.setattr(trade_history.requests, "Session", Session)
    monkeypatch.setattr(trade_history.time, "sleep", lambda _: None)
    history = gaps.IexOpeningTradeHistory(Credentials("unused-key", "unused-secret"))
    pages = list(history.pages("trades", request))

    endpoint = "https://data.alpaca.markets/v2/stocks/trades"
    assert calls == [
        (endpoint, request, False),
        (endpoint, {**request, "page_token": "second"}, False),
    ]
    assert [page.parameters for page in pages] == [request, {**request, "page_token": "second"}]
    with pytest.raises(ValueError, match="single exact UTC minute"):
        list(history.pages("trades", {**request, "end": "2026-05-29T13:31:00+00:00"}))
    with pytest.raises(ValueError, match="historical IEX trades request"):
        list(history.pages("trades", {**request, "feed": "sip"}))


def test_session_rechecks_stay_inside_the_approved_split(tmp_path, monkeypatch):
    days = ("2025-03-10", "2025-03-11", "2025-03-12")
    sessions = {
        day: {"expected_minutes": 390, "missing_usable_minutes": 390 if day == days[0] else 0}
        for day in days
    }
    coverage = {
        "splits": {
            "exploration": {
                "coverage": {
                    "iex": {label: {"sessions": sessions} for label in ("XLF", "SPY", "paired")}
                }
            }
        }
    }
    raw = json.dumps(coverage).encode()
    (tmp_path / "both.json").write_bytes(raw)
    receipt = {
        "session_date_et": days[0],
        "other_trade_records": 1,
        "bar_recheck": {"positive_volume_bar": False},
    }
    report = {
        "coverage_report_sha256": sha256(raw).hexdigest(),
        "splits": {"exploration": {"XLF": {"receipts": [receipt]}, "SPY": {"receipts": []}}},
    }
    report_path = tmp_path / "opening-gap-trades.json"
    report_path.write_text(json.dumps(report))
    calls = []

    def read_pages(path, kind, request, client):
        calls.append((path.parent.name, kind, request["symbols"], request["feed"]))
        return [], {}

    monkeypatch.setattr(gaps, "read_pages", read_pages)
    result = gaps.full_day_rechecks(tmp_path, report, report_path, None)

    assert len(result["cases"]) == 1
    assert list(result["cases"][0]["sessions"]) == list(days[:2])
    assert calls == [(day, "bars", symbol, "iex") for day in days[:2] for symbol in ("XLF", "SPY")]
    assert result["cases"][0]["sessions"][days[1]]["SPY"] == {
        "positive_volume_bar_count": 0,
        "record_count": 0,
        "usable_minutes_in_original_snapshot": 390,
    }


def test_gap_quote_coverage_uses_ordered_unique_books_in_the_requested_minute():
    minute = pd.Timestamp("2026-05-29T13:30:00Z")
    valid = {"bx": "V", "bp": 101, "bs": 2, "ax": "V", "ap": 102, "as": 1}
    crossed = {**valid, "bp": 103}
    first = minute + pd.Timedelta(1, unit="ns")
    last = minute + pd.Timedelta(milliseconds=59456)
    rows = [(minute, crossed), (first, valid), (first, valid), (last, valid)]
    assert quotes.quote_availability(rows, minute) == {
        "quote_status": "two_sided_quote_present",
        "record_count": 4,
        "ambiguous_timestamps": 0,
        "qualifying_timestamps": 2,
        "first_qualifying_offset_ns": 1,
        "last_qualifying_offset_ns": 59_456_000_000,
    }
    ambiguous = quotes.quote_availability([(first, valid), (first, crossed)], minute)
    assert ambiguous["quote_status"] == "no_unambiguous_two_sided_quote"
    assert ambiguous["ambiguous_timestamps"] == 1
    assert quotes.quote_availability([], minute)["quote_status"] == "no_quotes"
    with pytest.raises(ValueError, match="half-open IEX minute"):
        quotes.quote_availability([(minute + quotes.MINUTE, valid)], minute)
    with pytest.raises(ValueError, match="IEX venue"):
        quotes.quote_availability([(minute, {**valid, "ax": "P"})], minute)


def test_opening_quote_grid_keeps_earlier_two_sided_books_distinct_from_boundary_inputs():
    opening = pd.Timestamp("2025-03-10T13:30:00Z")
    boundary = opening + quotes.MINUTE
    valid = {"bx": "V", "bp": 101, "bs": 2, "ax": "V", "ap": 102, "as": 1}
    latest = boundary - pd.Timedelta(nanoseconds=1)
    rows = [
        (opening, valid),
        (latest, valid),
        (latest, {**valid, "bs": 0}),
        (boundary, valid),
    ]

    report = gap_grid.opening_quote_grid(rows, opening, minutes=3)

    assert report["records"] == 4
    assert report["minutes_with_a_two_sided_quote"] == 2
    assert report["latest_quote_status_counts"] == {
        "conflicting_quotes": 1,
        "two_sided_quote": 1,
        "no_quote_event": 1,
    }
    one, two, three = report["cutoffs"]
    assert one["records"] == 3
    assert one["latest_quote"]["event_age_ns"] == 1
    assert one["latest_quote"]["competing_books"] == 2
    assert one["latest_quote"]["differing_book_fields"] == ["bid_size"]
    assert two["latest_quote"]["event_age_ns"] == 60_000_000_000
    assert "first_receipt_at_utc" not in two["latest_quote"]
    assert three["latest_quote"] == {"status": "no_quote_event"}
    with pytest.raises(ValueError, match="outside the exact opening grid"):
        gap_grid.opening_quote_grid(
            [*rows, (opening + 3 * quotes.MINUTE, valid)], opening, minutes=3
        )


@pytest.mark.parametrize(("day", "daily_hour"), [("2025-03-07", 5), ("2025-03-10", 4)])
def test_daily_bars_use_eastern_midnight_and_five_minute_bars_use_regular_session(day, daily_hour):
    (session,) = schedule(day, day).itertuples()
    start, end, daily = timeframes.timeframe_window(day, session, "1Day")
    assert start == pd.Timestamp(day, tz="UTC") + pd.Timedelta(hours=daily_hour)
    assert end == start + pd.Timedelta(days=1)
    assert list(daily) == [start]
    regular_open, regular_close, five_minute = timeframes.timeframe_window(day, session, "5Min")
    assert (regular_open, regular_close) == (session.open, session.close)
    assert len(five_minute) == 78

    bar = {"o": 100, "h": 101, "l": 99, "c": 100, "v": 1}
    assert timeframes.bar_coverage([(start, bar)], daily) == {
        "expected_bars": 1,
        "records": 1,
        "positive_volume_bars": 1,
    }
    assert timeframes.bar_coverage([], five_minute)["records"] == 0
    assert (
        timeframes.bar_coverage([(regular_open, {**bar, "v": 0})], five_minute)[
            "positive_volume_bars"
        ]
        == 0
    )
    with pytest.raises(ValueError, match="outside the requested timeframe"):
        timeframes.bar_coverage([(start, bar)], five_minute)
    with pytest.raises(ValueError, match="duplicate"):
        timeframes.bar_coverage([(start, bar), (start, bar)], daily)


def test_clock_transition_cases_use_approved_sessions_on_both_sides():
    repo = Path(__file__).resolve().parents[1]
    calendar, _ = dst.approved_calendar(repo)
    cases = dst.transition_cases(calendar)
    assert list(cases) == ["2024-11-04", "2025-03-10", "2025-11-03", "2026-03-09"]
    march = cases["2025-03-10"]
    assert [row.Index.date().isoformat() for row in march.values()] == [
        "2025-03-07",
        "2025-03-10",
        "2025-03-11",
    ]
    assert [row.open.hour for row in march.values()] == [14, 13, 13]
    truncated = dst.transition_cases(schedule("2025-03-07", "2025-03-10"))
    assert list(truncated["2025-03-10"]) == ["before", "first_with_new_offset"]


def test_gap_opening_request_variants_preserve_the_same_inclusive_utc_bounds(tmp_path, monkeypatch):
    opening = pd.Timestamp("2025-03-10T13:30:00Z")
    requests = []

    def read_window(path, request, end, client):
        requests.append(request)
        assert end == opening + pd.Timedelta(minutes=1)
        return {"XLF": []}, {}

    monkeypatch.setattr(shapes, "read_bar_window", read_window)
    result = shapes.opening_variants(
        tmp_path, "iex", "2025-03-10", opening, ("XLF",), {"XLF": []}, None
    )

    assert list(result) == ["utc", "eastern_offset", "mapped_as_of_session"]
    utc, eastern, mapped = requests
    assert eastern["start"] == "2025-03-10T09:30:00-04:00"
    assert eastern["end"] == "2025-03-10T09:30:59.999999999-04:00"
    assert pd.Timestamp(eastern["start"]) == pd.Timestamp(utc["start"]) == opening
    assert pd.Timestamp(eastern["end"]) == pd.Timestamp(utc["end"])
    assert mapped == utc | {"asof": "2025-03-10"}
    assert eastern == utc | {key: eastern[key] for key in ("start", "end")}


def test_gap_request_shapes_count_minutes_that_move_or_lose_positive_volume():
    opening = pd.Timestamp("2025-03-10T13:30:00Z")
    minute = pd.Timedelta(minutes=1)
    baseline = [(opening, {"v": 4}), (opening + minute, {"v": 5})]
    repeated = [(opening + minute, {"v": 0}), (opening + 2 * minute, {"v": 5})]
    assert shapes.compare_minutes(baseline, repeated) == {
        "original_records": 2,
        "recheck_records": 2,
        "original_only_minutes": 1,
        "recheck_only_minutes": 1,
        "positive_volume_status_changes": 1,
    }
    with pytest.raises(ValueError, match="Duplicate minute"):
        shapes.compare_minutes(baseline, repeated + repeated)


def test_soxx_tape_c_minute_trade_eligibility_keeps_price_and_volume_separate():
    start = pd.Timestamp("2024-11-04T14:30:00Z")
    minute = pd.Timedelta(minutes=1)
    tick = pd.Timedelta(nanoseconds=1)
    end = start + 4 * minute
    regular = {"z": "C", "c": ["@"], "p": 100, "s": 1}
    rows = [
        (start, {**regular, "c": ["@", "I"]}),
        (start + minute - tick, {**regular, "c": ["I", "Q"]}),
        (start + minute, {**regular, "c": ["B"]}),
        (start + minute + tick, {**regular, "s": 0}),
        (start + 2 * minute, {**regular, "z": "B"}),
        (start + 2 * minute + tick, {**regular, "c": ["I", "?"]}),
    ]

    groups = soxx.minute_trades(rows, start, end)
    assert dict(groups) == {
        start: {"volume_only": 1, "no_bar_update": 1},
        start + minute: {"price_and_volume": 1, "zero_size": 1},
        start + 2 * minute: {"conditions_unresolved": 2},
    }
    assert [soxx.minute_status(groups[start + i * minute]) for i in range(4)] == [
        "no_price_eligible_trades",
        "price_eligible_trade_present",
        "trade_conditions_unresolved",
        "no_trade_records",
    ]
    with pytest.raises(ValueError, match="unordered or outside"):
        soxx.minute_trades([*rows, (end, regular)], start, end)
    with pytest.raises(ValueError, match="unordered or outside"):
        soxx.minute_trades(rows[::-1], start, end)


def test_eastern_calendar_day_preserves_the_three_minute_bar_segments():
    day = "2025-03-10"
    (session,) = schedule(day, day).itertuples()
    one_minute = pd.Timedelta(minutes=1)
    rows = [
        (session.open - one_minute, {"v": 1}),
        (session.open, {"v": 0}),
        (session.close - one_minute, {"v": 1}),
        (session.close, {"v": 1}),
    ]

    assert timeframes.minute_segments(rows, session) == {
        "before_regular_open": {"records": 1, "positive_volume_bars": 1},
        "regular": {"records": 2, "positive_volume_bars": 1},
        "after_regular_close": {"records": 1, "positive_volume_bars": 1},
    }


def test_screen_timeframe_audit_binds_candidates_and_keeps_paired_receipts_separate(
    tmp_path, monkeypatch
):
    config = tmp_path / "instrument_screen_v0.yaml"
    raw = b"frozen: true\ncandidates: [XLF, XLK]\ncontext: [SPY]\n"
    config.write_bytes(raw)
    day = "2025-03-10"
    monkeypatch.setattr(
        timeframes,
        "read_bar_gap_case",
        lambda _: {"gap_session_et": day, "sessions": {day: {}}},
    )
    calls = []

    def read_timeframe(path, feed, timeframe, start, end, expected, client, **options):
        calls.append((path.parent.parent.name, feed, timeframe, options["symbols"]))
        return {}

    monkeypatch.setattr(timeframes, "read_timeframe", read_timeframe)

    broad = timeframes.audit(tmp_path, None, screen_path=config)
    narrow = timeframes.audit(tmp_path, None)

    assert broad["instrument_screen"] == {
        "sha256": sha256(raw).hexdigest(),
        "candidates": ["XLF", "XLK"],
        "context": ["SPY"],
    }
    assert "instrument_screen" not in narrow
    assert calls == [
        (folder, feed, timeframe, symbols)
        for folder, symbols in (
            ("opening-gap-bar-timeframes-screen", ("XLF", "XLK", "SPY")),
            ("opening-gap-bar-timeframes", ("XLF", "SPY")),
        )
        for timeframe in ("5Min", "1Day", "1Min")
        for feed in ("iex", "sip")
    ]
    config.write_bytes(raw.replace(b"[SPY]", b"[XLF]"))
    with pytest.raises(ValueError, match="distinct symbols"):
        timeframes.read_instrument_screen(config)


def test_screen_trade_coverage_uses_only_iex_venue_records_from_sip():
    opening = pd.Timestamp("2025-03-10T13:30:00Z")
    rows = [
        (opening, {"x": "P", "c": [" "]}),
        (opening + pd.Timedelta(nanoseconds=1), {"x": "V", "c": [" ", "I"]}),
        (opening + pd.Timedelta(seconds=59), {"x": "V", "c": [" ", "F"]}),
    ]
    counts = screen_trades.opening_venue_counts(rows, opening, "sip")
    assert counts == {
        "all_records": 3,
        "iex_venue_records": 2,
        "iex_odd_lot_records": 1,
        "iex_records_without_odd_lot_code": 1,
        "iex_records_with_regular_sale_and_without_odd_lot_code": 1,
        "iex_venue_trade_status": "other_conditions_present",
    }
    with pytest.raises(ValueError, match="yielded a different venue"):
        screen_trades.opening_venue_counts(rows, opening, "iex")
    with pytest.raises(ValueError, match="outside the requested opening sequence"):
        screen_trades.opening_venue_counts(
            [*rows, (opening + quotes.MINUTE, {"x": "P", "c": [" "]})], opening, "sip"
        )
    request = gaps.minute_parameters("XLF,XLK,SPY", opening)
    client = screen_trades.ScreenOpeningTradeHistory(
        Credentials("unused-key", "unused-secret"), request
    )
    with pytest.raises(ValueError, match="exact frozen-screen opening trade request"):
        list(client.pages("trades", {**request, "symbols": "SPY"}))


def test_screen_trade_identity_preserves_nanosecond_differences_and_keeps_feeds_separate():
    opening = pd.Timestamp("2025-03-10T13:30:00Z")
    row = {"i": 1, "x": "V", "c": [" "], "p": 100, "s": 100, "z": "B"}
    iex = screen_trades.index_venue_trades(
        [(opening, row), (opening, {**row, "i": 2}), (opening, {**row, "i": 3})]
    )
    sip = screen_trades.index_venue_trades(
        [
            (opening, row),
            (opening, {**row, "i": 3, "x": "P"}),
            (opening, {**row, "i": 4}),
            (opening + pd.Timedelta(nanoseconds=1), {**row, "i": 2}),
        ]
    )
    assert screen_trades.compare_venue_trades(iex, sip) == {
        "exact_matches": 1,
        "shared_ids_with_differences": 1,
        "iex_only_ids": 1,
        "sip_only_iex_venue_ids": 1,
    }
    with pytest.raises(ValueError, match="Duplicate IEX trade ID"):
        screen_trades.index_venue_trades([(opening, row), (opening, row)])
