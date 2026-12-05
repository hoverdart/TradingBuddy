import base64
import gzip
import hashlib
import json
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import pytest
import requests

from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.snapshots import write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_spy_arca_close as arca  # noqa: E402
import audit_spy_close_publication as publication  # noqa: E402
import observe_sector_closes as closing  # noqa: E402


def page(symbol="XLC", day="Dec 03 2026", price="110.57"):
    return f"""
    <meta property="og:title" content="{symbol}: Select Sector fund">
    <section><h2>Fund Net Asset Value <span class="date">as of Dec 04 2026</span></h2></section>
    <section>
      <h2>Fund Market Price <span class="date">as of {day}</span></h2>
      <table>
        <tr><th>Bid/Ask Midpoint</th><td>$110.54</td></tr>
        <tr><th>Closing Price <span>Official closing price as reported by the Primary Listing
        Exchange.</span></th><td>${price}</td></tr>
      </table>
    </section>
    """.encode()


def record(body, time="2026-12-04T13:00:00Z", *, symbol="XLC"):
    return {
        "url": closing.fund_url(symbol),
        "requested_at_utc": "2026-12-04T12:59:59Z",
        "observed_at_utc": time,
        "status_code": 200,
        "transport_error": None,
        "sha256": hashlib.sha256(body).hexdigest(),
        "body_gzip": base64.b64encode(gzip.compress(body, mtime=0)).decode(),
    }


def test_issuer_close_uses_the_fund_market_date_and_explicit_price_definition():
    assert closing.official_close(page(price="1,100.57"), "XLC") == ("2026-12-03", "1100.57")
    with pytest.raises(ValueError, match="Wrong issuer fund identity"):
        closing.official_close(page(symbol="XLP"), "XLC")
    with pytest.raises(ValueError, match="Unverified meaning"):
        closing.official_close(page().replace(b"Official closing price", b"Last sale"), "XLC")
    with pytest.raises(ValueError, match="Unusable"):
        closing.official_close(page(price="0.00"), "XLC")


def test_close_requires_intact_response_and_a_completed_session():
    original = record(page())
    assert closing.observed_close(original, "XLC") == ("2026-12-03", "110.57")
    for day in ("Dec 04 2026", "Dec 05 2026"):
        with pytest.raises(ValueError, match="completed session"):
            closing.observed_close(record(page(day=day)), "XLC")
    with pytest.raises(ValueError, match="Changed issuer response"):
        closing.observed_close({**original, "sha256": "changed"}, "XLC")
    with pytest.raises(ValueError, match="Backward clock"):
        closing.observed_close({**original, "requested_at_utc": "2026-12-04T13:00:01Z"}, "XLC")


def test_spy_cache_headers_provide_context_without_backdating_the_close(tmp_path, monkeypatch):
    now = closing.parse_time("2026-12-04T21:00:05Z")

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now.astimezone(tz)

    class Client:
        def get(self, *_args, **_kwargs):
            response = requests.Response()
            response.status_code = 200
            response._content = page(symbol="SPY", day="Dec 04 2026")
            response.headers.update(
                {"Age": "3", "Date": "Fri, 04 Dec 2026 21:00:02 GMT", "Set-Cookie": "discard"}
            )
            return response

    monkeypatch.setattr(closing, "datetime", Clock)
    observed = closing.fetch_page(Client(), "SPY")
    session = date(2026, 12, 4)
    path = tmp_path / closing.SPY_ARCHIVE / str(session) / "run" / "SPY.json"
    path.parent.mkdir(parents=True)
    write_json(path, observed)

    before = publication.audit(tmp_path, session, now - timedelta(seconds=1), include_versions=True)
    assert before["first_target_receipt"] is None
    latest = publication.audit(tmp_path, session, now, include_versions=True)[
        "first_target_receipt"
    ]
    assert latest["received_at_utc"] == now.isoformat()
    assert latest["response_headers"] == {"age": "3", "date": "Fri, 04 Dec 2026 21:00:02 GMT"}
    basic = publication.audit(tmp_path, session, now)["first_target_receipt"]
    assert "response_headers" not in basic


