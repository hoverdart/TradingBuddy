import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest

from tradingbuddy.data.alpaca import Page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_xlf_basket_quotes as quote_audit  # noqa: E402
import audit_xlf_basket_sources as audit  # noqa: E402
import audit_xlf_cutoff_inputs as cutoff_audit  # noqa: E402
import audit_xlf_equity_quote_timeline as quote_timeline  # noqa: E402
import audit_xlf_indicative_sources as indicative  # noqa: E402
import audit_xlf_money_market_nav as money_market  # noqa: E402
import audit_xlf_non_equity_units as non_equity  # noqa: E402
import observe_xlf_equity_quotes as equity_observer  # noqa: E402

SESSION = date(2026, 12, 4)
CUTOFF = datetime(2026, 12, 4, 15, tzinfo=UTC)
HEADER = [
    "Name",
    "Ticker",
    "Identifier",
    "SEDOL",
    "Weight",
    "Sector",
    "Shares Held",
    "Local Currency",
]


def workbook(rows, *, columns="ABCDEFGHIJ", part="xl/worksheets/sheet1.xml"):
    sheet_rows = []
    for index, row in enumerate(rows, 1):
        cells = []
        for column, value in zip(columns, row, strict=False):
            cells.append(
                f'<c r="{column}{index}" t="inlineStr"><is><t>{escape(value)}</t></is></c>'
            )
        sheet_rows.append(f'<row r="{index}">{"".join(cells)}</row>')
    namespace = audit.XML["s"]
    sheet = (
        f'<worksheet xmlns="{namespace}"><sheetData>{"".join(sheet_rows)}</sheetData></worksheet>'
    )
    body = BytesIO()
    with ZipFile(body, "w") as archive:
        archive.writestr(part, sheet)
    return body.getvalue()


def test_ice_directory_and_equity_quote_evidence_keep_xlf_and_iopv_separate(tmp_path):
    heading = [
        "Symbol",
        "Basket Name",
        "Basket Region (GIF)",
        "Currency",
        "GIF Interval",
        "NMS Interval (GIF)",
        "Basket Ticker (GIF)",
    ]
    target = ["XLF.IV", "Financial Select Sector SPDR ETF", "GIF", "USD", "15", "15", "XLF"]
    neighbor = [
        "XLFI.IV",
        "Financial Select Sector SPDR Premium Income ETF",
        "GIF",
        "USD",
        "15",
        "15",
        "XLFI",
    ]
    columns = ("A", "B", "C", "E", "V", "W", "AA")
    raw = workbook([heading, neighbor, target], columns=columns, part=indicative.DIRECTORY_PART)
    entry = indicative.directory_entry(raw)
    assert (entry["symbol"], entry["basket_ticker"], entry["gif_interval_seconds"]) == (
        "XLF.IV",
        "XLF",
        15,
    )
    target[-1] = "XLFI"
    wrong = workbook([heading, target], columns=columns, part=indicative.DIRECTORY_PART)
    with pytest.raises(ValueError, match="identity disagrees"):
        indicative.directory_entry(wrong)

    handoff = CUTOFF + timedelta(days=1)
    params = indicative.stock_quote_request("XLF.IV")
    path = tmp_path / "XLF.IV-stock-quotes.json"

    def retain(payload):
        body = json.dumps(payload).encode()
        path.write_text(
            json.dumps(
                {
                    "kind": "quotes",
                    "request": params,
                    "pages": [
                        {
                            "request": params,
                            "retrieved_at_utc": handoff.isoformat(),
                            "body": base64.b64encode(body).decode(),
                            "sha256": sha256(body).hexdigest(),
                        }
                    ],
                }
            )
        )

    retain({"quotes": {}, "next_page_token": None})
    assert indicative.quote_window(tmp_path, "XLF.IV", handoff)["stock_quote_count"] == 0
    with pytest.raises(ValueError, match="disagree with the evidence clock"):
        indicative.quote_window(tmp_path, "XLF.IV", handoff - timedelta(microseconds=1))
    retain({"quotes": {"XLF": [{"t": CUTOFF.isoformat()}]}, "next_page_token": None})
    with pytest.raises(ValueError, match="symbol"):
        indicative.quote_window(tmp_path, "XLF.IV", handoff)


