"""Join archived source clocks at the twelve fixed SPY opening cutoffs."""

import argparse
import json
from datetime import date, timedelta
from decimal import InvalidOperation
from hashlib import sha256
from pathlib import Path

import pandas as pd
from audit_sector_monthly_coverage import monthly_clocks
from audit_spy_cash_rate_coverage import (
    ALFRED,
    OBSERVATION_LOOKBACK,
    archived_response,
    vintage_rows,
)
from audit_spy_cash_rate_coverage import ARCHIVE as EFFR_MONTHLY_ARCHIVE
from audit_spy_cta_eod_summary import ARCHIVE as CTA_ARCHIVE
from audit_spy_daily_cash_inputs import ARCHIVE as EFFR_DAILY_ARCHIVE
from audit_spy_distribution_notices import ANNOUNCEMENTS
from audit_spy_distribution_notices import ARCHIVE as ASX_ARCHIVE
from audit_spy_official_close_coverage import INPUT_AUDIT_SHA256
from audit_spy_volatility_inputs import ARCHIVE as SIP_ARCHIVE
from audit_spy_volatility_inputs import (
    LAST_FORMATION,
    START,
    SYMBOL,
    execution_requests,
    formation_windows,
)
from check_sector_data_pilot import bar_status, decode_archived_pages, market_rows, quote_status
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-historical-cutoffs-v1")
SOURCE_REPORTS = {
    "sip": (SIP_ARCHIVE / "coverage.json", INPUT_AUDIT_SHA256),
    "cta": (
        CTA_ARCHIVE / "coverage-full.json",
        "ae318fcc18fafc38f91f2ae3848bc89f87189f353852122cd0616275350e2aea",
    ),
    "asx": (
        ASX_ARCHIVE / "coverage.json",
        "5715f5d27b8effbc3f27badc2d07bff733eb5a9edce4d0b4988f9430198603b8",
    ),
    "effr_monthly": (
        EFFR_MONTHLY_ARCHIVE / "coverage.json",
        "5cfe87cbd3b5edac9928a33a3c3d8a69d8ed4fcf236bf9e83ed4671882d3010c",
    ),
    "effr_daily": (
        EFFR_DAILY_ARCHIVE / "coverage.json",
        "10ac39fa584025fb5a7203dfbdb717b8e0d64018b8aa782cdf8a0b51f34e752a",
    ),
}


def bound_json(root, relative, digest):
    raw = checked_path(root / relative).read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"Changed source evidence at {relative}")
    return json.loads(raw)


def cta_close(row, mark):
    pairs = []
    for iteration in row["iterations"]:
        consolidated_at = pd.Timestamp(iteration["transmitted_at_utc"])
        arca = iteration["arca_participant"]
        pair_at = max(
            consolidated_at, pd.Timestamp(arca.get("transmitted_at_utc", consolidated_at))
        )
        if pair_at <= mark:
            pairs.append((pair_at, arca))
    if not pairs:
        return None
    latest_at, arca = pairs[-1]
    return {
        "first_pair_transmitted_at_utc": pairs[0][0].isoformat(),
        "selected_pair_transmitted_at_utc": latest_at.isoformat(),
        "arca_last_price_usd": arca["price_usd"],
        "matches_arca_closing_trade": arca["matches_arca_closing_trade"],
        "cta_receipt_sha256": row["cta_receipt"]["receipt_sha256"],
    }


def opening_evidence(root, day, mark, baseline):
    states = {}
    sources = {}
    for kind, request in execution_requests(mark):
        name = f"{day}-{kind}"
        sources[kind] = baseline["source_hashes"][name]
        path = SIP_ARCHIVE / f"{name}.json"
        capture = bound_json(root, path, sources[kind])
        pages = decode_archived_pages(capture, path.name, kind, request)
        states[kind] = market_rows(pages, kind, symbols=(SYMBOL,))[SYMBOL]
    bar = bar_status(states["bars"], mark, "o")
    quote = quote_status(states["quotes"], mark)
    original = baseline["decisions"][day]
    if bar != original["exact_minute"] or quote != original["first_quote_in_five_seconds"]:
        raise ValueError(f"Opening coverage disagrees with the original SIP evidence on {day}")
    first = quote.get("first_event_at_utc")
    return {
        "minute_bar_status": bar,
        "minute_bar_label_utc": mark.isoformat(),
        "five_second_quote_window": quote,
        "first_quote_event_delay_ns": (pd.Timestamp(first) - mark).value if first else None,
        "original_local_receipt_at_utc": None,
        "archive_sha256": sources,
    }


def effr_evidence(root, day, monthly, daily, source_hashes):
    decision = date.fromisoformat(day)
    prior_date = decision - timedelta(days=1)
    lower = decision - OBSERVATION_LOOKBACK
    name = f"alfred-{prior_date}"
    params = {
        "id": "EFFR",
        "cosd": lower.isoformat(),
        "coed": day,
        "vintage_date": prior_date.isoformat(),
    }
    path = EFFR_MONTHLY_ARCHIVE / f"{name}.json"
    body, digest = archived_response(checked_path(root / path), ALFRED, params, fetch=False)
    rates = vintage_rows(body, vintage=prior_date, start=lower, end=decision)
    latest = max(rates, default=None)
    effective = latest.isoformat() if latest is not None else None
    monthly_prior = monthly["prior_calendar_date"]
    if (
        digest != source_hashes["monthly"][name]
        or digest != source_hashes["daily"][str(path)]
        or effective != monthly_prior["latest_effective_date"]
        or effective != daily["latest_effective_date"]
        or prior_date.isoformat() != monthly_prior["vintage_date"]
        or prior_date.isoformat() != daily["prior_calendar_vintage"]
    ):
        raise ValueError(f"Prior-day EFFR evidence disagrees on {day}")
    return {
        "prior_calendar_vintage_et": prior_date.isoformat(),
        "effective_date": effective,
        "percent_rate": str(rates[latest]) if latest is not None else None,
        "prior_vintage_archive_sha256": digest,
        "new_effective_dates_in_same_day_vintage": monthly["additional_same_day_effective_dates"],
        "publication_resolution": "calendar_date",
    }


