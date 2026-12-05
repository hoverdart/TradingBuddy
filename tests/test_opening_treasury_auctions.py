import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_treasury_auctions as auctions  # noqa: E402


def test_treasury_auction_awards_bind_to_pdf_issue_and_competitive_total(monkeypatch):
    text = """
    December 09, 2025                         202-504-3550
    TREASURY AUCTION RESULTS
    Term and Type of Security                 9-Year 11-Month Note
    CUSIP Number                              91282CPJ4
    Issue Date                                December 15, 2025
    Competitive                               $100,000    $40,000
    Primary Dealer 6                          $50,000     $4,000
    Direct Bidder 6                           $15,000     $8,000
    Indirect Bidder 6                         $35,000     $28,000
    Total Competitive                         $100,000    $40,000
    """
    created = datetime.fromisoformat("2025-12-09T13:02:16-05:00")
    pdf = SimpleNamespace(
        metadata=SimpleNamespace(creation_date=created),
        pages=[SimpleNamespace(extract_text=lambda **_: text)],
    )
    monkeypatch.setattr(auctions, "PdfReader", lambda _: pdf)
    row = {
        "auction_date": "2025-12-09",
        "issue_date": "2025-12-15",
        "cusip": "91282CPJ4",
        "security_term": "9-Year 11-Month",
        "comp_accepted": "40000",
        "primary_dealer_accepted": "4000",
        "direct_bidder_accepted": "8000",
        "indirect_bidder_accepted": "28000",
    }
    awards, utc_clock = auctions.result_document(b"fixture", row)
    assert awards == {name: int(row[name]) for name in auctions.AWARDS}
    assert utc_clock.isoformat() == "2025-12-09T18:02:16+00:00"
    with pytest.raises(ValueError, match="disagree on Primary Dealer"):
        auctions.result_document(b"fixture", {**row, "primary_dealer_accepted": "3000"})
    with pytest.raises(ValueError, match="identifies a different auction"):
        auctions.result_document(b"fixture", {**row, "auction_date": "2025-12-10"})


def test_next_opening_excludes_auction_day_and_respects_the_exchange_calendar():
    auction = date(2025, 11, 28)
    days = schedule("2025-11-28", "2025-12-02")
    ready = datetime(2025, 11, 28, 18, 2, tzinfo=UTC)
    assert auctions.auction_opening(auction, days, ready) == (
        "2025-12-01",
        "2025-12-01T15:00:00+00:00",
    )
    late = datetime(2025, 12, 1, 15, tzinfo=UTC) + timedelta(microseconds=1)
    with pytest.raises(ValueError, match="created after the next opening cutoff"):
        auctions.auction_opening(auction, days, late)


def test_auction_list_rejects_incomplete_source_pages():
    receipt = {
        "data": [{"auction_date": "2025-12-09"}],
        "meta": {"total-count": 2, "total-pages": 2},
    }
    with pytest.raises(ValueError, match="complete Treasury auction response"):
        auctions.data_rows(json.dumps(receipt).encode())
