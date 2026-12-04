"""Track corporate-action evidence known at the SPY opening comparison clock."""

import json
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import observe_sector_distributions as issuer
from check_sector_data_pilot import archived_response_bytes, decode_archived_pages
from verify_alpaca_stream import parse_utc, safe_read

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, HistoricalClient

ARCHIVE = Path("data/quarantine/c3-opening-to-late-day-inputs")
SYMBOL = "SPY"
KIND = "corporate_actions"
PROCESS_LOOKBACK = timedelta(days=366)


def checked(path):
    if _check(path, collection=True) != path:
        raise ValueError("SPY corporate action evidence path contains a symlink")
    return path


def action_request(session):
    return {
        "symbols": SYMBOL,
        "start": (session - PROCESS_LOOKBACK).isoformat(),
        "end": session.isoformat(),
        "data_quality": "all",
        "region": "us",
        "sort": "asc",
        "limit": 1000,
    }


def vendor_folder(root, session):
    return checked(root / ARCHIVE / session.isoformat() / "actions")


def capture_vendor(root, session):
    path = checked(vendor_folder(root, session) / f"{datetime.now(UTC):%Y%m%dT%H%M%S%fZ}.json")
    archived_response_bytes(
        path, KIND, action_request(session), HistoricalClient(Credentials.from_environment())
    )
    return path.name


def observed_issuer_actions(root, first_date, session, cutoff):
    result = {
        "source": "state_street_distribution_history",
        "archive_first_ex_date": issuer.EX_START,
        "archive_last_ex_date": issuer.EX_END,
    }
    if not issuer.EX_START <= first_date.isoformat() <= session.isoformat() <= issuer.EX_END:
        return {**result, "status": "outside_archive_scope"}
    report = issuer.audit(
        checked(root / issuer.SPY_ARCHIVE), cutoff, symbols=(SYMBOL,), include_latest_receipt=True
    )
    latest = report["latest_successful_receipts"].get(SYMBOL)
    if latest is None:
        return {**result, "status": "not_observed"}
    versions = report["versions"][SYMBOL]
    dates = [
        day
        for day, rows in sorted(versions.items())
        if first_date.isoformat() <= day <= session.isoformat()
        and rows[-1]["issuer_record"] is not None
    ]
    return {
        **result,
        **latest,
        "status": "matching_records" if dates else "no_matching_record_in_observation",
        "visible_ex_dates_et": dates,
    }


def describe_vendor(path, raw, capture, request, first_date, session):
    count = 0
    candidates, undated = Counter(), Counter()
    for page in decode_archived_pages(capture, path.name, KIND, request):
        groups = page["corporate_actions"]
        if not isinstance(groups, dict):
            raise ValueError("Unexpected SPY corporate action response envelope")
        for kind, rows in groups.items():
            if rows is None:
                continue
            if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
                raise ValueError("Unexpected SPY corporate action records")
            for row in rows:
                count += 1
                dates = [
                    date.fromisoformat(row[key])
                    for key in ("ex_date", "effective_date")
                    if row.get(key)
                ]
                if not dates:
                    undated[kind] += 1
                elif any(first_date <= day <= session for day in dates):
                    candidates[kind] += 1
    if candidates:
        status = "matching_records"
    elif undated:
        status = "event_dates_unresolved"
    else:
        status = "no_matching_record_in_observation"
    return {
        "status": status,
        "archive_sha256": sha256(raw).hexdigest(),
        "returned_records": count,
        "candidate_records_by_type": dict(candidates),
        "undated_records_by_type": dict(undated),
    }


def observed_vendor_actions(root, first_date, session, cutoff, as_of):
    request = action_request(session)
    eligible = []
    for path in sorted(vendor_folder(root, session).glob("*.json")):
        raw = safe_read(path)
        capture = json.loads(raw)
        receipts = [parse_utc(page["retrieved_at_utc"]) for page in capture["pages"]]
        if not receipts or receipts != sorted(receipts):
            raise ValueError("SPY corporate action page receipts are missing or unordered")
        if receipts[-1] <= as_of:
            eligible.append((receipts[-1], path, raw, capture))

    def select(by):
        matches = [item for item in eligible if item[0] <= by]
        if not matches:
            return {"status": "not_observed"}
        received, path, raw, capture = max(matches, key=lambda item: item[0])
        if any(stamp == received and payload != raw for stamp, _, payload, _ in matches):
            raise ValueError(
                "SPY corporate action observations share an indistinguishable receipt time"
            )
        return {
            "available_at_utc": received.isoformat(),
            **describe_vendor(path, raw, capture, request, first_date, session),
        }

    at_cutoff, latest = select(cutoff), select(as_of)
    return {
        "source": "alpaca_corporate_actions",
        "query_start_et": request["start"],
        "query_end_et": request["end"],
        "by_opening_cutoff": at_cutoff,
        **({"later_observation": latest} if latest != at_cutoff else {}),
    }


def audit(root, previous, session, opening_cutoff, as_of):
    first_date = previous + timedelta(days=1)
    cutoff = min(opening_cutoff, as_of)
    return {
        "opening_cutoff_utc": opening_cutoff.isoformat(),
        "checked_at_utc": cutoff.isoformat(),
        "effective_date_interval_et": [first_date.isoformat(), session.isoformat()],
        "issuer_by_opening_cutoff": observed_issuer_actions(root, first_date, session, cutoff),
        "vendor": observed_vendor_actions(root, first_date, session, cutoff, as_of),
        "price_normalization_policy": "unresolved",
    }


def capture(root, session):
    issuer_result = issuer.capture(checked(root / issuer.SPY_ARCHIVE), symbols=(SYMBOL,))
    return {"issuer": issuer_result, "vendor_archive": capture_vendor(root, session)}
