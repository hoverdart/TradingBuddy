import json
import sys
from base64 import b64encode
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_expiration_close_auctions as auctions  # noqa: E402
import audit_expiration_close_quotes as expiration  # noqa: E402
import audit_expiration_open_interest as open_interest  # noqa: E402
import audit_expiration_option_series as option_series  # noqa: E402
import audit_shared_spy_close_quote as shared  # noqa: E402
import observe_expiration_close_quotes as live  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402
from compare_iex_opening_quotes import quote_request  # noqa: E402

from tradingbuddy.data.alpaca import Page  # noqa: E402


def test_closing_windows_match_eastern_time_and_exclude_the_close():
    october = expiration.session_windows(date(2026, 10, 16))
    november = expiration.session_windows(date(2026, 11, 20))
    assert october["preceding_reference"] == (
        pd.Timestamp("2026-10-16T19:49:00Z"),
        pd.Timestamp("2026-10-16T19:50:00Z"),
    )
    start, close = november["final_regular_minute"]
    assert start == pd.Timestamp("2026-11-20T20:59:00Z")
    assert close == pd.Timestamp("2026-11-20T21:00:00Z")
    assert quote_request("SPY", start, close)["end"] == "2026-11-20T20:59:59.999999999+00:00"
    with pytest.raises(ValueError, match="full equity session"):
        expiration.session_windows(date(2026, 11, 27))


def test_closing_auction_replay_preserves_ambiguous_matches_and_clocks(tmp_path):
    day = date(2026, 11, 20)
    close, end, parameters = auctions.request_bounds(day)
    assert close.isoformat() == "2026-11-20T21:00:00+00:00"
    assert parameters["end"] == "2026-11-20T21:00:59.999999999+00:00"
    event = (close + pd.Timedelta(nanoseconds=42)).isoformat()
    mark = {"t": event, "x": "P", "c": "6", "s": 1_000, "p": 123.45}
    trade = {**mark, "c": ["M", "6"]}

    class Source:
        def pages(self, kind, request):
            assert request == parameters
            if kind == "auctions":
                # An unrelated venue cannot make the SPY print ambiguous.
                rows = [{"d": str(day), "c": [mark, {**mark, "x": "Q"}]}]
                batches = [{"SPY": rows}, {"XLF": rows}]
            else:
                batches = [{"SPY": [trade], "XLF": [trade, {**trade, "s": 42}]}]
            for index, batch in enumerate(batches):
                token = "second" if index + 1 < len(batches) else None
                payload = {kind: batch, "next_page_token": token}
                receipt = (end + pd.Timedelta(seconds=index + 1)).isoformat()
                yield Page(json.dumps(payload).encode(), payload, request, receipt)
                request = {**parameters, "page_token": token}

    report = auctions.session_readout(tmp_path, day, Source())
    assert report == auctions.session_readout(tmp_path, day, None)
    assert report["original_market_receipt_times"] == "unobserved"
    assert len(report["archives"]["auctions"]["page_receipts_utc"]) == 2
    spy = report["symbols"]["SPY"]
    assert spy["auction_endpoint"]["event_ns_after_scheduled_close"] == 42
    assert spy["trade_endpoint"]["shares"] == 1_000
    assert spy["agreement"] == {
        "timestamp_matches": True,
        "shares_match": True,
        "price_matches": True,
    }
    xlf = report["symbols"]["XLF"]
    assert xlf["trade_endpoint"] == {"status": "ambiguous", "candidate_count": 2}
    assert "agreement" not in xlf


def test_closing_trade_audit_rejects_a_print_at_the_upper_boundary():
    start, end, _ = auctions.request_bounds(date(2026, 11, 20))
    row = {"t": end.isoformat(), "x": "P", "c": ["6"], "s": 1_000, "p": 123.45}
    with pytest.raises(ValueError, match="outside the closing print window"):
        auctions.marked_trades([{"trades": {"SPY": [row]}}], start, end)


