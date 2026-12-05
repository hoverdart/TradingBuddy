import json
import sys
from datetime import datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_distribution_notices as notices  # noqa: E402
import audit_spy_historical_cutoffs as historical  # noqa: E402
import audit_spy_opening_quote_boundaries as quote_boundaries  # noqa: E402
import audit_spy_volatility_inputs as spy  # noqa: E402


def test_historical_cta_audit_uses_the_later_leg_and_excludes_future_versions():
    mark = pd.Timestamp("2019-01-02T14:32:00Z")
    sample = {"cta_receipt": {"receipt_sha256": "cta"}, "iterations": []}
    for delay_ns, price, matches in (
        (-1, "100.00", True),
        (0, "100.01", False),
        (1, "100.02", True),
    ):
        sample["iterations"].append(
            {
                "transmitted_at_utc": (mark + pd.Timedelta(nanoseconds=delay_ns - 1)).isoformat(),
                "arca_participant": {
                    "transmitted_at_utc": (mark + pd.Timedelta(nanoseconds=delay_ns)).isoformat(),
                    "price_usd": price,
                    "matches_arca_closing_trade": matches,
                },
            }
        )
    assert historical.cta_close(sample, mark - pd.Timedelta(nanoseconds=2)) is None
    earlier = historical.cta_close(sample, mark - pd.Timedelta(nanoseconds=1))
    assert earlier["arca_last_price_usd"] == "100.00"
    selected = historical.cta_close(sample, mark)
    assert selected["first_pair_transmitted_at_utc"] == earlier["selected_pair_transmitted_at_utc"]
    assert selected["selected_pair_transmitted_at_utc"] == mark.isoformat()
    assert selected["arca_last_price_usd"] == "100.01"
    assert selected["matches_arca_closing_trade"] is False


def test_historical_formation_audit_withholds_distribution_terms_until_publication():
    mark = pd.Timestamp("2019-01-02T14:32:00Z")
    dates = ("2018-11-30", "2018-12-21")
    notice = {
        "asx_publication_upper_bound_utc": mark.isoformat(),
        "asx_announcement_id": "fixture",
        "usd_per_share": "1.23",
        "us_payable_date": "2019-01-31",
        "issuer_notice": {"receipt_sha256": "notice"},
    }
    archives = dict.fromkeys((*dates, "2019-01-18"), notice)
    before = historical.formation_distributions(dates, archives, mark - pd.Timedelta(nanoseconds=1))
    assert before == {
        dates[1]: {
            "asx_publication_upper_bound_utc": mark.isoformat(),
            "terms_public_by_formation_cutoff": None,
            "original_local_cash_credit_at_utc": None,
        }
    }
    at_cutoff = historical.formation_distributions(dates, archives, mark)
    assert at_cutoff.keys() == {dates[1]}
    terms = at_cutoff[dates[1]]["terms_public_by_formation_cutoff"]
    assert terms["usd_per_share"] == "1.23" and terms["us_payable_date"] == "2019-01-31"
    assert at_cutoff[dates[1]]["original_local_cash_credit_at_utc"] is None


def test_historical_opening_comparison_keeps_separate_quote_clocks_and_sizes():
    mark = pd.Timestamp("2019-01-02T14:32:00Z")
    earlier, later = mark - pd.Timedelta(nanoseconds=17), mark + pd.Timedelta(nanoseconds=24)
    left = {"bp": Decimal("99.9"), "ap": Decimal("100.0"), "bs": 2, "as": 5}
    right = {**left, "as": 3}
    before = {"status": "two_sided", "latest_event_at_utc": earlier.isoformat()}
    after = {"status": "present", "first_event_at_utc": later.isoformat()}
    result = quote_boundaries.compare_books(
        [(earlier, left)], before, [(later, right)], after, mark
    )
    assert result["latest_event_age_at_cutoff_ns"] == 17
    assert result["first_event_delay_after_cutoff_ns"] == 24
    assert result["bid_price_changed"] is False and result["ask_price_changed"] is False
    assert result["displayed_size_changed"] is True

    before["latest_event_at_utc"] = after["first_event_at_utc"] = mark.isoformat()
    conflict = quote_boundaries.compare_books([(mark, left)], before, [(mark, right)], after, mark)
    assert conflict["same_event_archive_conflict"] is True
    assert conflict["bid_price_changed"] is None and conflict["displayed_size_changed"] is None


