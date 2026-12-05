"""Observe dated iShares IWM holdings before the Russell study's market opens."""

import argparse
import json
import re
from collections import Counter
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from check_forward_coverage import DEFAULT_ROOT
from opening_receipt_publication import checked, publish_timed_report, read_timed_report
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.data.calendar import schedule

ARCHIVE = Path("data/quarantine/russell-reconstitution-close-v1/iwm-holdings")
DATES = (date(2026, 12, 10), date(2026, 12, 11), date(2026, 12, 14))
PAIRS = {"preceding_session": DATES[:2], "reconstitution_session": DATES[1:]}
ET = ZoneInfo("America/New_York")
PRODUCT = "239710"
FUND = "iShares Russell 2000 ETF"
URL = "https://www.ishares.com/varnish-api/blk-one01-product-data/product-data/api/v2/get-product-data"
HEADERS = {"Accept": "application/json", "x-application-id": "pp-ui-csr"}
ISIN = re.compile(r"[A-Z]{2}[A-Z0-9]{9}[0-9]")
READ_ERRORS = (OSError, KeyError, TypeError, ValueError)


def source_url(holdings_date):
    return (
        URL
        + "?"
        + urlencode(
            {
                "appSubType": "ISHARES",
                "appType": "PRODUCT_PAGE",
                "component": "holdings.all",
                "locale": "en_US",
                "portfolioId": PRODUCT,
                "targetSite": "us-ishares",
                "userType": "individual",
                "excludeContent": "true",
                "asOfDate": holdings_date.strftime("%Y%m%d"),
                "includeConfig": "true",
            }
        )
    )


def plan(session):
    if session not in DATES:
        raise ValueError("Unknown IWM holdings observation session")
    sessions = schedule(str(session - timedelta(days=7)), str(session))
    if len(sessions) < 2 or sessions.index[-1].date() != session:
        raise ValueError("IWM holdings observation needs a session and its predecessor")
    holdings_date = sessions.index[-2].date()
    opening = sessions.iloc[-1]["open"].to_pydatetime()
    return {
        "session_date_et": session.isoformat(),
        "requested_holdings_date_et": holdings_date.isoformat(),
        "launch_at_utc": (opening - timedelta(minutes=1)).isoformat(),
        "request_end_exclusive_utc": (opening - timedelta(seconds=30)).isoformat(),
        "receipt_due_utc": opening.isoformat(),
        "source_url": source_url(holdings_date),
    }


def inspect_source(page, holdings_date, available):
    raw, received = verify_response(page, source_url(holdings_date), available)
    if raw is None:
        raise ValueError("Publication precedes the holdings response")
    result = {
        "http_received_at_utc": received.isoformat(),
        "http_status": page["http_status"],
        "body_sha256": page["body_sha256"],
    }
    if page["http_status"] != 200 or page["error"] is not None:
        return {**result, "status": "http_unavailable"}, None
    data = json.loads(raw)
    if str(data["productId"]) != PRODUCT or data["fundName"] != FUND:
        raise ValueError("Unexpected fund in the issuer response")
    holdings = data["componentsByNameMap"]["holdings"]["containersByNameMap"]["all"]
    fields = holdings["dataPointsByNameMap"]
    date_code = fields["asOfDate"]["value"]
    if type(date_code) is not int or len(str(date_code)) != 8:
        raise ValueError("Issuer holdings date is missing or malformed")
    actual = datetime.strptime(str(date_code), "%Y%m%d").date()
    result["returned_holdings_date_et"] = actual.isoformat()
    if actual != holdings_date:
        return {**result, "status": "requested_holdings_date_unavailable"}, None
    columns = [
        fields[key]["value"] for key in ("assetClass", "isin", "cusip", "ticker", "unitsHeld")
    ]
    if any(not isinstance(column, list) for column in columns) or not columns[0]:
        raise ValueError("Issuer holdings columns are empty or malformed")
    counts, identifiers = Counter(), Counter()
    for asset, isin, _, _, _ in zip(*columns, strict=True):
        if not isinstance(asset, str) or not asset:
            raise ValueError("Issuer holdings row lacks an asset class")
        counts[asset] += 1
        if asset == "Equity" and isinstance(isin, str) and ISIN.fullmatch(isin):
            identifiers[isin] += 1
    if not counts["Equity"]:
        raise ValueError("Issuer holdings contain no equity rows")
    return {
        **result,
        "status": "exact_holdings_date",
        "rows_by_asset_class": dict(counts),
        "equity_rows_without_isin": counts["Equity"] - identifiers.total(),
        "equity_rows_with_duplicate_isin": sum(n for n in identifiers.values() if n > 1),
    }, identifiers