def test_audit_keeps_the_first_receipt_and_preserves_a_later_correction(tmp_path):
    archive = tmp_path / "quarantine" / "issuer"
    for index, (price, hour) in enumerate((("110.57", 13), ("110.57", 14), ("110.58", 15))):
        path = archive / "2026-12-04" / str(index) / "XLC.json"
        path.parent.mkdir(parents=True)
        write_json(path, record(page(price=price), f"2026-12-04T{hour}:00:00Z"))

    before = closing.audit(archive, closing.parse_time("2026-12-04T12:59:59Z"))
    assert before["funds_seen_by_session_et"] == {}
    at_cutoff = closing.audit(archive, closing.parse_time("2026-12-04T13:00:00Z"))
    assert at_cutoff["funds_seen_by_session_et"] == {"2026-12-03": 1}
    assert at_cutoff["versions"]["2026-12-03"]["XLC"][0]["available_at_utc"] == (
        "2026-12-04T13:00:00+00:00"
    )
    result = closing.audit(archive, closing.parse_time("2026-12-04T15:00:00Z"))
    assert result["successful_observations"] == 3
    assert [item["price"] for item in result["versions"]["2026-12-03"]["XLC"]] == [
        "110.57",
        "110.58",
    ]
    assert "source_receipt_sha256" not in result["versions"]["2026-12-03"]["XLC"][0]
    bound = closing.audit(
        archive, closing.parse_time("2026-12-04T15:00:00Z"), include_receipt_hashes=True
    )
    assert [item["source_receipt_sha256"] for item in bound["versions"]["2026-12-03"]["XLC"]] == [
        hashlib.sha256((archive / "2026-12-04" / str(index) / "XLC.json").read_bytes()).hexdigest()
        for index in (0, 2)
    ]
    assert bound["successful_receipts"]["XLC"]["2026-12-04T14:00:00+00:00"] == {
        **bound["versions"]["2026-12-03"]["XLC"][0],
        "available_at_utc": "2026-12-04T14:00:00+00:00",
        "session_date_et": "2026-12-03",
        "source_receipt_sha256": hashlib.sha256(
            (archive / "2026-12-04" / "1" / "XLC.json").read_bytes()
        ).hexdigest(),
    }


def test_scheduled_windows_respect_early_closes_holidays_and_late_starts():
    parse = closing.parse_time
    assert closing.in_window(parse("2026-12-24T13:45:00Z"), "before-open")
    assert not closing.in_window(parse("2026-12-24T15:00:00Z"), "before-open")
    assert not closing.in_window(parse("2026-12-24T17:59:59Z"), "after-close")
    assert closing.in_window(parse("2026-12-24T18:00:00Z"), "after-close")
    assert not closing.in_window(parse("2026-12-25T23:15:00Z"), "after-close")
    assert not closing.in_window(parse("2027-01-07T23:15:00Z"), "after-close")
    assert closing.in_window(parse("2027-02-01T14:28:00Z"), "before-open", end=closing.SPY_END)
    assert not closing.in_window(parse("2027-02-02T14:28:00Z"), "before-open", end=closing.SPY_END)


def test_capture_retries_only_transient_failures_and_keeps_each_receipt(tmp_path, monkeypatch):
    now = closing.parse_time("2026-12-04T23:16:00Z")

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now.astimezone(tz)

    def wait(seconds):
        nonlocal now
        now += timedelta(seconds=seconds)

    calls = []

    def fetch(client, symbol):
        retry = any(previous == symbol for _, previous in calls)
        calls.append((client, symbol))
        day = "Dec 04 2026" if retry else "Dec 03 2026"
        body = b"invalid document" if symbol == "XLV" else page(symbol=symbol, day=day)
        response = record(body, (now + timedelta(seconds=1)).isoformat(), symbol=symbol)
        response["requested_at_utc"] = now.isoformat()
        if symbol == "XLC" and not retry:
            return {**response, "status_code": 503}
        if symbol == "XLY":
            return {**response, "status_code": None, "transport_error": "ConnectionError"}
        if symbol == "XLF":
            return {**response, "status_code": 403}
        return response

    monkeypatch.setattr(closing, "datetime", Clock)
    monkeypatch.setattr(closing, "sleep", wait)
    monkeypatch.setattr(closing, "fetch_page", fetch)
    symbols = ("XLC", "XLF", "XLY", "XLK", "XLV")
    result = closing.capture(tmp_path, "after-close", symbols=symbols)

    assert [symbol for _, symbol in calls] == [*symbols, "XLC", "XLY"]
    assert calls[0][0] is not calls[-1][0]
    assert result["status"] == "incomplete"
    assert result["target_prices_seen"] == 1
    assert result["retried_symbols"] == ["XLC", "XLY"]
    assert result["recovered_symbols"] == ["XLC"]
    assert result["symbols"]["XLK"]["target_seen"] is False

    before = closing.audit(tmp_path, now, symbols=symbols)
    assert before["failed_observations"] == {"XLC": 1, "XLF": 1, "XLV": 1, "XLY": 1}
    assert before["funds_seen_by_session_et"] == {"2026-12-03": 1}
    after = closing.audit(tmp_path, now + timedelta(seconds=1), symbols=symbols)
    assert after["failed_observations"]["XLY"] == 2
    assert after["versions"]["2026-12-04"]["XLC"][0]["available_at_utc"] == (
        "2026-12-04T23:16:06+00:00"
    )


