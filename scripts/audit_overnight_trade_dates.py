"""Audit the NYSE Arca overnight calendar and broker settlement-date labels."""

import argparse
import json
from datetime import UTC, date, datetime, time, timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT
from public_http_receipt import request, verify_response

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.alpaca import Credentials, MissingCredentials
from tradingbuddy.data.calendar import schedule
from tradingbuddy.research.registration import publish

NEW_YORK = ZoneInfo("America/New_York")
CALENDAR_URL = "https://paper-api.alpaca.markets/v2/calendar"
ARCHIVE = Path("data/quarantine/overnight-trade-date-calendar-v1")
FIRST_TRADE_DATE = date(2026, 12, 7)
LAST_TRADE_DATE = date(2027, 1, 19)
CALENDAR_BOUNDS = {
    "TRADING": (FIRST_TRADE_DATE, LAST_TRADE_DATE),
    "SETTLEMENT": (date(2026, 12, 8), date(2027, 1, 20)),
}
CHECKPOINTS_ET = (
    "2026-12-06T20:59:59.999999",
    "2026-12-06T21:00:00",
    "2026-12-07T00:00:00",
    "2026-12-07T04:00:00",
    "2026-12-07T20:30:00",
    "2026-12-07T21:00:00",
    "2026-12-24T03:59:59",
    "2026-12-24T21:00:00",
    "2026-12-25T21:00:00",
    "2026-12-27T21:00:00",
    "2027-01-17T21:00:00",
    "2027-01-18T21:00:00",
)


def arca_overnight_trade_date(at, regular_dates):
    local = utc(at).astimezone(NEW_YORK)
    if local.time() >= time(21):
        candidate = local.date() + timedelta(days=1)
    elif local.time() < time(4):
        candidate = local.date()
    else:
        return None
    return candidate if candidate >= FIRST_TRADE_DATE and candidate in regular_dates else None


def calendar_url(mode):
    first, last = CALENDAR_BOUNDS[mode]
    query = urlencode({"start": str(first), "end": str(last), "date_type": mode})
    return f"{CALENDAR_URL}?{query}"


def capture(directory, credentials):
    headers = {"APCA-API-KEY-ID": credentials.key, "APCA-API-SECRET-KEY": credentials.secret}
    for mode in CALENDAR_BOUNDS:
        path = safe_path(directory / f"calendar-{mode.lower()}.json")
        if path.exists():
            continue
        receipt = request(calendar_url(mode), headers=headers)
        if receipt["http_status"] != 200 or receipt["error"] is not None:
            raise ValueError(
                f"Paper {mode.lower()} calendar returned HTTP {receipt['http_status']}"
            )
        publish(path, receipt)


def calendar_rows(payload, mode):
    if not isinstance(payload, list):
        raise ValueError("Expected rows in the paper calendar response")
    first, last = CALENDAR_BOUNDS[mode]
    result = {}
    for row in payload:
        trade = date.fromisoformat(row["date"])
        settlement = date.fromisoformat(row["settlement_date"])
        requested_day = trade if mode == "TRADING" else settlement
        if not first <= requested_day <= last or trade in result or settlement <= trade:
            raise ValueError("Unexpected paper calendar trade or settlement date")
        result[trade] = row
    return result


def read_calendar(directory, mode, at):
    path = safe_path(directory / f"calendar-{mode.lower()}.json")
    if not path.is_file():
        return {"status": "not_observed"}, {}
    raw = path.read_bytes()
    record = json.loads(raw)
    body, received = verify_response(record, calendar_url(mode), at)
    if body is None:
        return {"status": "not_observed"}, {}
    if record["http_status"] != 200 or record["error"] is not None:
        raise ValueError("Archived paper calendar response was unsuccessful")
    rows = calendar_rows(json.loads(body), mode)
    return {
        "status": "observed",
        "received_at_utc": received.isoformat(),
        "receipt_sha256": sha256(raw).hexdigest(),
        "rows": len(rows),
    }, rows


def core_calendar_check(broker, local):
    mismatched = []
    for day in sorted(broker.keys() & local.keys()):
        row = broker[day]
        opening, closing = (
            datetime.combine(day, time.fromisoformat(row[key]), NEW_YORK)
            for key in ("open", "close")
        )
        if (opening.astimezone(UTC), closing.astimezone(UTC)) != local[day]:
            mismatched.append(day.isoformat())
    return {
        "matching_core_days": len(broker.keys() & local.keys()) - len(mismatched),
        "missing_trade_dates_et": [str(day) for day in sorted(local.keys() - broker.keys())],
        "unexpected_trade_dates_et": [str(day) for day in sorted(broker.keys() - local.keys())],
        "different_core_hours_dates_et": mismatched,
    }


def describe_checkpoint(at, regular_dates, broker):
    trade = arca_overnight_trade_date(at, regular_dates)
    row = broker.get(trade, {})
    return {
        "event_at_utc": utc(at).isoformat(),
        "event_date_et": at.astimezone(NEW_YORK).date().isoformat(),
        "projected_arca_overnight_trade_date_et": str(trade) if trade is not None else None,
        "paper_calendar_settlement_date": row.get("settlement_date"),
        "paper_calendar_session_open_et": row.get("session_open"),
    }


def audit(directory, at):
    calendar = schedule(str(FIRST_TRADE_DATE), str(LAST_TRADE_DATE))
    local = {row.Index.date(): (row.open, row.close) for row in calendar.itertuples()}
    trade_evidence, trading = read_calendar(directory, "TRADING", at)
    settlement_evidence, settlement = read_calendar(directory, "SETTLEMENT", at)
    result = {
        "scope": "nyse_arca_overnight_calendar_projection",
        "evidence_as_of_utc": at.isoformat(),
        "paper_calendar_by_trade_date": trade_evidence,
        "paper_calendar_by_settlement_date": settlement_evidence,
        "checkpoints": [
            describe_checkpoint(
                datetime.fromisoformat(value).replace(tzinfo=NEW_YORK), local, trading
            )
            for value in CHECKPOINTS_ET
        ],
    }
    if trade_evidence["status"] == "observed":
        result["core_calendar"] = core_calendar_check(trading, local)
    if trade_evidence["status"] == settlement_evidence["status"] == "observed":
        differing = sorted(
            day for day in trading.keys() & settlement.keys() if trading[day] != settlement[day]
        )
        result["calendar_query_agreement"] = {
            "matching_rows": len(trading.keys() & settlement.keys()) - len(differing),
            "trade_date_only": [str(day) for day in sorted(trading.keys() - settlement.keys())],
            "settlement_date_only": [
                str(day) for day in sorted(settlement.keys() - trading.keys())
            ],
            "different_rows": [str(day) for day in differing],
        }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--fetch", action="store_true")
    mode.add_argument("--as-of", type=datetime.fromisoformat)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing forward archive")
        directory = safe_path(root / ARCHIVE)
        if args.fetch:
            capture(directory, Credentials.from_environment())
        now = datetime.now(UTC)
        at = utc(args.as_of) if args.as_of is not None else now
        if at > now:
            raise ValueError("The archive check requires a current or earlier clock")
        report = audit(directory, at)
        if args.retain:
            publish(safe_path(directory / f"report-{at:%Y%m%dT%H%M%S.%fZ}.json"), report)
    except (OSError, ValueError, KeyError, TypeError, MissingCredentials) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
