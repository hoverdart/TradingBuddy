"""Published regular-way equity settlement dates for bounded research checks."""

from dataclasses import dataclass
from datetime import UTC, date, datetime

from buddycore.contracts import UTCDateTime, utc


@dataclass(frozen=True)
class PublishedSettlementDate:
    settles_on: date
    available_at: UTCDateTime
    source_url: str


# The notices specify the publication date. The lookup uses the start of the
# following New York day as a conservative availability bound.
_FINRA_2019 = "https://www.finra.org/sites/default/files/notice_doc_file_ref/Information-Notice-122118.pdf#page=3"
_FINRA_JULY_2019 = _FINRA_2019.replace("#page=3", "#page=2")
_NSCC_COLUMBUS_2024 = "https://www.dtcc.com/-/media/Files/pdf/2024/9/11/a9492.pdf#page=1"
_NSCC_VETERANS_2024 = "https://www.dtcc.com/-/media/Files/pdf/2024/10/11/a9503.pdf#page=1"
_NASDAQ_MOURNING = "https://classic.nasdaqtrader.com/TraderNews.aspx?id=ECA2024-632"
_NSCC_2025 = "https://www.dtcc.com/-/media/Files/pdf/2025/9/3/a9637.pdf#page=1"
_NSCC_VETERANS_2025 = "https://www.dtcc.com/-/media/Files/pdf/2025/10/2/a9648.pdf#page=1"
_NSCC_COLUMBUS_2026 = (
    "https://files.dtcc.com/download/assets/a9824/f3f7da2eb14811f189eac6d844b54df3#page=1"
)
_NSCC_VETERANS_2026 = (
    "https://files.dtcc.com/download/assets/a9837/4e1ad20ac81311f1bc5496aa4f97f152#page=1"
)

_NOTICES = (
    (
        _FINRA_JULY_2019,
        datetime(2018, 12, 22, 5, tzinfo=UTC),
        (
            ("2019-06-28", "2019-07-02"),
            ("2019-07-01", "2019-07-03"),
            ("2019-07-02", "2019-07-05"),
            ("2019-07-03", "2019-07-08"),
        ),
    ),
    (
        _FINRA_2019,
        datetime(2018, 12, 22, 5, tzinfo=UTC),
        (
            ("2019-10-08", "2019-10-10"),
            ("2019-10-09", "2019-10-11"),
            ("2019-10-10", "2019-10-15"),
            ("2019-10-11", "2019-10-16"),
            ("2019-10-14", "2019-10-16"),
            ("2019-11-05", "2019-11-07"),
            ("2019-11-06", "2019-11-08"),
            ("2019-11-07", "2019-11-12"),
            ("2019-11-08", "2019-11-13"),
            ("2019-11-11", "2019-11-13"),
        ),
    ),
    (
        _NSCC_COLUMBUS_2024,
        datetime(2024, 9, 12, 4, tzinfo=UTC),
        (("2024-10-11", "2024-10-15"), ("2024-10-14", "2024-10-15")),
    ),
    (
        _NSCC_VETERANS_2024,
        datetime(2024, 10, 12, 4, tzinfo=UTC),
        (("2024-11-08", "2024-11-12"), ("2024-11-11", "2024-11-12")),
    ),
    (
        _NASDAQ_MOURNING,
        datetime(2025, 1, 1, 5, tzinfo=UTC),
        (("2025-01-08", "2025-01-09"),),
    ),
    (
        _NSCC_2025,
        datetime(2025, 9, 4, 4, tzinfo=UTC),
        (
            ("2025-10-10", "2025-10-14"),
            ("2025-10-13", "2025-10-14"),
        ),
    ),
    (
        _NSCC_VETERANS_2025,
        datetime(2025, 10, 3, 4, tzinfo=UTC),
        (("2025-11-10", "2025-11-12"), ("2025-11-11", "2025-11-12")),
    ),
    (
        _NSCC_COLUMBUS_2026,
        datetime(2026, 9, 16, 4, tzinfo=UTC),
        (
            ("2026-10-09", "2026-10-13"),
            ("2026-10-12", "2026-10-13"),
        ),
    ),
    (
        _NSCC_VETERANS_2026,
        datetime(2026, 10, 15, 4, tzinfo=UTC),
        (
            ("2026-11-10", "2026-11-12"),
            ("2026-11-11", "2026-11-12"),
        ),
    ),
)

_PUBLISHED_DATES = {
    date.fromisoformat(session): PublishedSettlementDate(
        settles_on=date.fromisoformat(settlement), available_at=available_at, source_url=source
    )
    for source, available_at, rows in _NOTICES
    for session, settlement in rows
}


def published_settlement_date(
    session_date: date, *, as_of: datetime
) -> PublishedSettlementDate | None:
    """Resolve a New York trade date from a notice available at the UTC cutoff."""
    cutoff = utc(as_of)
    published = _PUBLISHED_DATES.get(session_date)
    return published if published is not None and published.available_at <= cutoff else None
