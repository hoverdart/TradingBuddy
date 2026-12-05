import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_month_turn_cash_evidence as cash  # noqa: E402
import audit_spy_month_turn_coverage as month_turn  # noqa: E402
import audit_spy_month_turn_quote_clocks as quote_clocks  # noqa: E402


def test_month_turn_uses_complete_calendar_before_checking_split_bounds():
    (pair,) = month_turn.month_turn_pairs("2025-12-30", "2026-01-13").values()
    assert pair["status"] == "within_scope"
    assert pair["turn"]["entry_session_et"] == "2025-12-30"
    assert pair["turn"]["exit_session_et"] == "2026-01-06"
    assert pair["control"]["entry_session_et"] == "2026-01-07"
    assert pair["control"]["exit_session_et"] == "2026-01-13"
    assert pair["turn"]["elapsed_seconds"] != pair["control"]["elapsed_seconds"]

    (boundary,) = month_turn.month_turn_pairs("2025-12-31", "2026-01-13").values()
    assert boundary == {**pair, "status": "crosses_scope_boundary"}
    assert month_turn.summarize({"2025-12-31": boundary}, {})["counts"] == {
        "crosses_scope_boundary": 1
    }


def test_shortened_session_stays_in_the_exposure_and_evidence_stays_separate():
    pairs = month_turn.month_turn_pairs("2024-11-27", "2024-12-11")
    (pair,) = pairs.values()
    assert pair["turn"]["shortened_exposure_sessions_et"] == ["2024-11-29"]
    marks = month_turn.close_marks("present", ["event"])
    observations = {
        window[f"{side}_session_et"]: marks.copy()
        for window in (pair["turn"], pair["control"])
        for side in ("entry", "exit")
    }
    observations[pair["control"]["entry_session_et"]] = month_turn.close_marks("missing", ["event"])
    summary = month_turn.summarize(pairs, observations)
    assert summary["counts"]["within_scope"] == 1
    assert summary["counts"]["has_shortened_exposure_session"] == 1
    assert summary["counts"]["paired_arca_official_close_event"] == 1
    assert "paired_arca_closing_trade" not in summary["counts"]


def test_final_minute_requires_a_unique_completed_bar_at_the_scheduled_close():
    day = "2024-11-29"
    close = pd.Timestamp("2024-11-29T18:00:00Z")
    start = close - month_turn.MINUTE
    row = {
        "session_date": day,
        "event_time": start,
        "bar_start": start,
        "bar_end": close,
        "available_at": close,
        "availability_basis": month_turn.HISTORICAL_BAR_AVAILABILITY,
        "regular_session": True,
    }
    assert month_turn.final_minutes(pd.DataFrame([row]), {day: close}) == {day: True}
    for invalid in (
        [row, row],
        [{**row, "available_at": close + pd.Timedelta(microseconds=1)}],
        [{**row, "event_time": start - month_turn.MINUTE}],
    ):
        assert month_turn.final_minutes(pd.DataFrame(invalid), {day: close}) == {day: False}


def test_quote_clocks_keep_the_broker_reference_earlier_and_flag_early_close():
    regular = quote_clocks.clock_windows(pd.Timestamp("2025-07-02T20:00:00Z"))
    assert regular == {
        "broker_reference": (pd.Timestamp("2025-07-02T19:50:00Z"), "published_clock"),
        "venue_freeze": (pd.Timestamp("2025-07-02T19:59:00Z"), "published_clock"),
    }
    early = quote_clocks.clock_windows(pd.Timestamp("2025-07-03T17:00:00Z"))
    assert early == {
        "broker_reference": (pd.Timestamp("2025-07-03T16:50:00Z"), "shortened_session_unverified"),
        "venue_freeze": (pd.Timestamp("2025-07-03T16:59:00Z"), "published_clock"),
    }


