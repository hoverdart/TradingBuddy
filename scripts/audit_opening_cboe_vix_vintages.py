"""Check dated VIX evidence and Cboe methodology on the approved opening grid."""

import argparse
import json
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import InvalidOperation
from hashlib import sha256
from itertools import batched, pairwise
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import requests
from alfred_vintage_source import BATCH_SIZE, vintage_request
from audit_cboe_term_close_coverage import ARCHIVE as CBOE_ARCHIVE
from audit_cboe_term_close_coverage import HISTORIES
from audit_iex_dst_bar_coverage import SPLITS, approved_calendar
from audit_spy_cash_rate_coverage import ALFRED, OBSERVATION_LOOKBACK, archived_response
from audit_spy_vix_inputs import SERIES, alfred_vintage_closes, opening_evidence
from bs4 import BeautifulSoup
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from vix_source import cboe_closes

from tradingbuddy.config import read_config
from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/opening-cboe-vix-vintages-v1")
CBOE_NOTICE = "https://cdn.cboe.com/resources/release_notes/2025/Modifications-to-the-Strike-Selection-in-Volatility-Index-Calculations.pdf"
CBOE_NOTICE_SHA256 = "77ccaf29dc2766d67d23f2ab5b2e8d29f835976c1e6ac70506fc6baa93b53d04"
FIRST_UPDATED_CLOSE = date(2025, 2, 10)
ALFRED_LISTING = "https://alfred.stlouisfed.org/release?rid=200"
DAY = timedelta(days=1)


def listed_series(body):
    page = BeautifulSoup(body, "html.parser")
    heading = page.find("h1")
    if heading is None or heading.get_text(strip=True) != "CBOE Market Statistics":
        raise ValueError("Unexpected ALFRED Cboe release listing")
    series = set()
    for anchor in page.select("a[href]"):
        target = urlparse(anchor["href"])
        if target.path == "/series":
            series.update(parse_qs(target.query).get("seid", []))
    if SERIES not in series:
        raise ValueError("The ALFRED Cboe release listing is missing VIXCLS")
    return sorted(series)


def cboe_history(root, config_hash, first, last):
    folder = root / CBOE_ARCHIVE
    raw = checked_path(folder / "coverage.json").read_bytes()
    baseline = json.loads(raw)
    if baseline["experiment_config_sha256"] != config_hash:
        raise ValueError("Cboe coverage uses a different approved date scope")
    histories = {}
    for name, url in HISTORIES.items():
        body, digest = archived_response(
            checked_path(folder / f"{name}.json"), url, {}, fetch=False, source=name
        )
        if digest != baseline["source_receipt_sha256"][name]:
            raise ValueError(f"Cboe {name} receipt disagrees with the archived coverage")
        histories[name] = cboe_closes(body, first, last)
    return histories, sha256(raw).hexdigest()


def vintage_history(archive, opening_days, *, fetch=False):
    expected = sorted({vintage for day in opening_days for vintage in (day - DAY, day)})
    versions, receipts, anomalies = {}, {}, {}

    def read_batch(chunk):
        lower, upper = chunk[0] - OBSERVATION_LOOKBACK, chunk[-1]
        receipt = f"alfred-{SERIES}-{chunk[0]}-to-{chunk[-1]}"
        body, digest = archived_response(
            checked_path(archive / f"{receipt}.json"),
            ALFRED,
            vintage_request(SERIES, chunk, lower, upper),
            fetch=fetch,
            source=f"ALFRED {SERIES}",
        )
        future = {}
        data = alfred_vintage_closes(
            body, chunk, start=lower, end=upper, future_observations=future
        )
        return receipt, digest, data, {day: (dates, lower, upper) for day, dates in future.items()}

    with ThreadPoolExecutor(max_workers=4) as pool:
        for receipt, digest, observations, future in pool.map(
            read_batch, batched(expected, BATCH_SIZE)
        ):
            receipts[receipt] = digest
            versions.update(observations)
            anomalies.update(future)

    confirmations = {}
    for vintage, (dates, lower, upper) in sorted(anomalies.items()):
        receipt = f"single-{SERIES}-{vintage}"
        body, receipts[receipt] = archived_response(
            checked_path(archive / f"{receipt}.json"),
            ALFRED,
            vintage_request(SERIES, (vintage,), lower, upper),
            fetch=fetch,
            source=f"ALFRED single {SERIES}",
        )
        future = {}
        single = alfred_vintage_closes(
            body, (vintage,), start=lower, end=upper, future_observations=future
        )[vintage]
        confirmations[str(vintage)] = {
            "batch_future_observation_dates": [str(day) for day in sorted(dates)],
            "single_future_observation_dates": [
                str(day) for day in sorted(future.get(vintage, ()))
            ],
            "past_observations_agree": single == versions[vintage],
            "quarantined": bool(future),
        }
        versions[vintage] = {} if future else single
    return versions, receipts, confirmations


