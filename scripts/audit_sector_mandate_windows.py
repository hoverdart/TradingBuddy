"""Identify formation windows spanning the September 2018 sector mandate change."""

import argparse
import base64
import hashlib
import json
from datetime import UTC, date, datetime
from pathlib import Path

import requests
from audit_sector_close_auctions import DAILY_HASH
from audit_sector_high_coverage import ARCHIVE as DAILY
from audit_sector_high_coverage import formation_windows
from audit_sector_spread_funding import COVERAGE_HASH, MONTHLY
from probe_sector_quote_clock import checked_path

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/sector-mandate-windows-v1")
SUBMISSIONS = "https://data.sec.gov/submissions/CIK0001064641.json"
FILINGS = {
    "prospectus_supplement": ("0001193125-18-196887", "497", "", "d578872d497.htm"),
    "june_holdings": ("0001193125-18-259922", "N-Q", "2018-06-30", "d594444dnq.htm"),
    "september_holdings": ("0001193125-18-342039", "N-CSR", "2018-09-30", "d623019dncsr.htm"),
}
LAST_PRE_CHANGE = date(2018, 9, 21)


def filing_metadata(body):
    payload = json.loads(body)
    if int(payload["cik"]) != 1064641:
        raise ValueError("EDGAR submissions belong to an unexpected trust")
    recent = payload["filings"]["recent"]
    found = {}
    for title, (accession, expected_form, expected_period, expected_document) in FILINGS.items():
        matches = [i for i, number in enumerate(recent["accessionNumber"]) if number == accession]
        if len(matches) != 1:
            raise ValueError(f"Missing or repeated EDGAR filing for {title}")
        i = matches[0]
        form, period, document = (
            recent[name][i] for name in ("form", "reportDate", "primaryDocument")
        )
        if (form, period, document) != (expected_form, expected_period, expected_document):
            raise ValueError(f"Unexpected EDGAR metadata for {title}")
        accepted = utc(datetime.fromisoformat(recent["acceptanceDateTime"][i]))
        found[title] = {
            "accession": accession,
            "report_date": period or None,
            "edgar_accepted_at_utc": accepted.isoformat(),
            "document_url": (
                "https://www.sec.gov/Archives/edgar/data/1064641/"
                f"{accession.replace('-', '')}/{document}"
            ),
        }
    return found


def submissions(path, fetch):
    if not path.exists():
        if not fetch:
            raise ValueError("Missing EDGAR submissions archive. Use --fetch to retrieve it.")
        response = requests.get(
            SUBMISSIONS,
            headers={"User-Agent": "TradingBuddy research (public EDGAR filing validation)"},
            timeout=(5, 15),
            allow_redirects=False,
        )
        if response.status_code != 200:
            raise ValueError(f"EDGAR returned HTTP {response.status_code}")
        body = response.content
        received = datetime.now(UTC).isoformat()
        filing_metadata(body)
        publish(
            path,
            {
                "url": SUBMISSIONS,
                "retrieved_at_utc": received,
                "sha256": hashlib.sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode("ascii"),
            },
        )
    record = json.loads(path.read_bytes())
    body = base64.b64decode(record["body"], validate=True)
    if record["url"] != SUBMISSIONS or hashlib.sha256(body).hexdigest() != record["sha256"]:
        raise ValueError("Changed EDGAR submissions evidence")
    return filing_metadata(body)


def interval_marks(marks, decision, last_pre, first_post):
    if first_post <= last_pre or not marks or sorted(set(marks)) != list(marks):
        raise ValueError("Unordered formation marks or invalid regime boundary")
    if marks[-1] >= decision or any(last_pre < stamp < first_post for stamp in marks):
        raise ValueError("Unexpected formation mark relative to decision or regime boundary")
    before = sum(stamp <= last_pre for stamp in marks)
    after = len(marks) - before
    return {
        "pre_change_marks": before,
        "post_change_marks": after,
        "spans_change": bool(before and after),
    }


def bound_decisions(root, expected_hash):
    marker = checked_path(_check(root, collection=True) / "coverage.json")
    if sha256(marker) != expected_hash:
        raise ValueError("Changed sector formation coverage receipt")
    return json.loads(marker.read_bytes())["decisions"]


def audit(root, monthly, daily, *, fetch=False):
    root = _check(root, collection=True)
    source = checked_path(root / "sec-submissions.json")
    filings = submissions(source, fetch)
    monthly_rows = bound_decisions(monthly, COVERAGE_HASH)
    daily_rows = bound_decisions(daily, DAILY_HASH)
    first_post = schedule("2018-09-22", "2018-09-28").index[0].date()
    reports = {
        "six_month_month_end_grid": {
            day: interval_marks(
                tuple(date.fromisoformat(value) for value in row["formation_dates_et"]),
                date.fromisoformat(day),
                LAST_PRE_CHANGE,
                first_post,
            )
            for day, row in monthly_rows.items()
        },
        "twelve_calendar_month_daily_grid": {},
    }
    windows = formation_windows()
    if set(windows) != set(daily_rows):
        raise ValueError("Daily schedule and coverage receipt disagree on decision dates")
    for day, window in windows.items():
        marks = tuple(stamp.date() for stamp in window)
        row = daily_rows[day]
        if (marks[0].isoformat(), marks[-1].isoformat(), len(marks)) != (
            row["formation_first_session_et"],
            row["formation_last_session_et"],
            row["daily_closes_expected_per_fund"],
        ):
            raise ValueError("Daily schedule and coverage receipt disagree on window bounds")
        reports["twelve_calendar_month_daily_grid"][day] = interval_marks(
            marks, date.fromisoformat(day), LAST_PRE_CHANGE, first_post
        )
    return {
        "scope": "historical_mandate_context",
        "last_pre_change_session_et": LAST_PRE_CHANGE.isoformat(),
        "first_post_change_session_et": first_post.isoformat(),
        "affected_funds": ["XLC", "XLK", "XLY"],
        "filings": filings,
        "source_hashes": {
            "submissions": sha256(source),
            "monthly": COVERAGE_HASH,
            "daily": DAILY_HASH,
        },
        "formation_windows": reports,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch", action="store_true", help="Retrieve the missing EDGAR submissions archive"
    )
    args = parser.parse_args()
    try:
        result = audit(ARCHIVE, MONTHLY, DAILY, fetch=args.fetch)
        publish(checked_path(_check(ARCHIVE, collection=True) / "scope.json"), result)
        print(json.dumps(result, indent=2))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
