"""Audit published storage norms and gas-weighted heating weather from saved HTTP receipts."""

import argparse
import json
from datetime import date, datetime, timedelta
from hashlib import sha256
from io import BytesIO
from pathlib import Path

import pandas as pd
from observe_eia_crude_inventory import endpoint, redirect_endpoint, request_file
from opening_receipt_publication import checked
from public_http_receipt import now_utc, request, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

NOAA = "https://ftp.cpc.ncep.noaa.gov/htdocs/degree_days/weighted/daily_data/"
NOAA_FILE = "UtilityGas.Heating.txt"
WORKBOOK = "ngsstats.xls"
PRODUCT = "ngs"
WORKBOOK_LABEL = "eia-five-year-workbook"
NORMAL_LABEL = "noaa-normal"


def weekdays(week):
    if week.weekday() != 4:
        raise ValueError("An EIA storage reference week must end on Friday")
    return tuple(week - timedelta(days=offset) for offset in range(6, -1, -1))


def heating_days(body, *, year=None):
    product, regions, weights, header, *rows = body.decode("utf-8-sig").splitlines()
    if (
        product != "Product: Daily Heating Degree Days"
        or regions
        not in ("Regions: CPC::Regions::CensusDivisions", "Regions: Regions::CensusDivisions")
        or weights != "Weights: Utility Gas"
    ):
        raise ValueError("Unexpected NOAA heating-degree product or weights")
    field, *labels = header.split("|")
    width = 8 if year else 4
    if field != "Region" or any(
        len(label) != width or not label.isascii() or not label.isdecimal() for label in labels
    ):
        raise ValueError("Invalid NOAA columns or repeated dates")
    dates = tuple(
        datetime.strptime(label if year else f"2000{label}", "%Y%m%d").date() for label in labels
    )
    if len(set(dates)) != len(dates) or any(day.year != (year or 2000) for day in dates):
        raise ValueError("NOAA observations repeat dates or disagree with the requested year")
    (row,) = [line for line in rows if line.startswith("CONUS|")]
    values = [int(value) for value in row.split("|")[1:]]
    if any(value < 0 for value in values):
        raise ValueError("NOAA CONUS series contains a missing or invalid daily value")
    keys = dates if year else tuple((day.month, day.day) for day in dates)
    return dict(zip(keys, values, strict=True))


def weather_week(days, observations, normals):
    missing_observed = [day.isoformat() for day in days if day not in observations]
    missing_normal = [day.isoformat() for day in days if (day.month, day.day) not in normals]
    if missing_observed or missing_normal:
        return {
            "status": "incomplete_week",
            "missing_observed_dates": missing_observed,
            "missing_normal_dates": missing_normal,
        }
    observed = sum(observations[day] for day in days)
    usual = sum(normals[day.month, day.day] for day in days)
    return {
        "status": "verified",
        "observed_heating_degree_days": observed,
        "normal_heating_degree_days": usual,
        "difference_from_normal_heating_degree_days": observed - usual,
    }


def storage_reference(body, week):
    year = week.year
    vintage = f"{year - 5}-{year - 1}"
    tab = f"ngsstats {year} ({vintage})"
    rows = pd.read_excel(
        BytesIO(body), sheet_name=tab, header=None, usecols=[0, 1, 8], engine="xlrd", dtype=object
    )
    if (
        rows.iat[1, 1] != f"5-Year Average ({vintage})"
        or rows.iat[2, 0] != "Report Date"
        or rows.iat[2, 2] != "Total Lower 48"
    ):
        raise ValueError("Unexpected EIA seasonal stock workbook columns or vintage")
    needed = (week - timedelta(days=7), week)
    levels = {}
    for label, _, value in rows.iloc[3:].itertuples(index=False, name=None):
        if isinstance(label, datetime) and label.date() in needed:
            day = label.date()
            if (
                day in levels
                or not isinstance(value, (int, float))
                or value <= 0
                or value != int(value)
            ):
                raise ValueError("EIA workbook has a duplicate or invalid seasonal stock level")
            levels[day] = int(value)
    if len(levels) != 2:
        return {"status": "missing_same_vintage_dates", "vintage": vintage}
    return {
        "status": "verified",
        "vintage": vintage,
        "prior_week_five_year_average_stocks_bcf": levels[needed[0]],
        "week_five_year_average_stocks_bcf": levels[week],
        "change_in_five_year_average_stocks_bcf": levels[week] - levels[needed[0]],
    }


def source_urls(days):
    return {
        WORKBOOK_LABEL: endpoint(WORKBOOK, product=PRODUCT),
        NORMAL_LABEL: f"{NOAA}climatology/1981-2010/{NOAA_FILE}",
        **{
            f"noaa-observed-{year}": f"{NOAA}{year}/{NOAA_FILE}"
            for year in sorted({day.year for day in days})
        },
    }


def capture(archive, urls):
    for label, url in urls.items():
        path = checked(archive / f"{label}.json")
        if not path.exists():
            response = (
                request_file(WORKBOOK, product=PRODUCT) if label == WORKBOOK_LABEL else request(url)
            )
            publish(path, response)


def receipt(archive, label, url, cutoff):
    raw = checked(archive / f"{label}.json").read_bytes()
    response = json.loads(raw)
    body, received = verify_response(response, url, cutoff)
    if body is None:
        return None, {"status": "not_received_by_cutoff"}
    if (
        response["http_status"] != 200
        or response["error"] is not None
        or (
            label == WORKBOOK_LABEL
            and response["redirect_endpoint"]
            not in (None, redirect_endpoint(WORKBOOK, product=PRODUCT))
        )
    ):
        raise ValueError(f"Invalid HTTP source receipt for {label}")
    return body, {
        "url": url,
        "received_at_utc": received.isoformat(),
        "body_sha256": response["body_sha256"],
        "receipt_sha256": sha256(raw).hexdigest(),
    }


def weather(archive, days, urls, cutoff):
    normal, reference = receipt(archive, NORMAL_LABEL, urls[NORMAL_LABEL], cutoff)
    observed, sources = {}, {"normal": reference}
    available = normal is not None
    for year in sorted({day.year for day in days}):
        label = f"noaa-observed-{year}"
        body, source = receipt(archive, label, urls[label], cutoff)
        sources[str(year)] = source
        if body is None:
            available = False
        else:
            observed.update(heating_days(body, year=year))
    result = (
        weather_week(days, observed, heating_days(normal))
        if available
        else {"status": "not_received_by_cutoff"}
    )
    return {**result, "normal_period": "1981-2010", "sources": sources}


def audit(archive, week, cutoff=None, *, fetch=False):
    days = weekdays(week)
    urls = source_urls(days)
    if fetch:
        capture(archive, urls)
    cutoff = cutoff or now_utc()
    body, source = receipt(archive, WORKBOOK_LABEL, urls[WORKBOOK_LABEL], cutoff)
    stocks = (
        storage_reference(body, week) if body is not None else {"status": "not_received_by_cutoff"}
    )
    return {
        "scope": "eia_natural_gas_seasonal_context_inputs_v1",
        "week_ending": week.isoformat(),
        "storage_normal": {**stocks, "source": source},
        "gas_weighted_heating_weather": weather(archive, days, urls, cutoff),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--week-ending", required=True, type=date.fromisoformat)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        archive = _check(args.archive, collection=True)
        report = audit(archive, args.week_ending, args.as_of, fetch=args.fetch)
    except (ImportError, IndexError, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
