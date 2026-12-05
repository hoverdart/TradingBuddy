import json
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from fractions import Fraction
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_arca_after_close_trades as late_close  # noqa: E402
import audit_spy_cta_eod_summary as cta_summary  # noqa: E402
import audit_spy_nyse_eod_samples as eod  # noqa: E402
import audit_spy_official_close_coverage as official  # noqa: E402
import trace_sip_daily_closes as daily_close  # noqa: E402


def test_cta_close_summary_keeps_iterations_and_market_centers_separate():
    session = date(2019, 8, 12)
    close = datetime(2019, 8, 12, 20, tzinfo=UTC)
    header = ",".join(cta_summary.COLUMNS)
    rows = [
        "Mon Aug 12 21:58:27 EDT 2019 prod",
        header,
        "ConsEOD,_16:15:11.827,_1.1,SPY   ,Equity,NSDQ,_,288.12,NYSE-ARCA",
        "PartEOD,_16:15:11.827,_1.2,SPY   ,Equity,NYSE-ARCA,_,288.07,",
        "ConsEOD,_21:05:56.521,_2.1,SPY   ,Equity,NYSE-ARCA,_,288.07,NYSE-ARCA",
        "PartEOD,_21:05:56.521,_2.2,SPY   ,Equity,NYSE-ARCA,_,288.07,",
        "total 4",
    ]
    result = cta_summary.read_summary("\n".join(rows).encode(), session, close)
    first, late = result["iterations"]
    assert result["row_count"] == 4
    assert late["transmitted_at_utc"] == "2019-08-13T01:05:56.521000+00:00"
    assert first["consolidated"]["last_participant"] == "NSDQ"
    assert first["consolidated"]["price_usd"] == "288.12"
    assert first["arca_participant"]["price_usd"] == late["consolidated"]["price_usd"] == "288.07"
    cta_summary.compare_iteration(first, Fraction("288.12"), Fraction("288.07"), set(), None)
    assert first["consolidated"]["matches_alpaca_raw_daily"] is True
    assert first["arca_participant"]["matches_alpaca_raw_daily"] is False
    assert first["arca_participant"]["matches_arca_official_close_message"] is None

    for malformed, message in (
        ([*rows[:-1], "total 3"], "Invalid CTA EOD summary row"),
        ([*rows[:2], rows[2].replace(",_,", ",20190809,"), *rows[3:]], "carried-forward"),
        ([*rows[:-1], rows[-2], "total 5"], "duplicate"),
        ([*rows[:-2], "total 3"], "complete SPY close pair"),
    ):
        with pytest.raises(ValueError, match=message):
            cta_summary.read_summary("\n".join(malformed).encode(), session, close)


def test_cta_legacy_summary_checks_tape_b_and_uses_eastern_daylight_time():
    session = date(2019, 3, 11)
    close = datetime(2019, 3, 11, 20, tzinfo=UTC)
    rows = [
        "Mon Mar 11 20:48:17 EST 2019 prod",
        ",".join(cta_summary.LEGACY_COLUMNS),
        "Equity,Con_EOD,B,000536647,_16:15:05.444,SPY,,NSDQ,,_276.28,_273.45,_275.66,"
        "92210510, , ,Not_Bkrpt,,",
        "Equity,Part_EOD,B,000536656,_16:15:05.445,SPY,,NYSE_ARCA,,_276.28,_273.47,_275.65,"
        "13942362,_273.81,0-",
        "3",
    ]
    result = cta_summary.read_summary("\n".join(rows).encode(), session, close)
    (entry,) = result["iterations"]
    assert result["summary_file_created_at_utc"] == "2019-03-12T00:48:17+00:00"
    assert entry["transmitted_at_utc"] == "2019-03-11T20:15:05.444000+00:00"
    assert entry["consolidated"]["last_participant"] == "NSDQ"
    assert entry["consolidated"]["price_usd"] == "275.66"
    assert entry["arca_participant"]["last_participant"] == "NYSE-ARCA"
    assert entry["arca_participant"]["transmitted_at_utc"] == "2019-03-11T20:15:05.445000+00:00"
    assert entry["arca_participant"]["price_usd"] == "275.65"
    rows[2] = rows[2].replace(",Con_EOD,B,", ",Con_EOD,A,")
    with pytest.raises(ValueError, match="SPY tape or asset class disagrees"):
        cta_summary.read_summary("\n".join(rows).encode(), session, close)


