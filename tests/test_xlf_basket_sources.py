import sys
from datetime import UTC, date, datetime, timedelta
from io import BytesIO
from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZipFile

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_xlf_basket_sources as audit  # noqa: E402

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