def test_historical_request_excludes_the_exact_cutoff(tmp_path, monkeypatch):
    cutoff = pd.Timestamp("2025-07-02T19:50:00Z")
    stamp = cutoff - pd.Timedelta(nanoseconds=13)
    archive = tmp_path / "window.json"

    def history(path, symbols, end, feed, client, *, lookback):
        assert path == archive and symbols == ("SPY",) and feed == "sip"
        assert end == cutoff - pd.Timedelta(nanoseconds=1)
        assert end - lookback == cutoff - pd.Timedelta(seconds=5)
        return {"SPY": [(stamp, {"bp": "500", "ap": "500.01"})]}, {
            "receipt_sha256": "digest",
            "page_count": 1,
            "retrieved_at_utc": [cutoff + pd.Timedelta(days=1)],
            "statuses": {
                "SPY": {
                    "status": "two_sided",
                    "events": 1,
                    "latest_event_at_utc": stamp.isoformat(),
                }
            },
        }

    monkeypatch.setattr(quote_clocks, "quote_history", history)
    result = quote_clocks.window_quotes(archive, cutoff, "published_clock", None)
    assert result["event_age_ns"] == 13
    assert result["spread_bps"] == 0.199998


def test_pair_with_shortened_clock_can_have_quotes_and_an_unresolved_broker_cutoff():
    pairs = {
        "month": {"turn_entry": "a", "turn_exit": "b", "control_entry": "c", "control_exit": "d"}
    }
    sessions = {
        day: {
            clock: {"status": "two_sided", "cutoff_basis": "published_clock"}
            for clock in quote_clocks.CLOCKS
        }
        for day in "abcd"
    }
    sessions["c"]["broker_reference"]["cutoff_basis"] = "shortened_session_unverified"
    assert quote_clocks.pair_counts(pairs, sessions) == {
        "calendar_pairs": 1,
        "two_sided_at_broker_reference": 1,
        "two_sided_at_venue_freeze": 1,
        "two_sided_at_published_venue_freeze": 1,
    }


def test_turn_cash_keeps_distribution_entitlement_separate_from_payable_dates():
    pairs = month_turn.month_turn_pairs("2025-12-30", "2026-01-13")
    distributions = {
        "2025-12-19": "2026-01-05",
        "2025-12-30": "2026-01-08",
        "2026-01-06": "2026-02-02",
    }
    result = cash.cash_evidence(pairs, distributions, {"2026-01-06": "2026-01-07"})
    row = result["month_end_sessions"]["2025-12-31"]
    assert row["turn"]["distribution_ex_dates_held"] == ["2026-01-06"]
    assert row["turn"]["distribution_payables_by_ex_date"] == {"2025-12-19": "2026-01-05"}
    assert row["control"]["distribution_ex_dates_held"] == []
    assert row["control"]["distribution_payables_by_ex_date"] == {"2025-12-30": "2026-01-08"}
    assert row["cross_arm_cash_status"] == "same_date_cash_credit_time_unobserved"
    assert row["turn"]["same_arm_cash_status"] == "no_next_entry_in_scope"
    assert cash.settlement_status("2026-01-07", "2026-01-08") == "settles_before_entry_date"
    assert cash.settlement_status("2026-01-07", "2026-01-06") == "settles_after_entry_date"
    assert cash.settlement_status(None, "2026-01-06") == "settlement_date_unresolved"


def test_issuer_schedule_uses_the_spy_group_and_keeps_excise_conditional():
    text = """
    Calendar Year 2026
    Ex Date     Record Date    Payable Date
    March       3/20/2026      3/20/2026      4/30/2026     S&P 500 ETF Trust (SPY)
    December    12/18/2026     12/18/2026    1/29/2027
    Potential Excise Distribution  12/31/2026  12/31/2026  1/29/2027
    Ex Date     Record Date    Payable Date
    December    12/21/2026     12/21/2026    12/23/2026    Other funds
    Potential Excise Distribution  12/31/2026  12/31/2026  1/5/2027
    """
    regular, excise = cash.schedule_terms([text])
    assert regular == {
        "ex_date_et": "2026-12-18",
        "page": 1,
        "payable_date": "2027-01-29",
        "record_date": "2026-12-18",
        "status": "scheduled",
    }
    assert excise == {
        **regular,
        "ex_date_et": "2026-12-31",
        "record_date": "2026-12-31",
        "status": "potential_excise",
    }