def test_money_market_replay_requires_the_exact_class_and_timed_transaction_nav(tmp_path):
    def daily_nav(ticker):
        return workbook(
            [
                ["Ticker Symbol:", ticker],
                ["Cusip", money_market.CLASSES[ticker]],
                ["Fund Name:", money_market.FUND_NAME],
                ["BUSINESS_DATE", "", "", "", "", "", "", "", "MTM NAV", "Transaction NAV"],
                ["20261203", "", "", "", "", "", "", "", "1.0004", "1.00"],
            ]
        )

    def retain(ticker, body, received, status=200):
        (tmp_path / f"{ticker.lower()}.json").write_text(
            json.dumps(
                {
                    "url": money_market.source_url(ticker),
                    "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
                    "received_at_utc": received.isoformat(),
                    "http_status": status,
                    "error": None,
                    "headers": {"Content-Type": audit.WORKBOOK_TYPE},
                    "body_sha256": sha256(body).hexdigest(),
                    "body": base64.b64encode(body).decode("ascii"),
                }
            )
        )

    control = daily_nav("GVSXX")
    retain("GVSXX", control, CUTOFF)
    retain("SSOXX", b"Missing workbook", CUTOFF, status=404)
    checked_at = CUTOFF + timedelta(minutes=1)
    missing = money_market.audit(tmp_path, SESSION, checked_at)
    assert missing["required_nav_date_et"] == "2026-12-03"
    assert not missing["exact_class_transaction_nav_known_by_cutoff"]
    assert missing["sources"]["SSOXX"]["status"] == "workbook_unavailable"
    assert missing["sources"]["GVSXX"]["dated_nav"] == {
        "market_based_nav": "1.0004",
        "transaction_nav": "1.00",
    }

    retain("SSOXX", control, CUTOFF)
    with pytest.raises(ValueError, match="identity disagrees"):
        money_market.audit(tmp_path, SESSION, checked_at)

    relevant = daily_nav("SSOXX")
    retain("SSOXX", relevant, CUTOFF + timedelta(microseconds=1))
    late = money_market.audit(tmp_path, SESSION, checked_at)
    assert late["sources"]["SSOXX"]["status"] == "dated_nav_observed"
    assert not late["exact_class_transaction_nav_known_by_cutoff"]

    retain("SSOXX", relevant, CUTOFF)
    assert money_market.audit(tmp_path, SESSION, checked_at)[
        "exact_class_transaction_nav_known_by_cutoff"
    ]


