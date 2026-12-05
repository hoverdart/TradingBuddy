"""Identify the New York Fed nominal Treasury settlement-fails series."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

API = "https://markets.newyorkfed.org/api/pd"
SERIES_BREAK = "SBN2024"
SERIES = {
    "deliver_level": "PDFTD-USTET",
    "receive_level": "PDFTR-USTET",
    "deliver_published_change": "PDFTD-USTETC",
    "receive_published_change": "PDFTR-USTETC",
}
EASTERN = ZoneInfo("America/New_York")
WEEK = timedelta(weeks=1)


def nominal_release(reference: date) -> datetime:
    return datetime.combine(reference + timedelta(days=8), time(16, 15), EASTERN).astimezone(UTC)