@pytest.mark.parametrize(
    ("day", "displayed", "utc_minute"),
    [
        ("2018-12-21", "21/12/2018 9:42 am", "2018-12-20T22:42:00+00:00"),
        ("2019-06-21", "21/06/2019 9:08 am", "2019-06-20T23:08:00+00:00"),
    ],
)
def test_asx_release_minute_applies_sydney_time_and_rejects_duplicate_notice(
    day, displayed, utc_minute
):
    year = int(day[:4])
    identifier = notices.ANNOUNCEMENTS[day]
    heading = f"<h2>Announcements (SPY) Released between 01/01/{year} and 31/12/{year}</h2>"
    row = f"""<tr><td>{displayed}</td><td></td><td>
    <a href="/asx/v2/statistics/displayAnnouncement.do?display=pdf&amp;idsId={identifier}">
    Distribution Announcement 1 page</a></td></tr>"""
    expected = {day: identifier}
    assert notices.exchange_minutes((heading + row).encode(), year, expected) == {
        day: datetime.fromisoformat(utc_minute)
    }
    with pytest.raises(ValueError, match="ambiguous ASX distribution notice"):
        notices.exchange_minutes((heading + row + row).encode(), year, expected)


def test_issuer_notice_keeps_us_pay_date_separate_and_bounds_publication():
    text = """Distribution Announcement
    SPDR S&P 500 ETF Trust (SPY)
    A distribution of USD 1.431640 has been announced.
    Ex‐date    21 June 2019
    US pay Date 31 July 2019
    Expected AUD Pay Date 12 August 2019"""
    day = "2019-06-21"
    frozen = ("2019-07-31", Decimal("1.431640"))
    terms = notices.notice_terms(text)
    assert terms == (day, *frozen)
    opening = datetime.fromisoformat("2019-06-21T13:30:00+00:00")
    evidence = notices.compare_notice(day, terms, frozen, opening - timedelta(minutes=1), opening)
    assert evidence["asx_publication_upper_bound_utc"] == opening.isoformat()
    assert evidence["public_by_us_ex_date_open"] is True
    assert (
        notices.compare_notice(day, terms, frozen, opening, opening)["public_by_us_ex_date_open"]
        is False
    )

    with pytest.raises(ValueError, match="lacks unique USD amount, ex-date, or U.S. payable date"):
        notices.notice_terms(text.replace("US pay Date 31 July 2019", ""))
    with pytest.raises(ValueError, match="notice disagrees"):
        notices.compare_notice(day, terms, (frozen[0], Decimal("1.431641")), opening, opening)


def test_formation_uses_previous_calendar_month_and_its_baseline():
    calendar = spy.schedule(spy.START, spy.LAST_FORMATION)
    clocks = spy.monthly_clocks()
    windows = spy.formation_windows(calendar, clocks)
    assert len(windows) == 12
    january = windows["2019-01-02"]
    assert january[:2] == ("2018-11-30", "2018-12-03")
    assert january[-1] == "2018-12-31"
    assert "2018-12-05" not in january
    assert len(january) == 20
    assert windows["2019-12-02"][-1] == "2019-11-29"
    assert all(dates[-1] < session for session, dates in windows.items())

    with pytest.raises(ValueError, match="Incomplete calendar around 2019-01-02"):
        spy.formation_windows(calendar.iloc[1:], clocks)