def test_occ_receipt_uses_the_reference_cutoff_and_keeps_roots_separate(tmp_path, monkeypatch):
    day = date(2026, 12, 11)
    earliest, cutoff = option_series.study_bounds(day)
    assert (earliest.hour, earliest.minute, cutoff.hour, cutoff.minute) == (20, 40, 20, 49)
    now = cutoff + timedelta(minutes=1)
    monkeypatch.setattr(option_series, "now_utc", lambda: now)
    body = (
        f"Series Search Results for SPY\n{option_series.HEADER}\t\n"
        "SPY\t\t2026\t12\t11\t650\t000\tC P\t123\t0\t0\n"
        "2SPY\t\t2026\t12\t11\t650\t000\tP\t0\t42\t0\n"
        "SPY\t\t2026\t12\t18\t650\t500\tC\t10\t0\t0\n"
    ).encode()
    record = {
        "url": option_series.request_url("SPY"),
        "requested_at_utc": earliest.isoformat(),
        "received_at_utc": cutoff.isoformat(),
        "http_status": 200,
        "error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": b64encode(body).decode(),
    }
    path = tmp_path / "SPY.json"
    path.write_text(json.dumps(record))
    assert option_series.read_symbol(tmp_path, "SPY", day, fetch=False) == {
        "status": "unavailable_at_cutoff"
    }
    record["received_at_utc"] = (cutoff - timedelta(microseconds=1)).isoformat()
    path.write_text(json.dumps(record))
    report = option_series.read_symbol(tmp_path, "SPY", day, fetch=False)
    assert report["available_at_utc"] == record["received_at_utc"]
    assert report["open_interest_source_date"] is None
    assert report["expirations"] == {
        "2026-12-11": {"root_rows": 1, "calls": 1, "puts": 1, "other_root_rows": 1},
        "2026-12-18": {"root_rows": 1, "calls": 1, "puts": 0, "other_root_rows": 0},
    }


def test_occ_rejects_a_second_row_for_the_same_series():
    day = date(2026, 12, 18)
    body = (
        f"Series Search Results for XLF\n{option_series.HEADER}\n"
        "XLF\t\t2026\t12\t18\t60\t000\tC P\t100\t25\t0\n"
        "XLF\t\t2026\t12\t18\t60\t000\tC\t50\t0\t0\n"
    ).encode()
    with pytest.raises(ValueError, match="Duplicate OCC option series"):
        option_series.series_counts(body, "XLF", (day,))


def test_expired_catalog_keeps_missing_and_distinct_open_interest_dates_separate():
    expiry = date(2026, 11, 20)
    prior = date(2026, 11, 19)
    base = {
        "expiration_date": str(expiry),
        "underlying_symbol": "SPY",
        "root_symbol": "SPY",
        "type": "call",
        "status": "inactive",
    }
    terms = [
        ("0", "2026-11-19"),
        ("140", "2026-11-18"),
        ("20", "2026-11-20"),
        ("17", None),
        (None, "2026-11-19"),
        (None, None),
    ]
    rows = [
        {**base, "symbol": f"SPY{index}", "open_interest": count, "open_interest_date": effective}
        for index, (count, effective) in enumerate(terms)
    ]
    first = {"option_contracts": rows[:3]}
    last = {"option_contracts": rows[3:]}
    report = open_interest.coverage([first, last], "SPY", expiry, prior, status="inactive")
    assert report["series"] == 6
    assert report["source_dates"] == {"2026-11-18": 1, "2026-11-19": 2, "2026-11-20": 1}
    assert report["open_interest_coverage"] == {
        "previous_session_value": 1,
        "dated_earlier_value": 1,
        "dated_later_value": 1,
        "value_without_date": 1,
        "date_without_value": 1,
        "no_value_or_date": 1,
    }
    with pytest.raises(ValueError, match="duplicate option catalog identity"):
        open_interest.coverage([first, first], "SPY", expiry, prior, status="inactive")


