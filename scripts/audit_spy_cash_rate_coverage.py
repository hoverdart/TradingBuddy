"""Check archival EFFR availability on the SPY monthly coverage dates."""

import argparse
import base64
import csv
import json
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import StringIO
from pathlib import Path

import requests
from audit_sector_monthly_coverage import monthly_clocks
from probe_sector_quote_clock import checked_path

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/spy-cash-rate-coverage-v1")
NY_FED = "https://markets.newyorkfed.org/api/rates/unsecured/effr/search.json"
ALFRED = "https://alfred.stlouisfed.org/graph/alfredgraph.csv"
OBSERVATION_LOOKBACK = timedelta(days=14)


def archived_response(path, url, params, *, fetch):
    if not path.exists():
        if not fetch:
            raise ValueError(f"Missing {path.name}. Use --fetch to archive EFFR sources.")
        response = requests.get(url, params=params, timeout=20, allow_redirects=False)
        if response.status_code != 200:
            raise ValueError(f"HTTP {response.status_code} from the EFFR source")
        publish(
            path,
            {
                "url": url,
                "params": params,
                "retrieved_at_utc": datetime.now(UTC).isoformat(),
                "sha256": sha256(response.content).hexdigest(),
                "body": base64.b64encode(response.content).decode("ascii"),
            },
        )
    raw = path.read_bytes()
    record = json.loads(raw)
    body = base64.b64decode(record["body"], validate=True)
    if (
        record["url"] != url
        or record["params"] != params
        or record["sha256"] != sha256(body).hexdigest()
    ):
        raise ValueError(f"Changed EFFR response or request in {path.name}")
    return body, sha256(raw).hexdigest()


def vintage_rows(body, *, vintage, start, end):
    reader = csv.reader(StringIO(body.decode("utf-8-sig")))
    if next(reader, None) != ["observation_date", f"EFFR_{vintage:%Y%m%d}"]:
        raise ValueError(f"Wrong ALFRED series or vintage on {vintage}")
    values, seen = {}, set()
    for day, value in reader:
        effective = date.fromisoformat(day)
        if not start <= effective <= end or effective in seen:
            raise ValueError(f"Unexpected or duplicate ALFRED observation on {day}")
        seen.add(effective)
        if value in ("", "."):
            continue
        rate = Decimal(value)
        if effective >= vintage or not rate.is_finite():
            raise ValueError(f"Invalid ALFRED observation on {day} for vintage {vintage}")
        values[effective] = rate
    return values


def current_rows(body, start, end):
    rates = {}
    for row in json.loads(body, parse_float=Decimal)["refRates"]:
        effective = date.fromisoformat(row["effectiveDate"])
        rate = Decimal(str(row["percentRate"]))
        if (
            row["type"] != "EFFR"
            or effective in rates
            or not start <= effective <= end
            or not rate.is_finite()
        ):
            raise ValueError(f"Invalid or duplicate New York Fed EFFR record on {effective}")
        rates[effective] = (rate, row["revisionIndicator"])
    if not rates:
        raise ValueError("New York Fed returned no EFFR records")
    return rates


def coverage_for_date(prior, same_day, current, earlier_date, decision):
    evidence = {}
    for label, data in (("prior_calendar_date", prior), ("decision_calendar_date", same_day)):
        latest = max(data, default=None)
        current_value = current.get(latest)
        evidence[label] = {
            "vintage_date": (
                earlier_date if label == "prior_calendar_date" else decision
            ).isoformat(),
            "latest_effective_date": latest.isoformat() if latest else None,
            "calendar_days_to_decision": (decision - latest).days if latest else None,
            "latest_agrees_with_current_ny_fed": current_value[0] == data[latest]
            if current_value
            else None,
        }
    evidence["changed_shared_effective_dates"] = sorted(
        day.isoformat() for day in prior.keys() & same_day.keys() if prior[day] != same_day[day]
    )
    evidence["additional_same_day_effective_dates"] = sorted(
        day.isoformat() for day in same_day.keys() - prior.keys()
    )
    return evidence


def audit(root, *, fetch=False):
    root = checked_path(_check(root, collection=True) / ARCHIVE)
    clocks = monthly_clocks()
    decisions = [date.fromisoformat(day) for day in clocks]
    start, end = decisions[0] - OBSERVATION_LOOKBACK, decisions[-1]
    sources, checks = {}, {}

    def response(name, url, params):
        path = checked_path(root / f"{name}.json")
        body, sources[name] = archived_response(path, url, params, fetch=fetch)
        return body

    current = current_rows(
        response(
            "ny-fed",
            NY_FED,
            {"startDate": start.isoformat(), "endDate": end.isoformat(), "type": "rate"},
        ),
        start,
        end,
    )
    for decision in decisions:
        previous = decision - timedelta(days=1)
        lower = decision - OBSERVATION_LOOKBACK
        vintages = []
        for vintage in (previous, decision):
            params = {
                "id": "EFFR",
                "cosd": lower.isoformat(),
                "coed": decision.isoformat(),
                "vintage_date": vintage.isoformat(),
            }
            payload = response(f"alfred-{vintage}", ALFRED, params)
            vintages.append(vintage_rows(payload, vintage=vintage, start=lower, end=decision))
        evidence = coverage_for_date(*vintages, current, previous, decision)
        key = decision.isoformat()
        checks[key] = {"opening_mark_utc": clocks[key][0].isoformat(), **evidence}

    return {
        "scope": "effr_benchmark_input_coverage_only",
        "publication_time_resolution": "calendar_date_only",
        "ny_fed_effective_dates": len(current),
        "ny_fed_marked_revision_dates": sorted(
            day.isoformat() for day, (_, flag) in current.items() if flag
        ),
        "decisions": checks,
        "source_hashes": sources,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument(
        "--fetch", action="store_true", help="Retrieve missing NY Fed and ALFRED archives"
    )
    args = parser.parse_args()
    try:
        report = audit(args.root, fetch=args.fetch)
        destination = checked_path(_check(args.root, collection=True) / ARCHIVE / "coverage.json")
        publish(destination, report)
        print(json.dumps(report, indent=2))
    except (
        InvalidOperation,
        KeyError,
        OSError,
        TypeError,
        ValueError,
        requests.RequestException,
    ) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