def test_distribution_reconciliation_flags_dates_amounts_and_payable_status():
    issuer = {
        "2018-12-21": ("2019-01-31", Decimal("1.1000000000000000001")),
        "2019-03-15": ("2019-04-30", Decimal("2")),
        "2019-06-21": ("2019-07-31", Decimal("3")),
    }
    vendor = [
        {"symbol": "SPY", "ex_date": "2018-12-21", "rate": Decimal("1.1")},
        {"symbol": "SPY", "ex_date": "2019-03-15", "rate": 2, "pay_date": "2019-05-01"},
        {"symbol": "SPY", "ex_date": "2019-09-20", "rate": 4},
    ]
    payload = {"corporate_actions": {"cash_dividends": vendor}}
    result = spy.distributions([payload], issuer)
    assert result["issuer_only"] == ["2019-06-21"]
    assert result["vendor_only"] == ["2019-09-20"]
    assert result["matched_ex_dates"] == {
        "2018-12-21": {
            "exact_amount_match": False,
            "issuer_payable_date": "2019-01-31",
            "vendor_payable_date_status": "missing",
        },
        "2019-03-15": {
            "exact_amount_match": True,
            "issuer_payable_date": "2019-04-30",
            "vendor_payable_date_status": "differs",
        },
    }
    with pytest.raises(ValueError, match="Invalid or ambiguous SPY cash distribution"):
        spy.distributions([payload, payload], issuer)


def test_audit_replays_quarantined_inputs_and_keeps_gaps(tmp_path, monkeypatch):
    sessions = spy.schedule(spy.START, spy.LAST_FORMATION).index
    issuer_calls = []

    def issuer(symbol, path, fetch, *, start, end):
        issuer_calls.append((symbol, fetch, start, end))
        if fetch:
            path.write_text("archived issuer response", encoding="utf-8")
        return {"2018-12-21": ("2019-01-31", Decimal("1.1000000000000000001"))}

    class Client:
        def pages(self, kind, request):
            assert request["symbols"] == "SPY"
            stamp = request["start"]
            if kind == "corporate_actions":
                body = (
                    b'{"corporate_actions":{"cash_dividends":[{"symbol":"SPY",'
                    b'"ex_date":"2018-12-21","rate":1.1000000000000000001}]}}'
                )
            elif request.get("timeframe") == "1Day":
                rows = [
                    {"t": spy.day_label(day).isoformat(), "c": 10, "v": 1}
                    for day in sessions
                    if request["adjustment"] != "raw" or day != sessions[0]
                ]
                body = json.dumps({"bars": {"SPY": rows}}).encode()
            elif kind == "bars":
                body = json.dumps({"bars": {"SPY": [{"t": stamp, "o": 10, "v": 1}]}}).encode()
            else:
                event = request["end"] if stamp.startswith("2019-07-01") else stamp
                quote = {"t": event, "bp": 10, "ap": 11, "bs": 1, "as": 1}
                body = json.dumps({"quotes": {"SPY": [quote]}}).encode()
            yield Page(body, json.loads(body), request, "2026-12-04T05:00:00Z")

    monkeypatch.setattr(spy, "issuer_payments", issuer)
    root = tmp_path / "quarantine" / "spy"
    report = spy.audit(root, Client())
    assert spy.audit(root) == report
    assert issuer_calls == [
        ("SPY", True, "2018-11-30", "2019-12-31"),
        ("SPY", False, "2018-11-30", "2019-12-31"),
    ]
    assert report["close_scaling"] == "unavailable"
    assert report["daily_close_counts"]["raw"] == {"missing": 1, "present": 250}
    assert report["actions"]["matched_ex_dates"]["2018-12-21"]["exact_amount_match"]
    assert len(report["source_hashes"]) == 28
    january = report["decisions"]["2019-01-02"]
    assert january["required_close_failures"] == {"raw": {"2018-11-30": "missing"}, "split": {}}
    assert january["opening_mark_utc"] == "2019-01-02T14:32:00+00:00"
    assert january["exact_minute"] == "present"
    july = report["decisions"]["2019-07-01"]
    assert july["opening_mark_utc"] == "2019-07-01T13:32:00+00:00"
    assert july["first_quote_in_five_seconds"] == {"status": "missing", "events": 0}
