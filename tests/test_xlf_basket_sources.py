import json
import sys
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest

from tradingbuddy.data.alpaca import Page

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_xlf_basket_quotes as quote_audit  # noqa: E402
import audit_xlf_basket_sources as audit  # noqa: E402
import audit_xlf_non_equity_units as non_equity  # noqa: E402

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


def workbook(rows):
    sheet_rows = []
    for index, row in enumerate(rows, 1):
        cells = []
        for column, value in zip("ABCDEFGH", row, strict=False):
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
        archive.writestr("xl/worksheets/sheet1.xml", sheet)
    return body.getvalue()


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
