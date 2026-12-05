"""Identify and validate New York Fed morning standing repo results."""

import json
from datetime import UTC, date, datetime, time
from pathlib import Path
from zoneinfo import ZoneInfo

API = "https://markets.newyorkfed.org/api/rp/results/search.json"
ARCHIVE = Path("data/quarantine/opening-standing-repo-v1")
EASTERN = ZoneInfo("America/New_York")
MORNING_START = date(2025, 6, 26)
FULL_ALLOTMENT_START = date(2025, 12, 11)
NOMINAL_START = time(8, 15)
MORNING_CLOSE = time(8, 30)
COLLATERAL = {"Treasury", "Agency", "Mortgage-Backed"}


def search_params(start, end):
    return {"startDate": start.isoformat(), "endDate": end.isoformat(), "operationTypes": "Repo"}


def morning_result(row, day):
    opened = time.fromisoformat(row["releaseTime"])
    method = "Full Allotment" if day >= FULL_ALLOTMENT_START else "Multiple Price"
    if (
        not row["operationId"]
        or row["auctionStatus"] != "Results"
        or row["operationMethod"] != method
        or row["settlementType"] != "Same Day"
        or date.fromisoformat(row["settlementDate"]) != day
        or date.fromisoformat(row["maturityDate"]) <= day
    ):
        raise ValueError(f"Unexpected standing repo result identity on {day}")
    if method == "Multiple Price" and row["operationLimit"] != 500_000_000_000:
        raise ValueError(f"Unexpected aggregate morning repo cap on {day}")
    if method == "Full Allotment" and row.get("operationLimit") is not None:
        raise ValueError(f"Unexpected aggregate limit for full allotment on {day}")
    updated = datetime.fromisoformat(row["lastUpdated"])
    closed_at = datetime.combine(day, MORNING_CLOSE, EASTERN).astimezone(UTC)
    if updated.tzinfo is not None:
        raise ValueError("Unexpected explicit zone in standing repo archive timestamp")
    updated_at = updated.replace(tzinfo=EASTERN).astimezone(UTC)
    if updated_at < closed_at:
        raise ValueError(f"Standing repo result timestamp precedes the operation close on {day}")

    by_collateral = {}
    for detail in row["details"]:
        security = detail["securityType"]
        submitted, accepted = detail["amtSubmitted"], detail["amtAccepted"]
        if (
            security not in COLLATERAL
            or security in by_collateral
            or type(submitted) is not int
            or type(accepted) is not int
            or not 0 <= accepted <= submitted
        ):
            raise ValueError(f"Unexpected standing repo collateral amounts on {day}")
        by_collateral[security] = {"submitted_usd": submitted, "accepted_usd": accepted}
    if by_collateral.keys() != COLLATERAL:
        raise ValueError(f"Incomplete standing repo collateral breakdown on {day}")
    totals = {
        field: sum(record[field] for record in by_collateral.values())
        for field in ("submitted_usd", "accepted_usd")
    }
    if (
        type(row["totalAmtSubmitted"]) is not int
        or type(row["totalAmtAccepted"]) is not int
        or row["totalAmtSubmitted"] != totals["submitted_usd"]
        or row["totalAmtAccepted"] != totals["accepted_usd"]
        or (method == "Full Allotment" and totals["accepted_usd"] != totals["submitted_usd"])
    ):
        raise ValueError(f"Standing repo award totals disagree on {day}")
    return {
        "operation_id": row["operationId"],
        "operation_method": method,
        "operation_open_et": opened.isoformat(timespec="minutes"),
        "operation_close_at_utc": closed_at.isoformat(),
        "archive_last_updated_et_as_reported": row["lastUpdated"],
        "archive_last_updated_at_utc_assuming_eastern": updated_at.isoformat(),
        **totals,
        "collateral": by_collateral,
    }


def morning_results(body, start, end):
    results = {}
    operation_ids = set()
    for row in json.loads(body)["repo"]["operations"]:
        day = date.fromisoformat(row["operationDate"])
        if not start <= day <= end:
            raise ValueError(f"Standing repo search returned an out-of-range operation on {day}")
        if (
            day < MORNING_START
            or row["operationType"] != "Repo"
            or row["term"] != "Overnight"
            or time.fromisoformat(row["closeTime"]) != MORNING_CLOSE
            or "small value exercise" in row["note"].casefold()
        ):
            continue
        if not time(8) <= time.fromisoformat(row["releaseTime"]) < MORNING_CLOSE:
            raise ValueError(f"Unexpected morning standing repo window on {day}")
        result = morning_result(row, day)
        if day in results or result["operation_id"] in operation_ids:
            raise ValueError(f"Duplicate morning standing repo result on {day}")
        results[day] = result
        operation_ids.add(result["operation_id"])
    return results
