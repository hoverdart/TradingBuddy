"""Verify matching editions of the EIA natural gas storage report from HTTP receipts."""

import argparse
import csv
import json
import re
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from io import StringIO
from pathlib import Path
from time import sleep

from audit_eia_crude_inventory import EASTERN, HEADING_DATE, long_date
from observe_eia_crude_inventory import endpoint, redirect_endpoint, request_file
from opening_receipt_publication import checked
from public_http_receipt import now_utc, stamp, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

PRODUCT = "ngs"
FILES = ("wngsr.csv", "wngsr.json")
SERIES = "png.nw2_epg0_swo_r48_bcf.w"
RELEASE_HEADING = re.compile(
    rf"Released: ({HEADING_DATE}) at (\d{{1,2}}:\d{{2}} [ap]\.m\.) "
    rf"\(eastern time\) for the Week Ending ({HEADING_DATE})"
)


def read_csv(body, release, week):
    rows = list(csv.reader(StringIO(body.decode("utf-8-sig"))))
    heading = RELEASE_HEADING.fullmatch(rows[2][0])
    if (
        rows[0] != ["Energy Information Administration"]
        or rows[1] != ["Working Gas in Underground Storage, Lower 48"]
        or rows[4][:2] != ["Region", "Stocks in billion (Bcf)"]
        or heading is None
    ):
        raise ValueError("Unexpected EIA natural gas CSV heading or units")
    release_day, release_clock, week_ending = heading.groups()
    if (long_date(release_day), long_date(week_ending)) != (release, week):
        raise ValueError("EIA natural gas CSV is for a different edition")
    current, prior, net, flow = (1, 4, 7, 10)
    if [rows[6][index] for index in (current, prior, net, flow)] != [
        week.strftime("%d-%b-%y"),
        (week - timedelta(days=7)).strftime("%d-%b-%y"),
        "net change (Bcf)",
        "implied flow (Bcf)",
    ]:
        raise ValueError("Unexpected EIA natural gas CSV columns")
    (total,) = [row for row in rows[7:] if row and row[0] == "Total"]
    figures = tuple(int(total[index].replace(",", "")) for index in (current, prior, net, flow))
    time = datetime.strptime(release_clock.replace(".", "").upper(), "%I:%M %p").time()
    label = datetime.combine(release, time, EASTERN).astimezone(UTC)
    return figures, label


def read_json(body, release, week):
    doc = json.loads(body)
    prior = week - timedelta(days=7)
    if (
        doc["release_name"] != "Weekly Natural Gas Storage Report"
        or datetime.strptime(doc["release_date"], "%Y-%b-%d %H:%M:%S").date() != release
        or date.fromisoformat(doc["current_week"]) != week
        or date.fromisoformat(doc["week_ago"]) != prior
    ):
        raise ValueError("EIA natural gas JSON is for a different edition")
    (national,) = [row for row in doc["series"] if row["series_id"] == SERIES]
    if national["units"] != "billion cubic feet" or national["name"] != "total lower 48 states":
        raise ValueError("Unexpected EIA natural gas JSON scope or units")
    data = national["data"]
    levels = dict(data)
    if len(levels) != len(data):
        raise ValueError("EIA natural gas JSON repeats a stock date")
    calculated = national["calculated"]
    figures = (
        levels[week.isoformat()],
        levels[prior.isoformat()],
        calculated["net_change"],
        calculated["implied_flow"],
    )
    if any(type(value) is not int for value in figures) or min(figures[:2]) <= 0:
        raise ValueError("Invalid EIA natural gas JSON figures")
    flags = {
        key: calculated[key]
        for key in (
            "revision_flag_net_change",
            "reclassification_flag_net_change",
            "revision_flag_implied_flow",
            "reclassification_flag_implied_flow",
        )
    }
    if any(flag not in ("true", "false") for flag in flags.values()):
        raise ValueError("Unknown EIA natural gas JSON change or flow flag")
    return figures, {key: value == "true" for key, value in flags.items()}


def audit(archive, release, week, *, as_of=None):
    report = {
        "scope": "eia_natural_gas_storage_source_receipts_v1",
        "release_date_et": release.isoformat(),
        "week_ending": week.isoformat(),
    }
    cutoff = as_of or now_utc()
    records = [checked(archive / f"{name}.receipt.json").read_bytes() for name in FILES]
    sources, bodies, receipts = {}, [], []
    for name, raw in zip(FILES, records, strict=True):
        record = json.loads(raw)
        url = endpoint(name, product=PRODUCT)
        body, received = verify_response(record, url, cutoff)
        if body is None:
            return {**report, "status": "receipts_pending_at_cutoff"}
        if (
            record["error"] is not None
            or record["http_status"] != 200
            or record["redirect_endpoint"] not in (None, redirect_endpoint(name, product=PRODUCT))
        ):
            raise ValueError(f"EIA source request failed for {name}")
        sources[name] = {
            "url": url,
            "body_sha256": record["body_sha256"],
            "receipt_sha256": sha256(raw).hexdigest(),
            "received_at_utc": received.isoformat(),
            "last_modified_header": record["headers"].get("Last-Modified"),
        }
        receipts.append(received)
        bodies.append(body)

    csv_figures, label = read_csv(bodies[0], release, week)
    json_figures, flags = read_json(bodies[1], release, week)
    if csv_figures != json_figures:
        raise ValueError("EIA natural gas CSV and JSON disagree")
    received = max(receipts)
    if min(receipts) < label:
        raise ValueError("EIA natural gas receipt precedes the publisher's release label")
    return {
        **report,
        "status": "verified",
        "publisher_label_at_utc": label.isoformat(),
        "publisher_actual_publication_at_utc": None,
        "sources_complete_at_utc": received.isoformat(),
        "current_stocks_bcf": json_figures[0],
        "prior_stocks_bcf": json_figures[1],
        "published_net_change_bcf": json_figures[2],
        "published_implied_flow_bcf": json_figures[3],
        "flags": flags,
        "sources": sources,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--release-date", type=date.fromisoformat, required=True)
    parser.add_argument("--week-ending", type=date.fromisoformat, required=True)
    parser.add_argument("--as-of", type=stamp)
    parser.add_argument("--fetch", action="store_true", help="Capture once into a new directory.")
    args = parser.parse_args()
    try:
        archive = _check(args.archive, collection=True)
        if args.fetch:
            archive.mkdir(mode=0o700)
            for index, name in enumerate(FILES):
                if index:
                    sleep(2)
                publish(
                    checked(archive / f"{name}.receipt.json"), request_file(name, product=PRODUCT)
                )
        report = audit(archive, args.release_date, args.week_ending, as_of=args.as_of)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, IndexError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