def test_active_catalog_waits_for_the_last_page_before_exposing_coverage(tmp_path, monkeypatch):
    day = date(2026, 12, 18)
    prior = date(2026, 12, 17)
    earliest, cutoff = option_series.study_bounds(day)
    saved = tmp_path / "SPY.json"
    saved.touch()
    latest = cutoff
    row = {
        "expiration_date": str(day),
        "underlying_symbol": "SPY",
        "root_symbol": "SPY",
        "symbol": "SPY261218C00650000",
        "type": "call",
        "status": "active",
        "open_interest": "10",
        "open_interest_date": "2026-12-16",
    }

    def read(path, kind, request, _, client):
        assert path == saved and kind == "option_contracts" and client is None
        assert request == open_interest.contract_request("SPY", day, "active")
        return [{"option_contracts": [row]}], {
            "page_receipts_utc": [earliest.isoformat(), latest.isoformat()]
        }

    monkeypatch.setattr(open_interest, "read_pages", read)
    result = open_interest.prospective_symbol(saved, "SPY", day, prior, earliest, cutoff, None)
    assert result == {"status": "unavailable_at_cutoff"}
    latest -= timedelta(microseconds=1)
    result = open_interest.prospective_symbol(saved, "SPY", day, prior, earliest, cutoff, None)
    assert result["available_at_utc"] == latest.isoformat()
    assert result["open_interest_coverage"] == {"dated_earlier_value": 1}


def test_closing_quote_comparison_keeps_feed_and_empty_minutes_separate(tmp_path, monkeypatch):
    day = date(2026, 11, 20)
    now = pd.Timestamp("2026-12-04T19:50:00Z")
    called = []

    def read(path, symbol, start, end, finished, _client, *, feed):
        assert feed == "sip" and finished == end
        assert path.parent.parent == tmp_path / expiration.ARCHIVE / feed / str(day)
        called.append(path)
        row = {"bp": 100, "ap": 101, "bs": 1, "as": 1, "bx": "P", "ax": "Q"}
        if path.parent.name == "preceding_reference" and symbol == "XLF":
            return [], {"request": {"feed": feed}}
        if path.parent.name == "final_regular_minute":
            row["ap"] = 102
        return [(start, row)], {"request": {"feed": feed}}

    monkeypatch.setattr(expiration, "history_rows", read)
    windows = expiration.read_day(tmp_path, day, object(), now, feed="sip")
    assert len(called) == 4
    assert windows["preceding_reference"]["symbols"]["XLF"]["status"] == "empty"
    spy_spreads = windows["final_regular_minute"]["symbols"]["SPY"]["spread_sampling"]
    assert spy_spreads["sampled_seconds"] == 1
    assert expiration.spread_changes(windows) == {"SPY": 98.517314}


def retain_close_stream(tmp_path, session, window, quote_rows):
    start, end = live.bounds(session, window)
    began = start - 2 * expiration.MINUTE
    tick = timedelta(microseconds=1)
    finished = end + live.stream.GRACE + tick
    attempt = tmp_path / live.ARCHIVE / str(session) / window
    attempt.mkdir(parents=True)
    rows = [
        (began, {"T": "success", "msg": "connected"}),
        (began + tick, {"T": "success", "msg": "authenticated"}),
        (start - expiration.MINUTE, {"T": "subscription", "quotes": list(live.SYMBOLS)}),
        *quote_rows,
    ]
    raw = "".join(
        json.dumps({"received_at": received.isoformat(), "raw": json.dumps([message])}) + "\n"
        for received, message in rows
    ).encode()
    (attempt / "frames.jsonl").write_bytes(raw)
    manifest = {
        "endpoint": live.stream.URL,
        "feed": "iex",
        "session_date_et": str(session),
        "requested_quotes": list(live.SYMBOLS),
        "mode": "capture",
        "started_at": began.isoformat(),
        "finished_at": finished.isoformat(),
        "window_start_at": (start - expiration.MINUTE).isoformat(),
        "window_end_at": end.isoformat(),
        "frames_sha256": sha256(raw).hexdigest(),
        "frame_count": len(rows),
        "interruption": None,
    }
    path = attempt / "manifest.json"
    path.write_text(json.dumps(manifest))
    return path, manifest, finished