def test_full_grid_keeps_successful_dates_and_reports_missing_or_invalid_dates(
    tmp_path, monkeypatch
):
    dates = pd.to_datetime(["2019-10-07", "2019-10-08", "2019-10-09"])
    close = pd.Timestamp("2019-10-07T20:00:00Z")
    calendar = pd.DataFrame(
        {"close": [close + pd.Timedelta(days=i) for i in range(3)]}, index=dates
    )
    prices = dict.fromkeys((day.date().isoformat() for day in dates), Fraction("288.07"))
    monkeypatch.setattr(cta_summary, "bound_daily_bars", lambda _: (calendar, prices, "raw"))
    monkeypatch.setattr(
        cta_summary, "bound_auctions", lambda *_: ({}, {"archive_sha256": "auction"})
    )
    monkeypatch.setattr(cta_summary, "inventory", lambda *_: {"files_listed": 3})

    fixture = {"row_count": 207, "iterations": []}

    def compare(day, *_):
        if day == "2019-10-08":
            raise OSError("public file unavailable")
        if day == "2019-10-09":
            raise ValueError("no complete SPY close pair")
        return fixture

    monkeypatch.setattr(cta_summary, "compare_day", compare)
    partial = cta_summary.audit(tmp_path, full_grid=True)
    assert partial["status"] == "incomplete" and partial["dates_verified"] == 1
    assert partial["samples"] == {"2019-10-07": fixture}
    assert partial["failures"] == {
        "2019-10-08": {"error": "OSError", "detail": "public file unavailable"},
        "2019-10-09": {"error": "ValueError", "detail": "no complete SPY close pair"},
    }

    monkeypatch.setattr(cta_summary, "compare_day", lambda *_: fixture)
    complete = cta_summary.audit(tmp_path, full_grid=True)
    assert complete["status"] == "verified" and complete["dates_verified"] == 3
    assert list(complete["samples"]) == list(prices)
    assert complete["failures"] == {}


def test_cta_grid_summary_counts_differences_across_versions_and_sources():
    def iteration(arca, consolidated):
        row = {
            "arca_participant": {"price_usd": arca},
            "consolidated": {"price_usd": consolidated},
        }
        cta_summary.compare_iteration(row, Fraction("100.01"), Fraction("100.00"), set(), None)
        return row

    date_one, date_two = "2019-10-07", "2019-10-08"
    report = cta_summary.summarize_grid(
        {
            date_one: {
                "row_count": 207,
                "iterations": [iteration("100.00", "100.01"), iteration("100.00", "100.00")],
            },
            date_two: {"row_count": 211, "iterations": [iteration("100", "100.00")]},
        }
    )
    assert report["archive_rows_verified"] == 418
    assert report["spy_summary_iterations_verified"] == 3
    assert report["fields"]["arca_participant"] == {
        "arca_closing_trade": {
            "matching_iterations": 3,
            "differing_iterations": 0,
            "differing_sessions_et": [],
        },
        "alpaca_raw_daily": {
            "matching_iterations": 0,
            "differing_iterations": 3,
            "differing_sessions_et": [date_one, date_two],
        },
        "sessions_with_price_changes_et": [],
    }
    consolidated = report["fields"]["consolidated"]
    assert consolidated["arca_closing_trade"] == {
        "matching_iterations": 2,
        "differing_iterations": 1,
        "differing_sessions_et": [date_one],
    }
    assert consolidated["sessions_with_price_changes_et"] == [date_one]