def opening_check(opened, required, histories, versions):
    if required >= opened:
        raise ValueError("Volatility closes must be from a preceding session")
    cboe = histories["VIX"]
    prior_vintage, current_vintage = versions[opened - DAY], versions[opened]
    latest_close = current_vintage.get(required)
    return {
        **opening_evidence(prior_vintage, current_vintage, cboe, required, opened),
        "cboe_vix9d_close_present": required in histories["VIX9D"],
        "opening_vintage_vix_matches_cboe": (
            latest_close == cboe[required]
            if latest_close is not None and required in cboe
            else None
        ),
        "strike_selection_method": "updated" if required >= FIRST_UPDATED_CLOSE else "original",
    }


def summarize(openings):
    return {
        "opening_sessions": len(openings),
        "opening_sessions_by_method": dict(
            Counter(row["strike_selection_method"] for row in openings.values())
        ),
        "regular_openings_by_method": dict(
            Counter(
                row["strike_selection_method"]
                for row in openings.values()
                if row["regular_session"]
            )
        ),
        "required_pairs_in_cboe_history": sum(
            row["cboe_close_present"] and row["cboe_vix9d_close_present"]
            for row in openings.values()
        ),
        "required_vix_in_prior_day_vintage": sum(
            row["prior_vintage_has_required_close"] for row in openings.values()
        ),
        "required_vix_in_opening_date_vintage": sum(
            row["decision_date_vintage_has_required_close"] for row in openings.values()
        ),
        "opening_date_vintage_missing_required_vix_dates": [
            day
            for day, row in openings.items()
            if not row["decision_date_vintage_has_required_close"]
        ],
        "opening_vintage_vix_disagreements_with_cboe": [
            day for day, row in openings.items() if row["opening_vintage_vix_matches_cboe"] is False
        ],
        "required_vix_changes_between_vintages": [
            day for day, row in openings.items() if row["required_close_changed_between_vintages"]
        ],
    }


def audit(root, cboe_root, repo, *, fetch=False):
    calendar, config_hash = approved_calendar(repo)
    first, last = calendar.index[[0, -1]].date
    sessions = schedule(str(first - OBSERVATION_LOOKBACK), str(last)).index.date
    prior_sessions = {day: preceding for preceding, day in pairwise(sessions)}
    histories, cboe_digest = cboe_history(cboe_root, config_hash, prior_sessions[first], last)
    archive = root / ARCHIVE
    notice, notice_receipt = archived_response(
        checked_path(archive / "cboe-strike-selection-2025.json"),
        CBOE_NOTICE,
        {},
        fetch=fetch,
        source="Cboe strike-selection notice",
    )
    if sha256(notice).hexdigest() != CBOE_NOTICE_SHA256:
        raise ValueError("Cboe strike-selection notice differs from the reviewed PDF")
    listing, listing_receipt = archived_response(
        checked_path(archive / "alfred-cboe-series.json"),
        ALFRED_LISTING,
        {},
        fetch=fetch,
        source="ALFRED Cboe release listing",
    )
    series = listed_series(listing)
    versions, receipts, confirmations = vintage_history(archive, calendar.index.date, fetch=fetch)
    quarantined = {day for day, row in confirmations.items() if row["quarantined"]}
    bounds = read_config(checked_path(repo / "configs/experiment_v0.yaml"))["date_splits"]
    splits = {}
    for split in SPLITS:
        rows = {}
        for session in calendar.loc[bounds[split]["start"] : bounds[split]["end"]].itertuples():
            day = session.Index.date()
            rows[str(day)] = {
                "opening_cutoff_utc": (session.open + timedelta(minutes=30)).isoformat(),
                "regular_session": session.close - session.open == timedelta(minutes=390),
                "prior_day_vintage_quarantined": str(day - DAY) in quarantined,
                "opening_date_vintage_quarantined": str(day) in quarantined,
                **opening_check(day, prior_sessions[day], histories, versions),
            }
        splits[split] = {"summary": summarize(rows), "openings": rows}
    return {
        "scope": "historical_xlf_prior_session_volatility_input_coverage_only",
        "experiment_config_sha256": config_hash,
        "original_local_pair_receipts_by_cutoff": "unverified",
        "vintage_resolution": "calendar_date_only",
        "cboe_coverage_report_sha256": cboe_digest,
        "cboe_strike_selection_notice_receipt_sha256": notice_receipt,
        "first_close_under_updated_strike_selection": str(FIRST_UPDATED_CLOSE),
        "alfred_cboe_listing_receipt_sha256": listing_receipt,
        "alfred_cboe_listed_series": series,
        "alfred_vix_receipts": receipts,
        "alfred_single_vintage_anomaly_checks": confirmations,
        "splits": splits,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--cboe-root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument(
        "--fetch", action="store_true", help="Archive missing dated ALFRED responses"
    )
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        cboe_root = _check(args.cboe_root, collection=True)
        report = audit(root, cboe_root, Path(__file__).resolve().parents[1], fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
    except (
        InvalidOperation,
        KeyError,
        OSError,
        TypeError,
        ValueError,
        requests.RequestException,
    ) as error:
        parser.error(str(error))
    print(
        json.dumps({name: split["summary"] for name, split in report["splits"].items()}, indent=2)
    )


if __name__ == "__main__":
    main()