def formation_distributions(dates, notices, mark):
    result = {}
    for day in dates[1:]:
        if day not in notices:
            continue
        notice = notices[day]
        published_at = pd.Timestamp(notice["asx_publication_upper_bound_utc"])
        result[day] = {
            "asx_publication_upper_bound_utc": published_at.isoformat(),
            "terms_public_by_formation_cutoff": {
                "asx_announcement_id": notice["asx_announcement_id"],
                "usd_per_share": notice["usd_per_share"],
                "us_payable_date": notice["us_payable_date"],
                "issuer_notice_receipt_sha256": notice["issuer_notice"]["receipt_sha256"],
            }
            if published_at <= mark
            else None,
            "original_local_cash_credit_at_utc": None,
        }
    return result


def audit(root):
    root = _check(root, collection=True)
    reports = {
        name: bound_json(root, path, digest) for name, (path, digest) in SOURCE_REPORTS.items()
    }
    sip, cta, asx = (reports[name] for name in ("sip", "cta", "asx"))
    monthly, daily = (reports[name] for name in ("effr_monthly", "effr_daily"))
    calendar = schedule(START, LAST_FORMATION)
    session_dates = {str(day.date()) for day in calendar.index}
    clocks = monthly_clocks()
    notices = {row["us_ex_date_et"]: row for row in asx["notices"]}
    if (
        sip["symbol"] != SYMBOL
        or sip["data_feed"] != "sip"
        or sip["decisions"].keys() != clocks.keys()
        or monthly["decisions"].keys() != clocks.keys()
        or set(daily["monthly_single_vintages_reconciled"]) != clocks.keys()
        or cta["status"] != "verified"
        or cta["samples"].keys() != session_dates
        or cta["source_hashes"]["input_audit"] != INPUT_AUDIT_SHA256
        or asx["symbol"] != SYMBOL
        or asx["original_spy_distribution_evidence"]["input_coverage"] != INPUT_AUDIT_SHA256
        or notices.keys() != ANNOUNCEMENTS.keys()
        or len(notices) != len(asx["notices"])
    ):
        raise ValueError("Source reports do not cover the fixed SPY historical cutoff grid")

    decisions = {}
    for day, dates in formation_windows(calendar, clocks).items():
        mark = clocks[day][0]
        original = sip["decisions"][day]
        rate = monthly["decisions"][day]
        if (
            pd.Timestamp(original["opening_mark_utc"]) != mark
            or pd.Timestamp(rate["opening_mark_utc"]) != mark
            or original["preceding_session_et"] != dates[0]
            or original["formation_first_session_et"] != dates[1]
            or original["formation_last_session_et"] != dates[-1]
            or original["formation_sessions_expected"] != len(dates) - 1
        ):
            raise ValueError(
                f"Source reports disagree on the fixed cutoff or formation dates for {day}"
            )

        closes = {session: cta_close(cta["samples"][session], mark) for session in dates}
        distributions = formation_distributions(dates, notices, mark)
        decisions[day] = {
            "opening_cutoff_utc": mark.isoformat(),
            "formation_baseline_session_et": dates[0],
            "formation_cta_closes": closes,
            "formation_distributions": distributions,
            "effr": effr_evidence(
                root,
                day,
                rate,
                daily["daily_coverage"][day],
                {"monthly": monthly["source_hashes"], "daily": daily["source_hashes"]},
            ),
            "sip_opening_archive": opening_evidence(root, day, mark, sip),
        }
    return {
        "scope": "historical_spy_source_clock_coverage",
        "symbol": SYMBOL,
        "original_decision_time_receipt": "unverified",
        "source_reports": {
            name: {"path": str(path), "sha256": digest}
            for name, (path, digest) in SOURCE_REPORTS.items()
        },
        "coverage": {
            "formation_windows_with_matching_cta_pairs_by_cutoff_et": [
                day
                for day, decision in decisions.items()
                if all(
                    row is not None and row["matches_arca_closing_trade"]
                    for row in decision["formation_cta_closes"].values()
                )
            ],
            "formation_ex_dates_with_public_asx_terms_et": sorted(
                {
                    ex_date
                    for decision in decisions.values()
                    for ex_date, row in decision["formation_distributions"].items()
                    if row["terms_public_by_formation_cutoff"] is not None
                }
            ),
            "opening_cutoffs_with_prior_day_effr_et": [
                day for day, decision in decisions.items() if decision["effr"]["effective_date"]
            ],
            "opening_cutoffs_with_first_usable_archived_quote_after_cutoff_et": [
                day
                for day, decision in decisions.items()
                if (
                    decision["sip_opening_archive"]["five_second_quote_window"]["status"]
                    == "present"
                    and decision["sip_opening_archive"]["first_quote_event_delay_ns"] > 0
                )
            ],
        },
        "opening_cutoffs": decisions,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    args = parser.parse_args()
    try:
        report = audit(args.root)
        publish(
            checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage.json"), report
        )
        print(json.dumps(report, indent=2))
    except (InvalidOperation, KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