def test_equity_quote_capture_binds_the_visible_issuer_cohort_and_complete_body(
    tmp_path, monkeypatch
):
    day = SESSION.isoformat()
    issuer_root = tmp_path / audit.ARCHIVE / day

    def write_issuer_receipt(folder, key, raw, received):
        (folder / f"{key}.json").write_text(
            json.dumps(
                {
                    "source_url": audit.BASE_URL + audit.SOURCES[key],
                    "symbol": "XLF",
                    "content_type": audit.WORKBOOK_TYPE,
                    "retrieved_at_utc": received.isoformat(),
                    "body": base64.b64encode(raw).decode("ascii"),
                    "sha256": sha256(raw).hexdigest(),
                }
            )
        )

    def issuer_snapshot(received, stock, effective="03-Dec-2026"):
        folder = issuer_root / f"{received:%Y%m%dT%H%M%S%fZ}"
        folder.mkdir(parents=True)
        raw = workbook(
            [
                ["Fund Name:", "Example XLF"],
                ["Ticker Symbol:", "XLF"],
                ["Holdings:", f"As of {effective}"],
                HEADER,
                ["Stock", stock, "ID1", "-", "100", "-", "50", "USD"],
            ]
        )
        write_issuer_receipt(folder, "holdings", raw, received)
        return folder

    issuer_snapshot(CUTOFF - timedelta(seconds=12), "E")
    chosen = issuer_snapshot(CUTOFF - timedelta(seconds=10), "A")
    issuer_snapshot(CUTOFF - timedelta(seconds=8), "C", "02-Dec-2026")
    issuer_snapshot(CUTOFF - timedelta(seconds=7), "D", "04-Dec-2026")
    later = issuer_snapshot(CUTOFF + timedelta(microseconds=1), "B")
    crossing_attempt = issuer_snapshot(CUTOFF - timedelta(seconds=3), "F")
    hidden_holdings = crossing_attempt / "holdings.json"
    hidden_holdings.write_text(
        json.dumps({"retrieved_at_utc": (CUTOFF + timedelta(seconds=1)).isoformat(), "body": "??"})
    )
    (later / "holdings.json").write_text("unreadable future receipt")
    (issuer_root / f"{CUTOFF:%Y%m%dT%H%M%S%fZ}").mkdir()  # A concurrent issuer retrieval.
    nav = workbook(
        [
            ["Fund Name:", "Example XLF"],
            ["Ticker Symbol:", "XLF"],
            ["Date", "NAV", "Shares Outstanding", "Total Net Assets"],
            ["03-Dec-2026", "10", "1000", "10000"],
        ]
    )
    write_issuer_receipt(later, "nav", nav, CUTOFF + timedelta(microseconds=1))
    at = CUTOFF - timedelta(seconds=1)
    row = {"t": (CUTOFF - timedelta(seconds=5)).isoformat(), "bp": 10, "ap": 11, "bs": 2, "as": 3}
    body = json.dumps({"quotes": {"A": row, "XLF": row}}).encode()

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return at

    class Response:
        status_code = 200
        content = body

    def request(endpoint, *, params, **_):
        nonlocal at
        assert endpoint == equity_observer.URL
        assert params == {"symbols": "A,XLF", "feed": "iex"}
        at = CUTOFF
        return Response()

    monkeypatch.setattr(equity_observer, "datetime", Clock)
    monkeypatch.setattr(
        equity_observer.Credentials,
        "from_environment",
        lambda: equity_observer.Credentials("fixture", "fixture"),
    )
    monkeypatch.setattr(equity_observer.requests, "get", request)
    path = tmp_path / equity_observer.ARCHIVE / day / "capture.json"
    equity_observer.capture(path, issuer_root, SESSION, CUTOFF)
    result = equity_observer.verify_capture(path, issuer_root, SESSION, CUTOFF)
    assert result["requested_symbols"] == 2
    assert result["all_equities_qualified_at_cutoff"] is True
    assert result["coverage"]["counts"] == {"two_sided": 2}

    class QuoteHistoryClient:
        def pages(self, kind, parameters):
            assert kind == "quotes" and parameters["feed"] in ("iex", "sip")
            iex = parameters["feed"] == "iex"
            quotes = {"A": [row], "XLF": [row]} if iex else {"XLF": [row]}
            payload = {"quotes": quotes, "next_page_token": None}
            yield Page(
                json.dumps(payload).encode(),
                payload,
                parameters,
                (CUTOFF + timedelta(days=1 if iex else 2)).isoformat(),
            )

    history = tmp_path / quote_audit.ARCHIVE / day / chosen.name / "minute-context" / "iex.json"
    quote_audit.quote_history(
        history, ("A", "XLF"), CUTOFF, "iex", QuoteHistoryClient(), lookback=quote_audit.MINUTE
    )
    compared, comparison_folder = quote_timeline.audit(tmp_path, SESSION)
    assert comparison_folder == history.parent
    assert compared["issuer_holdings_receipt_sha256"] == result["holdings_receipt_sha256"]
    assert compared["historical_receipt_sha256"] == sha256(history.read_bytes()).hexdigest()
    assert compared["equity_counts_by_comparison_status"] == {"book_match": 1}
    assert compared["published_equity_weight_points_by_snapshot_cutoff_status"] == {
        "two_sided": "100"
    }
    sip_history = history.with_name("sip.json")
    quote_audit.quote_history(
        sip_history, ("A", "XLF"), CUTOFF, "sip", QuoteHistoryClient(), lookback=quote_audit.MINUTE
    )
    terminal = CUTOFF + timedelta(days=2)
    with pytest.raises(ValueError, match="SIP quote archive not yet received"):
        quote_timeline.audit(
            tmp_path, SESSION, compare_feeds=True, as_of=terminal - timedelta(microseconds=1)
        )
    paired, _ = quote_timeline.audit(tmp_path, SESSION, compare_feeds=True, as_of=terminal)
    coverage = paired["feed_coverage"]
    assert coverage["available_at_utc"] == terminal.isoformat()
    assert coverage["historical_sip_receipt_sha256"] == sha256(sip_history.read_bytes()).hexdigest()
    assert coverage["views"]["historical_sip_by_cutoff"] == {
        "equity_status_counts": {"no_update": 1},
        "published_equity_weight_points_by_status": {"no_update": "100"},
        "xlf_quote_status": "two_sided",
    }
    assert coverage["qualification_patterns"] == [
        {
            "two_sided_views": [
                "live_iex_by_cutoff",
                "historical_iex_by_snapshot_receipt",
                "historical_iex_by_cutoff",
            ],
            "symbols": ["A"],
            "published_equity_weight_points": "100",
        }
    ]

    fx_root = tmp_path / cutoff_audit.fx.ARCHIVE / day
    fx_root.mkdir(parents=True)
    fx_body = json.dumps(
        [
            {
                "currency": "GBP/USD",
                "timestamp": str((CUTOFF - cutoff_audit.fx.EPOCH) // timedelta(milliseconds=1) - 1),
                "bid": "1.33",
                "ask": "1.34",
            }
        ]
    ).encode()
    fx_record = {
        "source_url": cutoff_audit.fx.URL,
        "requested_at_utc": (CUTOFF - timedelta(seconds=1)).isoformat(),
        "received_at_utc": CUTOFF.isoformat(),
        "body": base64.b64encode(fx_body).decode("ascii"),
        "sha256": sha256(fx_body).hexdigest(),
    }
    fx_path = fx_root / f"{CUTOFF:%Y%m%dT%H%M%S%fZ}.json"
    fx_path.write_text(json.dumps(fx_record))
    future_fx = CUTOFF + timedelta(seconds=30)
    (fx_root / f"{future_fx:%Y%m%dT%H%M%S%fZ}.json").write_text("unreadable future receipt")
    assessed_at = CUTOFF + timedelta(seconds=5)
    combined = cutoff_audit.audit(tmp_path, SESSION, assessed_at)
    assert combined["inputs"]["holdings"]["attempt"] == chosen.name
    assert combined["inputs"]["equity_quotes"]["status"] == "observed"
    assert combined["inputs"]["fx_quote"]["status"] == "observed"
    assert combined["blockers"]["shares_outstanding"] == "missing"
    assert combined["full_basket_ready"] is False

    write_issuer_receipt(chosen, "nav", nav, CUTOFF + timedelta(microseconds=1))
    fx_record["received_at_utc"] = (CUTOFF + timedelta(microseconds=1)).isoformat()
    fx_path.write_text(json.dumps(fx_record))
    after = cutoff_audit.audit(tmp_path, SESSION, assessed_at)
    assert after["blockers"]["shares_outstanding"] == "received_after_assessment"
    assert after["blockers"]["fx_quote"] == "received_after_cutoff"

    archive = json.loads(path.read_bytes())
    archive["received_at_utc"] = (CUTOFF + timedelta(microseconds=1)).isoformat()
    path.write_text(json.dumps(archive))
    late = equity_observer.verify_capture(path, issuer_root, SESSION, CUTOFF)
    assert late["all_equities_qualified_at_cutoff"] is False
    assert late["coverage"]["counts"] == {"response_after_cutoff": 2}
    with pytest.raises(ValueError, match="live basket response did not qualify"):
        quote_timeline.audit(tmp_path, SESSION)

    archive["issuer_receipt_sha256"] = "other"
    path.write_text(json.dumps(archive))
    with pytest.raises(ValueError, match="provenance disagrees"):
        equity_observer.verify_capture(path, issuer_root, SESSION, CUTOFF)
    corrupt = cutoff_audit.audit(tmp_path, SESSION, assessed_at)
    assert corrupt["blockers"]["equity_quotes"] == "unverifiable"
    assert corrupt["blockers"]["fx_quote"] == "received_after_cutoff"
    assert corrupt["inputs"]["holdings"]["attempt"] == chosen.name


def test_xlf_cutoff_audit_hides_future_bodies_and_validation_errors(tmp_path):
    day = SESSION.isoformat()
    prefix = audit.ARCHIVE / day / f"{CUTOFF - timedelta(seconds=2):%Y%m%dT%H%M%S%fZ}"
    issuer_folder = tmp_path / prefix
    issuer_folder.mkdir(parents=True)
    holdings = workbook(
        [
            ["Fund Name:", "Example XLF"],
            ["Ticker Symbol:", "XLF"],
            ["Holdings:", "As of 03-Dec-2026"],
            HEADER,
            ["Stock", "A", "ID1", "-", "100", "-", "50", "USD"],
        ]
    )
    (issuer_folder / "holdings.json").write_text(
        json.dumps(
            {
                "source_url": audit.BASE_URL + audit.SOURCES["holdings"],
                "symbol": "XLF",
                "content_type": audit.WORKBOOK_TYPE,
                "retrieved_at_utc": (CUTOFF - timedelta(seconds=1)).isoformat(),
                "body": base64.b64encode(holdings).decode("ascii"),
                "sha256": sha256(holdings).hexdigest(),
            }
        )
    )
    received = CUTOFF + timedelta(microseconds=1)
    equity_path = tmp_path / equity_observer.ARCHIVE / day / "capture.json"
    equity_path.parent.mkdir(parents=True)
    equity_path.write_text(json.dumps({"received_at_utc": received.isoformat(), "body": "??"}))
    (issuer_folder / "nav.json").write_text(
        json.dumps({"retrieved_at_utc": received.isoformat(), "body": "??"})
    )

    earlier = cutoff_audit.audit(tmp_path, SESSION, CUTOFF)
    assert earlier["inputs"]["holdings"]["status"] == "observed"
    assert earlier["blockers"]["shares_outstanding"] == "missing"
    assert earlier["blockers"]["equity_quotes"] == "missing"
    after = cutoff_audit.audit(tmp_path, SESSION, received)
    assert after["blockers"]["shares_outstanding"] == "unverifiable"
    assert after["blockers"]["equity_quotes"] == "unverifiable"


def test_cutoff_audit_distinguishes_pending_from_missing_observations(tmp_path):
    pending = cutoff_audit.audit(tmp_path, SESSION, CUTOFF - timedelta(microseconds=1))
    assert pending["status"] == "pending" and pending["inputs"] == {}
    absent = cutoff_audit.audit(tmp_path, SESSION, CUTOFF + timedelta(minutes=2))
    assert not absent["full_basket_ready"]
    assert absent["blockers"] == {
        "equity_quotes": "missing",
        "holdings": "missing",
        "shares_outstanding": "issuer_attempt_unavailable",
        "fx_quote": "missing",
        **dict.fromkeys(cutoff_audit.UNOBSERVED, "unobserved"),
    }


def test_latest_equity_coverage_keeps_missing_stale_and_invalid_rows_separate():
    newest = {"t": CUTOFF.isoformat(), "bp": 10, "ap": 11, "bs": 2, "as": 3}
    stale = {**newest, "t": (CUTOFF - timedelta(seconds=6)).isoformat()}
    future = {**newest, "t": (CUTOFF + timedelta(microseconds=1)).isoformat()}
    body = json.dumps(
        {"quotes": {"A": stale, "B": future, "C": {**newest, "bs": 0}, "XLF": newest}}
    )
    symbols = ("A", "B", "C", "D", "XLF")
    assert equity_observer.quote_coverage(body, symbols, CUTOFF, CUTOFF)["symbols"] == {
        "A": "stale",
        "B": "event_after_receipt",
        "C": "unusable",
        "D": "missing",
        "XLF": "two_sided",
    }
    with pytest.raises(ValueError, match="Duplicate key"):
        equity_observer.quote_coverage(b'{"quotes":{"A":{},"A":{}}}', symbols, CUTOFF, CUTOFF)


@pytest.mark.parametrize(
    ("holdings_day", "receipt_delay", "same_day_shares", "ready"),
    [
        ("03-Dec-2026", timedelta(0), "1000", True),
        ("02-Dec-2026", timedelta(0), "1000", False),
        ("03-Dec-2026", timedelta(microseconds=1), "1000", False),
        ("03-Dec-2026", timedelta(0), "-", False),
    ],
)
def test_audit_requires_matching_holdings_and_share_dates_and_both_timely_receipts(
    tmp_path, monkeypatch, holdings_day, receipt_delay, same_day_shares, ready
):
    common = [["Fund Name:", "Example XLF"], ["Ticker Symbol:", "XLF"]]
    holdings = workbook(
        [
            *common,
            ["Holdings:", f"As of {holdings_day}"],
            HEADER,
            ["Stock", "X", "ID1", "-", "99", "-", "50", "USD"],
            ["Dollar", "-", "ID2", "-", "1", "-", "10", "USD"],
            ["Future", "FAKE", "ID3", "-", "-0.001", "-", "1", "USD"],
        ]
    )
    nav = workbook(
        [
            *common,
            ["Date", "NAV", "Shares Outstanding", "Total Net Assets"],
            ["03-Dec-2026", "10", same_day_shares, "10000"],
            ["02-Dec-2026", "10", "900", "9000"],
        ]
    )
    times = iter([CUTOFF - timedelta(seconds=1), CUTOFF + receipt_delay])

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return next(times)

    class Response:
        status_code = 200
        headers = {"Content-Type": audit.WORKBOOK_TYPE}

        def __init__(self, source):
            self.content = source

        def raise_for_status(self):
            pass

    monkeypatch.setattr(audit, "datetime", Clock)
    monkeypatch.setattr(
        audit.requests,
        "get",
        lambda url, **_: Response(holdings if url.endswith(audit.SOURCES["holdings"]) else nav),
    )
    for name in audit.SOURCES:
        audit.archive_source(tmp_path / f"{name}.json", name)

    result = audit.run_audit(tmp_path, SESSION)
    assert result["issuer_inputs_ready"] is ready
    assert result["checks"]["both_receipts_by_cutoff"] is (not receipt_delay)
    assert result["checks"]["holdings_match_preceding_session"] is (holdings_day == "03-Dec-2026")
    expected = 900 if holdings_day == "02-Dec-2026" else (None if same_day_shares == "-" else 1000)
    assert result["shares_outstanding_on_holdings_date"] == expected
    assert result["holdings"]["untickered_lines"] == [{"name": "Dollar", "currency": "USD"}]
    assert result["holdings"]["negative_weight_lines"] == [{"name": "Future", "ticker": "FAKE"}]

    nav_path = tmp_path / "nav.json"
    receipt = nav_path.read_text().replace(audit.SOURCES["nav"], audit.SOURCES["holdings"])
    nav_path.write_text(receipt)
    with pytest.raises(ValueError, match="requested file and digest"):
        audit.run_audit(tmp_path, SESSION)


def test_basket_quote_coverage_verifies_both_pages_and_uses_the_latest_update(tmp_path):
    start = CUTOFF - quote_audit.LOOKBACK
    quote = {"t": start.isoformat(), "bp": 10, "ap": 11, "bs": 1, "as": 1}
    at_cutoff = {**quote, "t": CUTOFF.isoformat()}
    receipt = (CUTOFF + timedelta(days=1)).isoformat()
    calls = []

    class Client:
        def pages(self, kind, parameters):
            calls.append((kind, parameters))
            body = {"quotes": {"A": [quote], "B": [quote]}, "next_page_token": "second"}
            yield Page(json.dumps(body).encode(), body, parameters, receipt)
            body = {
                "quotes": {
                    "A": [{**at_cutoff, "bs": 0}],
                    "B": [at_cutoff, {**at_cutoff, "ap": 12}],
                    "XLF": [at_cutoff],
                },
                "next_page_token": None,
            }
            yield Page(
                json.dumps(body).encode(), body, {**parameters, "page_token": "second"}, receipt
            )

    path = tmp_path / "quotes.json"
    symbols = ("A", "B", "C", "XLF")
    result = quote_audit.quote_coverage(path, symbols, CUTOFF, "sip", Client())
    assert result["page_count"] == 2
    assert result["equity_status_counts"] == {"unusable": 1, "ambiguous": 1, "no_update": 1}
    assert result["statuses"]["XLF"]["status"] == "two_sided"
    assert calls[0][1]["asof"] == "-" and calls[0][1]["start"] == start.isoformat()
    assert quote_audit.quote_coverage(path, symbols, CUTOFF, "sip", None) == result
    with pytest.raises(ValueError, match="Wrong request"):
        quote_audit.quote_coverage(path, symbols, CUTOFF, "iex", None)
    context_path = tmp_path / "context.json"
    quote_audit.quote_coverage(
        context_path, symbols, CUTOFF, "sip", Client(), lookback=quote_audit.MINUTE
    )
    assert calls[1][1]["start"] == (CUTOFF - quote_audit.MINUTE).isoformat()
    assert quote_audit.quote_coverage(path, symbols, CUTOFF, "sip", None) == result


def test_basket_quote_coverage_rejects_bad_clock_or_unresolved_security():
    start = CUTOFF - quote_audit.LOOKBACK
    with pytest.raises(ValueError, match="window or order"):
        quote_audit.latest_status([(CUTOFF, {}), (start, {})], start, CUTOFF)
    with pytest.raises(ValueError, match="window or order"):
        quote_audit.latest_status([(CUTOFF + timedelta(microseconds=1), {})], start, CUTOFF)
    future, identifier, name = quote_audit.FUTURE
    records = [
        {"A": name, "B": future, "C": identifier, "E": "-1", "G": "1", "H": "USD"},
        {"A": "A stock", "B": "A", "C": "1", "E": "101", "G": "1", "H": "USD"},
    ]
    assert quote_audit.equity_tickers(records) == (
        ("A",),
        [{"name": name, "ticker": future, "currency": "USD"}],
    )
    records[0]["C"] = "different contract"
    with pytest.raises(ValueError, match="Unresolved equity identity"):
        quote_audit.equity_tickers(records)


def test_basket_freshness_uses_the_cutoff_floor_for_both_event_limits():
    start = CUTOFF - quote_audit.LOOKBACK
    received = CUTOFF - timedelta(seconds=2)
    valid = {"bp": 10, "ap": 11, "bs": 1, "as": 1}
    older = [(start - timedelta(microseconds=1), valid)]
    assert quote_timeline.event_coverage(older, received, CUTOFF) == {
        "by_snapshot_receipt": "no_update",
        "by_cutoff": "no_update",
    }
    assert quote_timeline.event_coverage([(start, valid)], received, CUTOFF) == {
        "by_snapshot_receipt": "two_sided",
        "by_cutoff": "two_sided",
    }
    tied = [(received, valid), (CUTOFF, valid), (CUTOFF, {**valid, "ap": 12})]
    assert quote_timeline.event_coverage(tied, received, CUTOFF) == {
        "by_snapshot_receipt": "two_sided",
        "by_cutoff": "ambiguous",
    }


def test_live_basket_book_matches_only_the_exact_historical_event():
    quote = {"t": "2026-12-04T14:59:57.123456789Z", "bp": 10, "ap": 11, "bs": 1, "as": 2}
    archive_only = [
        {**quote, "t": "2026-12-04T14:59:57.123456790Z"},
        {**quote, "t": "2026-12-04T14:59:58.200001Z"},
        {**quote, "t": "2026-12-04T14:59:58.700001Z"},
    ]
    timing = {
        "start": CUTOFF - quote_audit.MINUTE,
        "requested": CUTOFF - timedelta(seconds=1.8),
        "received": CUTOFF - timedelta(seconds=1.3),
    }
    later_events = [(quote_timeline.timestamp(row), row) for row in archive_only]
    no_exact = quote_timeline.compare_symbol(quote, "two_sided", later_events, **timing)
    assert no_exact["status"] == "snapshot_event_missing_from_history"
    assert no_exact["newer_history_events_by_request"] == 1
    assert no_exact["newer_history_events_after_request_by_response"] == 1
    assert no_exact["newer_history_events_after_response"] == 1

    event = quote_timeline.timestamp(quote)
    same = quote_timeline.compare_symbol(quote, "two_sided", [(event, quote)], **timing)
    assert same["status"] == "book_match"
    changed = {**quote, "as": 3}
    differs = quote_timeline.compare_symbol(quote, "two_sided", [(event, changed)], **timing)
    assert differs["status"] == "book_differs"
    ambiguous = quote_timeline.compare_symbol(
        quote, "two_sided", [(event, quote), (event, changed)], **timing
    )
    assert ambiguous["status"] == "ambiguous_historical_book_at_snapshot_event"

    older = {**quote, "t": "2026-12-04T14:58:59.999999999Z"}
    outside = quote_timeline.compare_symbol(older, "stale", later_events, **timing)
    assert outside["status"] == "snapshot_older_than_history_window"
    assert outside["snapshot_cutoff_status"] == "stale"


def test_published_weight_coverage_keeps_the_issuer_scale_and_stock_cohort():
    positions = [
        {"B": "A", "E": "0.000001"},
        {"B": "B", "E": "19.620033"},
        {"B": "C", "E": "80.004013"},
        {"B": "-", "E": "0.375953"},
    ]
    cutoff = {"A": "two_sided", "B": "stale", "C": "two_sided", "XLF": "two_sided"}
    assert quote_timeline.equity_weight_points(positions, cutoff) == {
        "two_sided": "80.004014",
        "stale": "19.620033",
    }


def test_official_money_market_ids_require_the_class_g_row_and_document_date():
    page = (
        "As of 30 November 2026\n"
        "State Street Institutional U.S. Government Money Market Fund - Premier Class "
        "2682 GVMXX 857492706\n"
        "State Street Institutional U.S. Government Money Market Fund - G Class "
        "5422 SSOXX 857492466\n"
    )
    assert non_equity.class_g_ids(page) == {
        "document_as_of": "30 November 2026",
        "ticker": "SSOXX",
        "cusip": "857492466",
    }
    with pytest.raises(ValueError, match="one dated government fund Class G row"):
        non_equity.class_g_ids(page.replace("- G Class", "- Select Class"))


def test_futures_scale_match_does_not_confirm_current_position_or_money_market_class():
    symbol, identifier, name = quote_audit.FUTURE
    later_date = date(2026, 12, 2)
    reporting = non_equity.compare_units(
        later_date,
        [
            {"A": name, "B": symbol, "C": identifier, "E": "-0.005", "G": "113750"},
            {"A": "Government money market", "B": "-", "C": non_equity.MONEY_MARKET_ID},
        ],
        {"ticker": "SSOXX", "cusip": "857492466"},
    )
    assert reporting["futures"]["issuer_weight_sign"] == -1
    assert reporting["futures"]["reference_side"] == "long"
    assert reporting["futures"]["quantity_matches_reference_contracts_times_multiplier"]
    assert not reporting["futures"]["reference_position_matches_holdings_date"]
    assert not reporting["money_market"]["public_identifier_matches_workbook"]