@pytest.mark.parametrize(
    ("pair", "session"),
    [
        ("2026-12", date(2026, 12, 18)),
        ("2027-02", date(2027, 2, 19)),
    ],
)
def test_expiration_stream_exposes_only_the_scheduled_minute_after_the_archive_closes(
    tmp_path, pair, session
):
    window = "final_regular_minute"
    start, end = live.bounds(session, window)
    tick = timedelta(microseconds=1)
    quote = {"T": "q", "S": "SPY", "bp": 100, "ap": 101, "bs": 1, "as": 1, "bx": "V", "ax": "V"}
    path, manifest, finished = retain_close_stream(
        tmp_path,
        session,
        window,
        [
            (start - tick, {**quote, "ap": 120, "t": (start - tick).isoformat()}),
            (start + tick, {**quote, "t": start.isoformat()}),
            (end + tick, {**quote, "ap": 120, "t": end.isoformat()}),
        ],
    )

    assert live.read_window(tmp_path, session, window, end)["status"] == "pending"
    assert live.read_window(tmp_path, session, window, finished - tick)["status"] == (
        "no_completed_receipt"
    )
    report = live.read_window(tmp_path, session, window, finished)
    assert report["status"] == "verified"
    assert report["frames_sha256"] == manifest["frames_sha256"]
    sampling = report["symbols"]["SPY"]["spread_sampling"]
    assert sampling["sampled_seconds"] == 1
    assert sampling["median_by_second_bps"] == 99.502488
    assert report["symbols"]["XLF"]["spread_sampling"]["sampled_seconds"] == 0
    manifest["window_end_at"] = (end + tick).isoformat()
    path.write_text(json.dumps(manifest))
    audited = live.audit(tmp_path, finished, pair=pair)["sessions"][str(session)][window]
    assert audited["status"] == "unverifiable"


@pytest.mark.parametrize("window", list(shared.WINDOWS))
def test_shared_spy_close_replay_matches_exact_quote_at_the_receipt_boundaries(
    tmp_path, monkeypatch, window
):
    day = shared.SESSION
    checkpoint = shared.WINDOWS[window]
    timing = shared.russell.plan(day, checkpoint)
    started = shared.stamp(timing["request_not_before_utc"])
    response = started + timedelta(milliseconds=4)
    published = response + timedelta(milliseconds=1)
    event = started - timedelta(milliseconds=2)
    _, cutoff = live.bounds(day, window)
    quote = {
        "t": event.isoformat(),
        "bp": 100.1234,
        "ap": 100.125,
        "bs": 1,
        "as": 2,
        "bx": "V",
        "ax": "V",
        "c": ["R"],
        "z": "B",
    }
    payload = json.dumps({"quotes": {"SPY": quote}}).encode()
    packet = {
        "timing": timing,
        "started_at_utc": started.isoformat(),
        "source": {
            "url": shared.russell.QUOTE_URL,
            "requested_at_utc": started.isoformat(),
            "received_at_utc": response.isoformat(),
            "http_status": 200,
            "error": None,
            "body": b64encode(payload).decode(),
            "body_sha256": sha256(payload).hexdigest(),
        },
    }
    rest_path = shared.russell.path_for(tmp_path, day, checkpoint)
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    publication.publish_timed_report(rest_path, packet)
    first_exact = cutoff + timedelta(microseconds=window == "final_regular_minute")
    spy = {"T": "q", "S": "SPY", **quote}
    path, manifest, finished = retain_close_stream(
        tmp_path,
        day,
        window,
        [
            (started, {**spy, "bs": 3}),
            (response, {**spy, "t": (event + timedelta(milliseconds=1)).isoformat()}),
            (first_exact, spy),
        ],
    )

    not_visible = shared.audit(tmp_path, published - timedelta(microseconds=1))["windows"][window]
    assert not_visible["rest"]["status"] == "pending"
    assert shared.audit(tmp_path, cutoff)["windows"][window]["status"] == "pending"
    result = shared.audit(tmp_path, finished)["windows"][window]
    assert result["status"] == "compared"
    assert result["first_exact_stream_receipt_utc"] == first_exact.isoformat()
    assert result["exact_stream_record_visible_at_rest_receipt"] is False
    assert result["exact_stream_record_visible_at_cutoff"] is (window == "preceding_reference")
    assert result["distinct_other_stream_quotes_at_rest_event_time"] == 1
    assert result["newer_stream_event_times_visible_by_rest_response"] == 1
    assert result["stream"]["frames_sha256"] == manifest["frames_sha256"]
    assert result["rest"]["receipt_sha256"] == sha256(rest_path.read_bytes()).hexdigest()

    with path.with_name("frames.jsonl").open("ab") as out:
        out.write(b"\n")
    assert shared.audit(tmp_path, finished)["windows"][window]["status"] == "unverifiable"


