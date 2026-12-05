"""Compare archived paper Calendar API fields on the approved replay dates."""

import argparse
import json
from datetime import UTC, date, datetime, time, timedelta
from pathlib import Path

from audit_approved_distributions import approved_scopes
from check_forward_coverage import DEFAULT_ROOT
from check_paper_market_calendar import (
    BASE,
    EASTERN,
    MARKET,
    capture,
    compare_calendar,
    read_receipt,
)
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish
from tradingbuddy.research.settlement_calendar import published_settlement_date

ARCHIVE = Path("data/quarantine/approved-market-calendar-v1")


def requests_for(start, end):
    bounds = {"start": start.isoformat(), "end": end.isoformat()}
    return {
        "v2": ("https://paper-api.alpaca.markets/v2/calendar", {**bounds, "date_type": "TRADING"}),
        "v3": (f"{BASE}/calendar/{MARKET}", {**bounds, "timezone": "UTC"}),
    }


def legacy_core(payload):
    if not isinstance(payload, list):
        raise ValueError("Unexpected v2 US calendar response")
    rows = []
    for source in payload:
        day = date.fromisoformat(source["date"])
        rows.append(
            {
                "date": source["date"],
                "core_start": datetime.combine(
                    day, time.fromisoformat(source["open"]), EASTERN
                ).isoformat(),
                "core_end": datetime.combine(
                    day, time.fromisoformat(source["close"]), EASTERN
                ).isoformat(),
                "settlement_date": source.get("settlement_date"),
            }
        )
    return {"market": {"mic": MARKET}, "calendar": rows}


def settlement_rows(payload):
    results = {}
    for row in payload["calendar"]:
        trade = date.fromisoformat(row["date"])
        raw_due = row.get("settlement_date")
        due = date.fromisoformat(raw_due) if raw_due is not None else None
        if due is not None and due <= trade:
            raise ValueError("Calendar settlement date does not follow the trade date")
        results[trade] = due
    return results


def compare_settlement(legacy, current, expected, following):
    later, earlier, agreements = [], [], []
    unresolved, endpoint_differences = [], []
    published_comparisons = {}
    versions = {"v2": settlement_rows(legacy), "v3": settlement_rows(current)}
    for day, (opening, _) in expected.items():
        first, second = (version.get(day) for version in versions.values())
        if first is None or second is None:
            unresolved.append(day.isoformat())
        elif first != second:
            endpoint_differences.append(
                {
                    "trade_date_et": day.isoformat(),
                    "v2": first.isoformat(),
                    "v3": second.isoformat(),
                }
            )
        else:
            next_session = following[day]
            if first == next_session:
                agreements.append(day)
            else:
                differences = later if first > next_session else earlier
                differences.append(
                    {
                        "trade_date_et": day.isoformat(),
                        "exchange_next_session_et": next_session.isoformat(),
                        "paper_settlement_date_et": first.isoformat(),
                    }
                )
            evidence = published_settlement_date(day, as_of=opening)
            if evidence is not None:
                published_comparisons[day.isoformat()] = {
                    "published_settlement_date_et": evidence.settles_on.isoformat(),
                    "notice_available_at_utc": evidence.available_at.isoformat(),
                    "source_url": evidence.source_url,
                    "matches_paper": first == evidence.settles_on,
                }
    return {
        "equal_to_next_exchange_session_count": len(agreements),
        "after_next_exchange_session": later,
        "before_next_exchange_session": earlier,
        "missing_settlement_dates_et": unresolved,
        "settlement_differences_between_endpoints": endpoint_differences,
        "published_notices": published_comparisons,
    }


def audit_split(directory, start, end, client):
    extended = schedule(start.isoformat(), (end + timedelta(days=7)).isoformat())
    expected = {
        row.Index.date(): (row.open, row.close)
        for row in extended.itertuples()
        if row.Index.date() <= end
    }
    days = tuple(stamp.date() for stamp in extended.index)
    following = dict(zip(days[:-1], days[1:], strict=True))
    responses, evidence = {}, {}
    for version, (endpoint, parameters) in requests_for(start, end).items():
        path = checked_path(directory / f"{version}.json")
        if client is not None and not path.exists():
            capture(path, endpoint, parameters, client)
        payload, _, received, digest = read_receipt(path, endpoint, parameters)
        if received > datetime.now(UTC):
            raise ValueError("Calendar receipt time is in the future")
        core = legacy_core(payload) if version == "v2" else payload
        responses[version] = core
        evidence[version] = {
            "received_at_utc": received.isoformat(),
            "receipt_sha256": digest,
            **compare_calendar(core, expected, start=start, end=end),
        }
    return {
        "approved_dates_et": [start.isoformat(), end.isoformat()],
        "expected_core_sessions": len(expected),
        "core_calendar_evidence": evidence,
        "settlement": compare_settlement(responses["v2"], responses["v3"], expected, following),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private archive")
        archive = checked_path(root / ARCHIVE)
        scopes, config_digest = approved_scopes(Path(__file__).resolve().parents[1] / "configs")
        client = Credentials.from_environment() if args.fetch else None
        report = {
            "scope": "approved_dates_read_only_market_and_settlement_calendar",
            "experiment_sha256": config_digest,
            "original_broker_calendar_publication_times": "unobserved",
            "splits": {
                split: audit_split(checked_path(archive / split), start, end, client)
                for split, (start, end) in scopes.items()
            },
        }
        publish(checked_path(archive / "report.json"), report)
        print(json.dumps(report, sort_keys=True))
    except (MissingCredentials, OSError, TypeError, ValueError, KeyError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