def test_audit_keeps_late_arca_corrections_within_the_terminal_receipt_clock(tmp_path):
    session = date(2026, 12, 4)
    start, end = late_close.window(session)
    complete = end + late_close.DELAYED_SIP_LAG
    terminal = datetime(2026, 12, 5, 2, tzinfo=UTC)

    def trade(stamp, identity, condition, venue="P"):
        return {"t": stamp, "i": identity, "c": [condition], "x": venue, "z": "B", "p": 100.12}

    class History:
        def pages(self, kind, request):
            assert kind == "trades"
            assert request["symbols"] == "SPY"
            assert request["feed"] == "sip"
            assert request["start"] == "2026-12-04T21:00:00+00:00"
            assert request["end"] == "2026-12-05T00:59:59.999999999+00:00"
            first = {
                "trades": {"SPY": [trade(start.isoformat(), 1, "6")]},
                "next_page_token": "next",
            }
            second = {
                "trades": {
                    "SPY": [
                        trade("2026-12-04T21:00:00.100Z", 2, "M"),
                        trade("2026-12-04T22:30:00Z", 3, "9", venue="N"),
                        trade("2026-12-04T23:30:00.000000001Z", 4, "9"),
                    ]
                },
                "next_page_token": None,
            }
            yield Page(
                json.dumps(first).encode(),
                first,
                request,
                (terminal - timedelta(seconds=1)).isoformat(),
            )
            yield Page(
                json.dumps(second).encode(),
                second,
                {**request, "page_token": "next"},
                terminal.isoformat(),
            )

    assert late_close.audit(tmp_path, session, complete, History())["status"] == (
        "awaiting_late_session_history"
    )
    assert late_close.audit(tmp_path, session, terminal)["status"] == "archive_unavailable"
    assert late_close.audit(tmp_path, session, terminal, History())["status"] == "verified"
    before_receipt = late_close.audit(tmp_path, session, terminal - timedelta(microseconds=1))
    assert before_receipt["status"] == "archive_not_yet_received"
    assert "arca_close_records" not in before_receipt
    visible = late_close.audit(tmp_path, session, terminal)
    assert visible["terminal_page_received_at_utc"] == terminal.isoformat()
    assert visible["original_market_receipt_times"] == "unobserved"
    assert visible["sip_trade_records"] == 4
    records = visible["arca_close_records"]
    assert [record["trade_id"] for record in records["closing_trade"]] == [1]
    assert [record["trade_id"] for record in records["official_close"]] == [2]
    assert records["consolidated_close_correction"] == [
        {
            "event_at_utc": "2026-12-04T23:30:00.000000001+00:00",
            "trade_id": 4,
            "price_usd": "100.12",
            "conditions": ["9"],
        }
    ]


def test_audit_excludes_the_8_pm_boundary():
    start, end = late_close.window(date(2026, 12, 4))
    trade = {"i": 1, "c": ["9"], "x": "P", "z": "B", "p": 100}
    rows = [(end - pd.Timedelta(nanoseconds=1), trade)]
    assert (
        len(late_close.sale_condition_records(rows, start, end)["consolidated_close_correction"])
        == 1
    )
    with pytest.raises(ValueError, match="trade time or listing tape"):
        late_close.sale_condition_records([(end, trade)], start, end)


def test_official_close_coverage_keeps_late_and_conflicting_messages_separate():
    close = pd.Timestamp("2019-11-29T18:00:00Z")
    closing_trade = {"x": "P", "c": "6", "t": close.isoformat(), "p": 100.12}
    late = {**closing_trade, "c": "M", "t": (close + official.MINUTE).isoformat()}
    daily_bar = Fraction("100.12")

    report = official.official_close_evidence([closing_trade, late], close, daily_bar)
    assert report["official_close_first_minute_events_utc"] == []
    assert report["raw_bar_matches_first_minute_official_close"] is None
    assert report["raw_bar_matches_later_official_close"] is True

    first = {**closing_trade, "c": "M"}
    assert official.official_close_evidence([first], close, daily_bar)[
        "raw_bar_matches_first_minute_official_close"
    ]
    conflicting = {**first, "t": (close + pd.Timedelta(seconds=1)).isoformat(), "p": 100.13}
    report = official.official_close_evidence([first, conflicting], close, daily_bar)
    assert len(report["official_close_first_minute_events_utc"]) == 2
    assert report["raw_bar_matches_first_minute_official_close"] is None