def test_expiration_pair_produces_differences_only_with_four_eligible_minute_medians():
    def verified(spy, xlf):
        return {
            "status": "verified",
            "symbols": {
                symbol: {"spread_sampling": {"median_by_second_bps": median}}
                for symbol, median in {"SPY": spy, "XLF": xlf}.items()
            },
        }

    sessions = {
        "2026-12-11": {
            "preceding_reference": verified(1, 2),
            "final_regular_minute": verified(2, 3),
        },
        "2026-12-18": {
            "preceding_reference": verified(4, 5),
            "final_regular_minute": verified(6, None),
        },
    }
    paired = live.compare(sessions)
    assert paired["expiration_minus_comparison_spread_change_bps"] == {"SPY": 1}
    sessions["2026-12-18"]["final_regular_minute"] = {"status": "pending"}
    assert live.compare(sessions)["expiration_minus_comparison_spread_change_bps"] == {}

    sessions.update(
        {
            "2027-02-12": {
                "preceding_reference": verified(1, 2),
                "final_regular_minute": verified(3, 6),
            },
            "2027-02-19": {
                "preceding_reference": verified(3, 4),
                "final_regular_minute": verified(4, 6),
            },
        }
    )
    february = live.compare(sessions, "2027-02")
    assert list(february["final_minus_reference_spread_bps_by_session"]) == [
        "2027-02-12",
        "2027-02-19",
    ]
    assert february["expiration_minus_comparison_spread_change_bps"] == {"SPY": -1, "XLF": -2}
    assert live.compare(sessions)["expiration_minus_comparison_spread_change_bps"] == {}


def test_future_expiration_pair_keeps_its_calendar_and_report_separate(
    tmp_path, monkeypatch, capsys
):
    prior, expiry = date(2027, 2, 12), date(2027, 2, 19)
    assert open_interest.preceding_session(prior) == date(2027, 2, 11)
    assert open_interest.preceding_session(expiry) == date(2027, 2, 18)
    assert option_series.study_expiries(option_series.PREFLIGHT) == tuple(
        live.PAIRS[live.DEFAULT_PAIR]
    )
    assert option_series.study_expiries(prior) == (prior, expiry)
    assert option_series.study_expiries(expiry) == (expiry,)
    assert (
        live.plan(prior, "preceding_reference")["scheduled_launch_utc"]
        == "2027-02-12T20:47:00+00:00"
    )
    assert (
        live.plan(expiry, "final_regular_minute")["scheduled_launch_utc"]
        == "2027-02-19T20:57:00+00:00"
    )
    assert auctions.request_bounds(expiry)[0].isoformat() == "2027-02-19T21:00:00+00:00"

    now = pd.Timestamp("2026-12-05T15:00:00Z").to_pydatetime()
    monkeypatch.setattr(live, "now_utc", lambda: now)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "observe_expiration_close_quotes.py",
            "audit",
            "--root",
            str(tmp_path),
            "--pair",
            "2027-02",
            "--retain",
        ],
    )
    assert live.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert set(report["sessions"]) == {str(prior), str(expiry)}
    expected = tmp_path / live.ARCHIVE / "reports" / "2027-02" / "20261205T150000000000Z.json"
    assert json.loads(expected.read_bytes()) == report
    assert all(
        row["status"] == "pending"
        for windows in report["sessions"].values()
        for row in windows.values()
    )
    assert not (expected.parent.parent / expected.name).exists()