def test_capture_does_not_retry_after_the_open(tmp_path, monkeypatch):
    clocks = iter(
        closing.parse_time(stamp) for stamp in ("2026-12-04T14:29:58Z", "2026-12-04T14:30:03Z")
    )

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return next(clocks).astimezone(tz)

    response = record(page(), "2026-12-04T14:29:59Z")
    monkeypatch.setattr(closing, "datetime", Clock)
    monkeypatch.setattr(closing, "sleep", lambda _: None)
    monkeypatch.setattr(
        closing, "fetch_page", lambda client, symbol: {**response, "status_code": 503}
    )
    result = closing.capture(tmp_path, "before-open", symbols=("XLC",))
    assert result["status"] == "incomplete"
    assert result["retried_symbols"] == []
    assert len(list(closing.capture_paths(tmp_path))) == 1


def test_spy_official_close_uses_an_isolated_cohort(tmp_path):
    run = tmp_path / "2026-12-04" / "run"
    run.mkdir(parents=True)
    write_json(run / "SPY.json", record(page(symbol="SPY"), symbol="SPY"))
    cutoff = closing.parse_time("2026-12-04T14:32:00Z")
    result = closing.audit(tmp_path, cutoff, symbols=("SPY",))
    assert set(result["versions"]["2026-12-03"]) == {"SPY"}
    with pytest.raises(ValueError, match="Unexpected issuer observation partition"):
        closing.audit(tmp_path, cutoff)


def test_spy_publication_brackets_the_first_target_with_verified_receipts(tmp_path):
    parse = closing.parse_time
    session = date(2026, 12, 4)
    for second, label, status in (
        (1, "Dec 03 2026", 200),
        (2, "Dec 04 2026", 503),
        (3, "Dec 04 2026", 200),
        (4, "Dec 03 2026", 200),
    ):
        received = f"2026-12-04T21:00:0{second}Z"
        path = tmp_path / closing.SPY_ARCHIVE / str(session) / str(second) / "SPY.json"
        path.parent.mkdir(parents=True)
        receipt = record(page(symbol="SPY", day=label), received, symbol="SPY")
        write_json(path, {**receipt, "status_code": status})

    preclose = publication.audit(tmp_path, session, parse("2026-12-04T20:59:59Z"))
    assert preclose["status"] == "pending"
    assert preclose["observations"] == []
    before = publication.audit(tmp_path, session, parse("2026-12-04T21:00:02Z"))
    assert before["status"] == "not_observed"
    assert before["first_target_receipt"] is None
    assert [row["status"] for row in before["observations"]] == [
        "earlier_close_label",
        "unverifiable_response",
    ]
    at_first_receipt = publication.audit(tmp_path, session, parse("2026-12-04T21:00:03Z"))
    assert at_first_receipt["status"] == "observed"
    assert len(at_first_receipt["observations"]) == 3
    later = publication.audit(tmp_path, session, parse("2026-12-04T21:00:04Z"))
    assert later["last_earlier_label_before_first_target"] == later["observations"][0]
    assert later["first_target_receipt"] == later["observations"][2]
    assert later["receipt_bracket_seconds"] == 2.0


def test_spy_publication_preserves_price_versions_and_orders_page_regressions(tmp_path):
    parse = closing.parse_time
    session = date(2026, 12, 4)
    archive = tmp_path / closing.SPY_ARCHIVE / str(session)

    def capture(name, second, *, day="Dec 04 2026", price="110.57", status=200):
        destination = archive / name / "SPY.json"
        destination.parent.mkdir(parents=True)
        received = f"2026-12-04T21:00:0{second}Z"
        receipt = record(page(symbol="SPY", day=day, price=price), received, symbol="SPY")
        write_json(destination, {**receipt, "status_code": status})

    capture("first", 1)
    capture("stale-again", 2, day="Dec 03 2026")
    capture("same-price", 3)
    capture("revised-price", 4, price="110.58")
    capture("http-error", 5, status=503)

    stale = publication.audit(
        tmp_path, session, parse("2026-12-04T21:00:02Z"), include_versions=True
    )
    assert stale["first_target_receipt"]["observed_close_price"] == "110.57"
    assert stale["latest_verified_page"]["status"] == "earlier_close_label"
    assert stale["verified_earlier_labels_after_first_target"] == 1
    assert len(stale["target_close_versions"]) == 1

    revised = publication.audit(
        tmp_path, session, parse("2026-12-04T21:00:05Z"), include_versions=True
    )
    assert [row["observed_close_price"] for row in revised["target_close_versions"]] == [
        "110.57",
        "110.58",
    ]
    assert revised["latest_verified_page"] == revised["target_close_versions"][-1]
    assert revised["observations"][-1]["status"] == "unverifiable_response"

    capture("stale-with-revision", 4, day="Dec 03 2026")
    ambiguous = publication.audit(
        tmp_path, session, parse("2026-12-04T21:00:04Z"), include_versions=True
    )
    assert ambiguous["latest_verified_page"]["status"] == "conflicting_verified_pages"

    capture("conflicting-price", 4, price="110.59")
    with pytest.raises(ValueError, match="Conflicting target close prices"):
        publication.audit(tmp_path, session, parse("2026-12-04T21:00:04Z"), include_versions=True)