def compare(before, after):
    if before is None or after is None:
        return {"status": "awaiting_exact_dated_holdings"}
    ambiguous = {isin for isin, count in (before | after).items() if count > 1}
    return {
        "status": "compared_disclosed_equity_isins",
        "common_isins": len((before.keys() & after.keys()) - ambiguous),
        "only_in_earlier_holdings": len((before.keys() - after.keys()) - ambiguous),
        "only_in_later_holdings": len((after.keys() - before.keys()) - ambiguous),
        "duplicate_isins_excluded": len(ambiguous),
    }


def path_for(root, session):
    return checked(root / ARCHIVE / f"{session}.json")


def audit(root, as_of):
    results, identifiers = {}, {}
    for session in DATES:
        timing = plan(session)
        opening = stamp(timing["receipt_due_utc"])
        try:
            stored = read_timed_report(path_for(root, session), as_of)
            if stored is None:
                details = {"status": "pending" if as_of < opening else "missing_receipt"}
            else:
                raw, available = stored
                record = json.loads(raw)
                started = stamp(record["source"]["requested_at_utc"])
                if record["timing"] != timing or not (
                    stamp(timing["launch_at_utc"])
                    <= started
                    < stamp(timing["request_end_exclusive_utc"])
                ):
                    raise ValueError("Request disagrees with the IWM observation window")
                requested_date = date.fromisoformat(timing["requested_holdings_date_et"])
                source, ids = inspect_source(record["source"], requested_date, available)
                details = {
                    **source,
                    "available_at_utc": available.isoformat(),
                    "receipt_sha256": sha256(raw).hexdigest(),
                }
                if available < opening:
                    identifiers[session] = ids
                else:
                    details["status"] = "publication_at_or_after_open"
        except READ_ERRORS as error:
            details = {"status": "unverifiable", "reason": str(error)}
        results[str(session)] = {**timing, **details}
    pairs = {
        label: {
            "opening_sessions_et": [str(before), str(after)],
            **compare(identifiers.get(before), identifiers.get(after)),
        }
        for label, (before, after) in PAIRS.items()
    }
    return {"as_of_utc": as_of.isoformat(), "slots": results, "comparisons": pairs}


def capture(root):
    now = now_utc()
    session = now.astimezone(ET).date()
    if session not in DATES:
        return {"status": "outside_capture_window"}
    timing = plan(session)
    if not stamp(timing["launch_at_utc"]) <= now < stamp(timing["request_end_exclusive_utc"]):
        return {"status": "outside_capture_window"}
    path = path_for(root, session)
    if read_timed_report(path, now) is None:
        record = (
            json.loads(path.read_bytes())
            if path.exists()
            else {"timing": timing, "source": request(timing["source_url"], headers=HEADERS)}
        )
        publish_timed_report(path, record)
    return audit(root, now_utc())["slots"][str(session)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("plan", "run-due", "status"))
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--as-of", type=stamp)
    args = parser.parse_args()
    now = now_utc()
    if args.as_of is not None and (args.mode != "status" or args.as_of > now):
        parser.error("--as-of requires status and a current or earlier clock")
    try:
        root = _check(args.root, collection=True)
        if args.mode == "plan":
            result = [plan(day) for day in DATES]
        elif args.mode == "status":
            result = audit(root, args.as_of or now)
        else:
            result = capture(root)
    except READ_ERRORS as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
