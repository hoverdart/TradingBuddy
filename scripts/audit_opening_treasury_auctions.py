"""Audit nominal 10-year Treasury auction awards and their first eligible XLF openings."""

import argparse
import json
import re
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from itertools import pairwise
from pathlib import Path

import requests
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import archived_response
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from pypdf.errors import PyPdfError
from treasury_auction_source import ARCHIVE, EASTERN, FISCAL_DATA, TREASURY_DIRECT, result_document

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish


def data_rows(body):
    payload = json.loads(body)
    rows = payload["data"]
    meta = payload["meta"]
    if not rows or not (len(rows) == int(meta["total-count"]) and int(meta["total-pages"]) == 1):
        raise ValueError("Expected a complete Treasury auction response")
    if payload["links"]["next"] is not None:
        raise ValueError("Treasury auction response has an uncollected page")
    return rows


def auction_opening(auction_day, sessions, created):
    days = sessions.index.date.tolist()
    idx = bisect_right(days, auction_day)
    cutoff = sessions.open.iloc[idx].to_pydatetime() + timedelta(minutes=30)
    if created > cutoff:
        raise ValueError(
            f"Treasury auction document was created after the next opening cutoff on {days[idx]}"
        )
    return days[idx].isoformat(), cutoff.isoformat()


def audit(root, repo, *, fetch=False):
    approved, config_hash = approved_calendar(repo)
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    first, last = approved.index[[0, -1]].date
    start = first - timedelta(days=70)
    calendar = schedule(start.isoformat(), (last + timedelta(days=7)).isoformat())
    folder = checked_path(root / ARCHIVE)

    def capture(name, url, parameters):
        return archived_response(
            checked_path(folder / f"{name}.json"),
            url,
            parameters,
            fetch=fetch,
            source="U.S. Treasury 10-year auctions",
        )

    listing, listing_hash = capture(
        "fiscal-data",
        FISCAL_DATA + "/auctions_query",
        {
            "filter": (
                "security_type:eq:Note,original_security_term:eq:10-Year,"
                f"auction_date:gte:{start},auction_date:lte:{last}"
            ),
            "sort": "auction_date",
            "page[size]": "100",
        },
    )
    all_rows = data_rows(listing)
    for row in all_rows:
        if (
            row["security_type"] != "Note"
            or row["original_security_term"] != "10-Year"
            or row["inflation_index_security"] not in ("Yes", "No")
            or not start <= date.fromisoformat(row["auction_date"]) <= last
        ):
            raise ValueError("Unexpected row in original 10-year note auction query")
    nominal = [row for row in all_rows if row["inflation_index_security"] == "No"]
    dates = [date.fromisoformat(row["auction_date"]) for row in nominal]
    months = [day.year * 12 + day.month for day in dates]
    if not dates or dates[0] >= first or any(right - left != 1 for left, right in pairwise(months)):
        raise ValueError(
            "Nominal 10-year Treasury auction months are duplicated, missing, or unordered"
        )

    def inspect(item):
        day, row = item
        filename = row["pdf_filenm_comp_results"]
        if re.fullmatch(rf"R_{day:%Y%m%d}_\d+\.pdf", filename) is None:
            raise ValueError(f"Auction result filename disagrees with its auction date on {day}")
        body, digest = capture(f"auction-{day}", f"{TREASURY_DIRECT}/{day.year}/{filename}", {})
        awards, created = result_document(body, row)
        close_time = datetime.strptime(row["closing_time_comp"], "%I:%M %p").time()
        closed = datetime.combine(day, close_time, EASTERN).astimezone(UTC)
        issue = date.fromisoformat(row["issue_date"])
        if not closed <= created or day >= issue or row["reopening"] not in ("Yes", "No"):
            raise ValueError(f"Inconsistent Treasury auction chronology for {day}")
        opening, cutoff = auction_opening(day, calendar, created)
        return {
            "auction_date_et": day.isoformat(),
            "cusip": row["cusip"],
            "issue_date_et": issue.isoformat(),
            "fiscal_data_record_date_et": row["record_date"],
            "reopening": row["reopening"] == "Yes",
            "result_receipt_sha256": digest,
            "competitive_close_utc": closed.isoformat(),
            "pdf_created_utc": created.isoformat(),
            "awards_usd": awards,
            "next_session_et": opening,
            "next_opening_cutoff_utc": cutoff,
        }

    with ThreadPoolExecutor(max_workers=4) as pool:
        editions = list(pool.map(inspect, zip(dates, nominal, strict=True)))
    splits = {}
    for split in SPLITS:
        approved_days = {
            day.isoformat()
            for day in approved.loc[bounds[split]["start"] : bounds[split]["end"]].index.date
        }
        pairs = [
            {
                "now_auction": current["auction_date_et"],
                "prior_auction": previous["auction_date_et"],
                "opening_session_et": current["next_session_et"],
            }
            for previous, current in pairwise(editions)
            if current["next_session_et"] in approved_days
        ]
        splits[split] = pairs
    return {
        "scope": "xlf_opening_nominal_treasury_auction_award_coverage",
        "experiment_config_sha256": config_hash,
        "fiscal_data_receipt_sha256": listing_hash,
        "inflation_indexed_auctions_excluded": len(all_rows) - len(nominal),
        "original_release_and_local_receipt_times": "unverified",
        "editions": editions,
        "opens_by_split": splits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, Path(__file__).resolve().parents[1], fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (
        ValueError,
        KeyError,
        TypeError,
        OSError,
        PyPdfError,
        requests.RequestException,
    ) as error:
        parser.error(str(error))
    print(
        json.dumps(
            {
                "verified_auctions": len(report["editions"]),
                "excluded_inflation_indexed_auctions": report[
                    "inflation_indexed_auctions_excluded"
                ],
                "next_openings_by_split": {
                    split: len(rows) for split, rows in report["opens_by_split"].items()
                },
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