def test_spy_arca_official_close_waits_for_all_pages_and_the_issuer(tmp_path, monkeypatch):
    parse = closing.parse_time
    session = date(2026, 12, 3)
    close = "2026-12-03T21:00:00+00:00"
    print_row = {"x": "P", "c": "6", "t": "2026-12-03T21:00:00.000000042Z", "p": 110.57}

    class Source:
        def pages(self, kind, request):
            assert kind == "auctions" and request["symbols"] == "SPY" and request["start"] == close
            rows = [
                {**print_row, "s": 1_000},
                {**print_row, "c": "M", "s": 0},
                {**print_row, "c": "9", "p": 110.56},
                {**print_row, "x": "Q", "c": "M", "p": 99.99},
            ]
            batches = ({}, {"SPY": [{"d": str(session), "c": rows}]})
            for index, batch in enumerate(batches, 1):
                token = "last" if index == 1 else None
                payload = {kind: batch, "next_page_token": token}
                received = f"2026-12-03T21:20:0{index}Z"
                yield Page(json.dumps(payload).encode(), payload, request, received)
                request = {**request, "page_token": token}

    path = tmp_path / closing.SPY_ARCHIVE / "2026-12-04" / "receipt" / "SPY.json"
    path.parent.mkdir(parents=True)
    write_json(path, record(page(symbol="SPY"), symbol="SPY"))
    arca.audit(tmp_path, session, parse("2026-12-03T21:20:00Z"), Source())
    partial = arca.audit(tmp_path, session, parse("2026-12-03T21:20:01Z"))
    assert partial["status"] == "pending"
    assert "arca" not in partial
    before_issuer = arca.audit(tmp_path, session, parse("2026-12-03T21:20:02Z"))
    assert before_issuer["official_close_matches_closing_trade"] is True
    assert "official_close_matches_issuer" not in before_issuer
    assert [len(records) for records in before_issuer["arca"].values()] == [1, 1, 1]
    assert before_issuer["auction_evidence_available_at_utc"] == "2026-12-03T21:20:02+00:00"
    after_issuer = arca.audit(tmp_path, session, parse("2026-12-04T13:00:00Z"))
    assert after_issuer["official_close_matches_issuer"] is True

    cta_receipt = parse("2026-12-03T23:00:00Z")

    def cta_reference(root, file_date, cutoff, *, include_close):
        assert (root, file_date, include_close) == (tmp_path, session, True)
        if cutoff < cta_receipt:
            return {"status": "latest_file_unobserved"}
        return {
            "status": "verified",
            "available_at_utc": cta_receipt.isoformat(),
            "intended_next_session_date_et": "2026-12-04",
            "selected_filename": "test-cta.csv",
            "file_body_sha256": "fixture-body",
            "file_receipt_sha256": "fixture-receipt",
            "symbols": {"SPY": {"primary_previous_close": "110.57", "consolidated_close": None}},
        }

    monkeypatch.setattr(arca, "audit_cta", cta_reference)
    before_cta = arca.audit(tmp_path, session, parse("2026-12-03T22:59:59Z"), compare_cta=True)
    assert before_cta["cta_symbol_reference"] == {"status": "latest_file_unobserved"}
    with_cta = arca.audit(tmp_path, session, cta_receipt, compare_cta=True)
    early_cta = with_cta["cta_symbol_reference"]
    assert early_cta["primary_previous_close_matches_arca_official_close"] is True
    assert "consolidated_close_matches_arca_official_close" not in early_cta
    assert "official_close_matches_issuer" not in with_cta