def test_nyse_sample_preserves_distinct_close_fields_and_checks_exchange_identity():
    day = "2019-10-07"
    quote = {
        **eod.IDENTITY,
        "Trade Date": "20191007",
        "Primary Exchange Close Price": "100.01",
        "Consolidated Close Price": "100.02",
    }
    text = "|".join(quote) + "|Issue Name\n" + "|".join(quote.values()) + "|Sample × Fund\n"
    xml_tags = {field.replace(" ", "_"): value for field, value in quote.items()}
    xml_fields = "".join(f"<{tag}>{value}</{tag}>" for tag, value in xml_tags.items())
    xml = f"<ArcaEODIndexReport><IssueSymbol>{xml_fields}</IssueSymbol></ArcaEODIndexReport>"
    expected = {
        "Primary Exchange Close Price": Decimal("100.01"),
        "Consolidated Close Price": Decimal("100.02"),
    }
    assert eod.price_fields(eod.text_rows(text.encode("latin-1"), ("SPY",))["SPY"], day) == expected
    assert eod.price_fields(eod.xml_rows(xml.encode(), ("SPY",))["SPY"], day) == expected
    with pytest.raises(ValueError, match="date or instrument identity"):
        eod.price_fields({**quote, "Primary Exchange": "T"}, day)
    with pytest.raises(ValueError, match="positive prices"):
        eod.price_fields({**quote, "Primary Exchange Close Price": "0"}, day)


def test_nyse_sample_rejects_missing_and_duplicate_cohort_rows():
    first = {"Symbol": "XLV"}
    second = {"Symbol": "XLF"}
    assert eod.select_rows([first, second], ("XLV", "XLF")) == {"XLV": first, "XLF": second}
    with pytest.raises(ValueError, match="missing a requested symbol"):
        eod.select_rows([first], ("XLV", "XLF"))
    with pytest.raises(ValueError, match="duplicate NYSE report row for XLV"):
        eod.select_rows([first, first, second], ("XLV", "XLF"))


def test_daily_close_trace_preserves_repeat_clocks_and_withholds_ambiguous_prices():
    start = pd.Timestamp("2019-10-07T20:00:00Z")
    end = start + pd.Timedelta(minutes=1)

    def trade(seconds, identity, price, conditions):
        return (
            start + pd.Timedelta(seconds=seconds),
            {"i": identity, "x": "T", "z": "B", "p": price, "s": 100, "c": conditions},
        )

    rows = [
        trade(0, 1, 120, [" ", "6"]),
        trade(1, 1, 120, [" ", "6"]),
        trade(2, 2, 121, ["6", "I"]),
        trade(3, 3, 122, ["P"]),
    ]
    raw, official_price = Fraction(120), Fraction(119)
    report = daily_close.trace_rows(rows, start, end, raw, official_price)
    assert report["repeated_trade_records_with_consistent_terms"] == 1
    assert report["last_close_updating_event_utc"] == rows[1][0].isoformat()
    assert report["count_by_daily_close_condition"] == {
        "updates_close": 2,
        "excluded": 1,
        "first_only": 1,
    }
    assert report["matches_raw_daily_bar"] is True
    assert report["matches_nyse_primary_close"] is False
    with_unknown = [*rows, trade(4, 4, 118, ["?"])]
    unresolved = daily_close.trace_rows(with_unknown, start, end, raw, official_price)
    assert unresolved["matches_raw_daily_bar"] is None
    with_tie = [*rows[:2], trade(1, 5, 118, ["6"]), *rows[2:]]
    unresolved = daily_close.trace_rows(with_tie, start, end, raw, official_price)
    assert unresolved["matches_raw_daily_bar"] is None
