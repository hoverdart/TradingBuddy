"""Join VIX, benchmark and IEX evidence at fixed SPY research cutoffs."""

import argparse
import json
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import check_spy_issuer_availability as issuer
import observe_spy_cash_rates as cash
import observe_spy_vix as vix
import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from check_spy_monthly_inputs import combine_coverage
from probe_alpaca_stream import MODEL_MINUTES, PROBE_MINUTES, opening_bounds
from probe_iex_quote_freshness import DRILL_DATA_AGE_MS
from probe_sector_quote_clock import checked_path
from verify_alpaca_stream import opening_capture, verify_attempt

from tradingbuddy.data.access import _check

SHARED_STREAM_DATES = frozenset(date(2026, 12, day) for day in (4, 7, 8, 9, 10))
MONTHLY_STREAM_DATES = frozenset((date(2027, 1, 4), date(2027, 2, 1)))
MAX_QUOTE_AGE_NS = DRILL_DATA_AGE_MS * 1_000_000


def qualify_book(book, opened, boundary):
    if book["status"] != "two_sided_quote":
        return book
    event = pd.Timestamp(book["quote_event_at_utc"])
    received = pd.Timestamp(book["first_receipt_at_utc"])
    age_ns = boundary.value - event.value
    if not pd.Timestamp(opened) <= event < boundary or not event <= received <= boundary:
        raise ValueError("SPY quote was unavailable at the opening cutoff")
    if age_ns != book["event_age_ns"]:
        raise ValueError("SPY quote age disagrees with the opening cutoff")
    return {**book, "status": "observed" if age_ns <= MAX_QUOTE_AGE_NS else "stale_quote"}


def quote_at_cutoff(root, day, as_of, cutoff):
    base = {"feed": "iex", "symbol": "SPY", "maximum_event_age_ms": DRILL_DATA_AGE_MS}
    if day not in SHARED_STREAM_DATES | MONTHLY_STREAM_DATES:
        return {**base, "status": "capture_not_scheduled"}
    minutes = MODEL_MINUTES if day in SHARED_STREAM_DATES else PROBE_MINUTES
    opened, deadline = opening_bounds(day, minutes=minutes)
    boundary = pd.Timestamp(cutoff)
    if boundary != pd.Timestamp(opened) + timedelta(minutes=2):
        raise ValueError("IEX window disagrees with the SPY opening cutoff")
    if as_of < boundary:
        return {**base, "status": "cutoff_pending"}

    attempt, manifest, reason = opening_capture(root, day, as_of, minutes)
    if reason is not None:
        return {**base, "status": reason}
    digest = sha256(manifest).hexdigest()
    if "quotes" not in json.loads(manifest)["subscription"]:
        return {**base, "status": "stream_without_quotes", "capture_manifest_sha256": digest}
    verified = verify_attempt(attempt, day, opened, deadline, minutes=minutes)
    if verified["manifest_sha256"] != digest:
        raise ValueError("IEX opening receipt changed during verification")
    quotes = verified["quote_observations"]
    evidence = {**base, "capture_manifest_sha256": digest, "verification_status": quotes["status"]}
    if quotes["status"] != "verified":
        return {**evidence, "status": "quote_archive_unverified"}
    (row,) = [item for item in quotes["cutoffs"] if pd.Timestamp(item["boundary_utc"]) == boundary]
    book = qualify_book(row["symbols"]["SPY"], opened, boundary)
    result = {**evidence, "quote_frames_sha256": quotes["frames_sha256"], **book}
    if "durable_cutoff" in quotes:
        durable = quotes["durable_cutoff"]
        result["durable_cutoff"] = {
            key: value for key, value in durable.items() if key != "symbols"
        }
        if durable["status"] == "verified":
            if pd.Timestamp(durable["boundary_utc"]) != boundary:
                raise ValueError("Committed SPY quote cutoff disagrees with the opening cutoff")
            result["durable_cutoff"]["spy_quote"] = qualify_book(
                durable["symbols"]["SPY"], opened, boundary
            )
    return result


def join_inputs(monthly, volatility, distributions, quotes):
    daily = monthly["daily_openings"]
    vix_openings = volatility["openings"]
    if (
        monthly["as_of_utc"] != volatility["as_of_utc"]
        or daily.keys() != vix_openings.keys()
        or daily.keys() != quotes.keys()
    ):
        raise ValueError("VIX, benchmark and quote checks must use the same session grid and clock")
    result = {}
    for day, opening in daily.items():
        vix_day = vix_openings[day]
        if (
            vix_day["cutoff_utc"] != opening["cutoff_utc"]
            or vix_day["required_prior_session_et"] != opening["previous_close"]["session_et"]
        ):
            raise ValueError(f"VIX and SPY opening checks disagree for {day}")
        observed = {
            "vix_close": vix_day["selected_close_by_cutoff"] is not None,
            "effr_benchmark": opening["effr"]["latest_observation"] is not None,
            "iex_quote": quotes[day]["status"] == "observed",
        }
        result[day] = {
            "cutoff_utc": opening["cutoff_utc"],
            "candidate_input_coverage": (
                "pending"
                if not vix_day["cutoff_elapsed"]
                else "observed"
                if all(observed.values())
                else "incomplete"
            ),
            "observed_inputs": observed,
            "vix": vix_day,
            "effr": opening["effr"],
            "iex_quote": quotes[day],
            "issuer_close": opening["previous_close"],
        }
    return {
        "scope": "observed_vix_candidate_input_coverage_only",
        "as_of_utc": monthly["as_of_utc"],
        "daily_openings": result,
        "december_distribution_cutoffs": distributions,
        "broker_cash_credits": "unobserved",
    }


def audit(root, as_of):
    root = _check(root, collection=True)
    if not root.is_dir():
        raise ValueError("Expected an existing forward archive")
    issuer_report = issuer.audit(root, as_of)
    cash_report = cash.audit(checked_path(root / cash.ARCHIVE), as_of, include_receipt_hashes=True)
    monthly = combine_coverage(issuer_report, cash_report)
    volatility = vix.audit(checked_path(root / vix.ARCHIVE), as_of)
    quotes = {}
    for day, row in monthly["daily_openings"].items():
        try:
            quotes[day] = quote_at_cutoff(root, date.fromisoformat(day), as_of, row["cutoff_utc"])
        except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
            quotes[day] = {
                "feed": "iex",
                "symbol": "SPY",
                "status": "quote_archive_invalid",
                "reason": str(error),
            }
    return join_inputs(monthly, volatility, issuer_report["december_distribution_ex_dates"], quotes)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=cash.parse_time)
    args = parser.parse_args()
    now = datetime.now(UTC)
    at = args.as_of or now
    if at > now:
        parser.error("The audit requires a current or earlier clock")
    try:
        print(json.dumps(audit(args.root, at), indent=2))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
