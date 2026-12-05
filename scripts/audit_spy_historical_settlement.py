"""Audit dated regular-way settlement evidence for the fixed 2019 SPY calendar."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from audit_approved_market_calendar import legacy_core, requests_for, settlement_rows
from audit_sector_monthly_coverage import monthly_clocks
from check_paper_market_calendar import capture, compare_calendar, read_receipt
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish
from tradingbuddy.research.settlement_calendar import published_settlement_date

ARCHIVE = Path("data/quarantine/spy-historical-settlement-v1")
START, END = date(2019, 1, 1), date(2019, 12, 31)


def agreement(first, second):
    if first is None or second is None:
        return "missing_settlement_date", None
    if first != second:
        return "endpoint_disagreement", None
    return "agrees", first


def settlement_comparison(core_sessions, paper_dates, second_exchange_day):
    rows = {}
    for day, (opened, _) in core_sessions.items():
        first, second = (paper_dates[version].get(day) for version in ("v2", "v3"))
        status, agreed = agreement(first, second)
        exchange_day = second_exchange_day[day]
        notice = published_settlement_date(day, as_of=opened)
        rows[day] = {
            "status": status,
            "v2_settlement_date_et": first.isoformat() if first is not None else None,
            "v3_settlement_date_et": second.isoformat() if second is not None else None,
            "agreed_settlement_date_et": agreed.isoformat() if agreed is not None else None,
            "second_exchange_session_et": exchange_day.isoformat(),
            "matches_second_exchange_session": agreed == exchange_day if agreed else None,
            "published_notice": {
                "settlement_date_et": notice.settles_on.isoformat(),
                "available_at_utc": notice.available_at.isoformat(),
                "source_url": notice.source_url,
                "matches_paper": agreed == notice.settles_on if agreed else None,
            }
            if notice is not None
            else None,
        }
    return rows


def audit(root, client=None):
    archive = checked_path(_check(root, collection=True) / ARCHIVE)
    calendar = schedule(START.isoformat(), (END + timedelta(days=7)).isoformat())
    days = [stamp.date() for stamp in calendar.index]
    core = {
        row.Index.date(): (row.open, row.close)
        for row in calendar.itertuples()
        if row.Index.date() <= END
    }
    second_exchange_day = dict(zip(days[:-2], days[2:], strict=True))
    paper_dates, evidence = {}, {}
    for version, (endpoint, request) in requests_for(START, END).items():
        path = checked_path(archive / f"{version}.json")
        if client is not None and not path.exists():
            capture(path, endpoint, request, client)
        payload, _, received, digest = read_receipt(path, endpoint, request)
        if received > datetime.now(UTC):
            raise ValueError("Calendar receipt time is in the future")
        normalized = legacy_core(payload) if version == "v2" else payload
        comparison = compare_calendar(normalized, core, start=START, end=END)
        if not comparison["agrees"]:
            raise ValueError(f"Paper {version} trading sessions disagree with the 2019 NYSE grid")
        paper_dates[version] = settlement_rows(normalized)
        evidence[version] = {
            "received_at_utc": received.isoformat(),
            "receipt_sha256": digest,
            "exchange_calendar_comparison": comparison,
        }

    rows = settlement_comparison(core, paper_dates, second_exchange_day)
    clocks = monthly_clocks()
    first_2020_session = next(day for day in days if day > END)
    monthly_sessions = list(map(date.fromisoformat, clocks))
    next_opening = dict(
        zip(monthly_sessions, [*monthly_sessions[1:], first_2020_session], strict=True)
    )
    monthly = {}
    for session, (cutoff, _) in clocks.items():
        day = date.fromisoformat(session)
        if core[day][0] + timedelta(minutes=2) != cutoff:
            raise ValueError(f"Changed SPY cutoff for {session}")
        agreed = rows[day]["agreed_settlement_date_et"]
        due = date.fromisoformat(agreed) if agreed is not None else None
        monthly[session] = {
            "opening_cutoff_utc": cutoff.isoformat(),
            "agreed_settlement_date_et": agreed,
            "next_monthly_session_et": next_opening[day].isoformat(),
            "paper_settlement_before_next_monthly_session": due < next_opening[day]
            if due is not None
            else None,
        }
    return {
        "scope": "2019_spy_regular_way_settlement_date_evidence",
        "historical_paper_calendar_publication_times": "unobserved",
        "broker_cash_credit_times": "unobserved",
        "paper_calendar_evidence": evidence,
        "sessions": {day.isoformat(): row for day, row in rows.items()},
        "monthly_openings": monthly,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        result = audit(root, Credentials.from_environment() if args.fetch else None)
        publish(checked_path(root / ARCHIVE / "coverage.json"), result)
        print(json.dumps(result, indent=2))
    except (MissingCredentials, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
