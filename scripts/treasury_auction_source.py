"""Validate the original Treasury results PDF against its auction record."""

import re
from datetime import UTC, date, datetime
from io import BytesIO
from pathlib import Path
from zoneinfo import ZoneInfo

from pypdf import PdfReader

FISCAL_DATA = "https://api.fiscaldata.treasury.gov/services/api/fiscal_service/v1/accounting/od"
TREASURY_DIRECT = "https://www.treasurydirect.gov/instit/annceresult/press/preanre"
ARCHIVE = Path("data/quarantine/opening-treasury-auctions-v1")
EASTERN = ZoneInfo("America/New_York")
AWARDS = {
    "comp_accepted": "Competitive",
    "primary_dealer_accepted": "Primary Dealer",
    "direct_bidder_accepted": "Direct Bidder",
    "indirect_bidder_accepted": "Indirect Bidder",
}


def legacy_pdf(text):
    (printed,) = re.findall(r"^\s*([A-Z][a-z]+ \d{1,2}, \d{4})\s+\d{3}-\d{3}-\d{4}\s*$", text, re.M)
    (cusip,) = re.findall(r"^\s*CUSIP Number\s+([A-Z0-9]{9})\s*$", text, re.M)
    (term,) = re.findall(r"^\s*Term and Type of Security\s+(.+?)\s*$", text, re.M)
    (issue,) = re.findall(r"^\s*Issue Date\s+([A-Z][a-z]+ \d{1,2}, \d{4})\s*$", text, re.M)
    awards = {}
    for key, label in AWARDS.items():
        (amount,) = re.findall(rf"^\s*{label}(?:\s+\d+)?\s+\$[\d,]+\s+\$([\d,]+)\s*$", text, re.M)
        awards[key] = int(amount.replace(",", ""))
    return (
        datetime.strptime(printed, "%B %d, %Y").date(),
        datetime.strptime(issue, "%B %d, %Y").date(),
        cusip,
        term,
        awards,
    )


def current_pdf(text):
    day_pattern = r"(\d{2}/\d{2}/\d{4})"
    (printed,) = re.findall(r"For Immediate Release:\s*" + day_pattern, text)
    (issue,) = re.findall(r"\.{2,}\s*Issue Date\s*" + day_pattern, text)
    (cusip,) = re.findall(r"^\s*\.{2,}\s*CUSIP\s*([A-Z0-9]{9})", text, re.M)
    (term,) = re.findall(r"\.{2,}\s*Security Description\s*([^\.\n]+)", text)

    def competitive_amounts(label):
        return [
            int(amount.replace(",", ""))
            for amount in re.findall(
                rf"^\s*{label}(?:\s*\d+)?\s+(?:[\d,]+\s+){{3}}([\d,]+)[ \t]*$",
                text,
                re.M,
            )
        ]

    inside, outside = competitive_amounts("Subtotal")
    (dealers,) = competitive_amounts("Primary Dealers")
    (direct,) = competitive_amounts("Direct Bidders")
    (indirect,) = competitive_amounts("Indirect Bidders")
    return (
        datetime.strptime(printed, "%m/%d/%Y").date(),
        datetime.strptime(issue, "%m/%d/%Y").date(),
        cusip,
        term.strip(),
        {
            "comp_accepted": inside + outside,
            "primary_dealer_accepted": dealers,
            "direct_bidder_accepted": direct,
            "indirect_bidder_accepted": indirect,
        },
    )


def result_document(body, row):
    pdf = PdfReader(BytesIO(body))
    (page,) = pdf.pages
    text = page.extract_text(extraction_mode="layout")
    if "TREASURY AUCTION RESULTS" in text:
        printed, issue, cusip, term, awards = legacy_pdf(text)
    elif "Treasury Auction Results" in text and "RESULTS BREAKDOWN" in text:
        printed, issue, cusip, term, awards = current_pdf(text)
    else:
        raise ValueError("Unknown Treasury auction result PDF layout")
    auction_day = date.fromisoformat(row["auction_date"])
    if (
        printed != auction_day
        or issue != date.fromisoformat(row["issue_date"])
        or cusip != row["cusip"]
        or term != f"{row['security_term']} Note"
    ):
        raise ValueError(
            f"Treasury auction document identifies a different auction on {auction_day}"
        )
    for key, accepted in awards.items():
        if accepted != int(row[key]) or accepted < 0:
            raise ValueError(
                f"Published auction and API disagree on {AWARDS[key]} on {auction_day}"
            )
    competitive = awards["comp_accepted"]
    if (
        competitive <= 0
        or sum(awards[leg] for leg in AWARDS if leg != "comp_accepted") != competitive
    ):
        raise ValueError(f"Competitive awards disagree with the bidder breakdown on {auction_day}")
    created = pdf.metadata.creation_date if pdf.metadata is not None else None
    if created is None or created.utcoffset() is None:
        raise ValueError(f"No timezone-aware Treasury PDF creation clock on {auction_day}")
    return awards, created.astimezone(UTC)
