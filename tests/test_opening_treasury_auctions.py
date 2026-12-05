import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_treasury_auctions as auctions  # noqa: E402
import observe_opening_treasury_auction as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402
import treasury_auction_source as treasury  # noqa: E402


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
    monkeypatch.setattr(treasury, "PdfReader", lambda _: pdf)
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
    assert awards == {name: int(row[name]) for name in treasury.AWARDS}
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


def test_current_pdf_uses_the_competitive_award_columns():
    text = """
    Treasury Auction Results
    For Immediate Release: 11/10/2026
    ...Security Description10-Year Note...Dated Date11/15/2026
    ...Security Term10-Year...Issue Date11/16/2026
    ...CUSIP91282CRX1...Maturity Date11/15/2036
    RESULTS BREAKDOWN
    Primary Dealers4                  5       50,000       5       4,000
    Direct Bidders4                   6       15,000       6       8,000
    Indirect Bidders4                 7       35,000       7      28,000
    Subtotal                        100      100,000     100      40,000
    Subtotal                         90            0      90           0
    """
    auction, issue, cusip, term, awards = treasury.current_pdf(text)
    assert (auction, issue, cusip, term) == (
        observer.PRIOR_AUCTION,
        date(2026, 11, 16),
        observer.CUSIP,
        "10-Year Note",
    )
    assert awards == {
        "comp_accepted": 40000,
        "primary_dealer_accepted": 4000,
        "direct_bidder_accepted": 8000,
        "indirect_bidder_accepted": 28000,
    }


@pytest.mark.parametrize("delay_us", [0, 1])
def test_reopening_requires_its_own_pdf_and_publication_clock(tmp_path, monkeypatch, delay_us):
    def row(role):
        day, issue, term, reopening = observer.TERMS[role]
        return {
            "cusip": observer.CUSIP,
            "competitiveAuctionCloseDate": f"{day}T00:00:00",
            "issueDate": f"{issue}T00:00:00",
            "securityType": "Note",
            "originalSecurityTerm": "10-Year",
            "securityTerm": term,
            "reopening": reopening,
            "inflationProtected": "No",
            "competitiveAuctionCloseTime": "01:00 PM",
            "treasuryAuctionResultsPressReleaseFileName": f"R_{day:%Y%m%d}_1.pdf",
            "subtotalCompetitiveParAwardedInsideOfOfferingAmount": 40000,
            "subtotalCompetitiveParAwardedOutsideOfOfferingAmount": 0,
            "primaryDealersCompetitiveParAwarded": 4000,
            "directBiddersCompetitiveParAwarded": 8000,
            "indirectBiddersCompetitiveParAwarded": 28000,
        }

    def captured(url, body, requested):
        return {
            "url": url,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": (requested + timedelta(seconds=1)).isoformat(),
            "http_status": 200,
            "error": None,
            "body": base64.b64encode(body).decode(),
            "body_sha256": sha256(body).hexdigest(),
        }

    def result(body, expected):
        assert body.decode() == expected["auction_date"]
        made = observer.auction_close(date.fromisoformat(expected["auction_date"]))
        return {name: expected[name] for name in treasury.AWARDS}, made + timedelta(minutes=2)

    def retain(slot, requested, available, roles):
        docs = {}
        rows = [row(role) for role in observer.TERMS]
        for role in roles:
            url, expected = observer.result_spec(rows, role)
            docs[role] = captured(
                url, expected["auction_date"].encode(), requested + timedelta(seconds=2)
            )
        search = captured(observer.SEARCH, json.dumps(rows).encode(), requested)
        monkeypatch.setattr(publication, "now_utc", lambda: available)
        publication.publish_timed_report(
            tmp_path / f"{slot}.json", {"search": search, "results": docs}
        )

    monkeypatch.setattr(observer, "result_document", result)
    baseline = datetime(2026, 12, 5, 13, tzinfo=UTC)
    retain("preflight", baseline, baseline + timedelta(seconds=4), ("previous",))
    requested = observer.CUTOFF - timedelta(minutes=5)
    available = observer.CUTOFF + timedelta(microseconds=delay_us)
    retain("morning_retry", requested, available, observer.TERMS)
    before = observer.audit(tmp_path, available - timedelta(microseconds=1))
    assert set(before["first_verified_results"]) == {"previous"}
    assert before["first_verified_pair_at_utc"] is None
    after = observer.audit(tmp_path, available)
    assert after["first_verified_pair_at_utc"] == available.isoformat()
    assert after["pair_available_by_cutoff"] == (delay_us == 0)
    assert after["first_verified_results"]["latest"]["auction_date_et"] == "2026-12-08"

    with pytest.raises(ValueError):
        observer.result_spec([row("previous")], "latest")
