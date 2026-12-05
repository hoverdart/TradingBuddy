"""Inspect the public Cboe Main channel samples for close-clock evidence."""

import argparse
import csv
import json
from datetime import date, datetime, time
from decimal import Decimal, InvalidOperation
from io import BytesIO, TextIOWrapper
from pathlib import Path, PurePosixPath
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo

from audit_spy_vix_inputs import ARCHIVE as BASELINE_ARCHIVE
from audit_spy_vix_inputs import CBOE, archived_response, cboe_closes
from probe_sector_quote_clock import checked_path

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/cboe-vix-tick-source-v1")
TICKS = "https://datashop.cboe.com/download/sample/257"
END_OF_DAY = "https://datashop.cboe.com/download/sample/255"
SAMPLE_DAY = date(2024, 9, 3)
EASTERN = ZoneInfo("America/New_York")
TICK_COLUMNS = ("symbol", "datetime", "price", "total_option_volume")
SUMMARY_COLUMNS = ("symbol", "date", "open", "high", "low", "close", "total_option_volume")


def vix_rows(body, name, fields, *, symbol="VIX"):
    with ZipFile(BytesIO(body)) as archive:
        members = [member for member in archive.infolist() if not member.is_dir()]
        if len(members) != 1 or PurePosixPath(members[0].filename).name != name:
            raise ValueError("Expected one CSV member for the declared Cboe sample date")
        with TextIOWrapper(archive.open(members[0]), encoding="utf-8-sig", newline="") as stream:
            rows = csv.DictReader(stream)
            if tuple(rows.fieldnames or ()) != fields:
                raise ValueError("Unexpected Cboe Main channel CSV columns")
            return [row for row in rows if row["symbol"] == symbol]


def positive(value):
    number = Decimal(value)
    if not number.is_finite() or number <= 0:
        raise ValueError("Cboe VIX values must be finite and positive")
    return number


def sample_evidence(ticks, summary, reference):
    suffix = SAMPLE_DAY.strftime("%Y%m%d")
    tick_rows = vix_rows(ticks, f"main_tick_{suffix}.csv", TICK_COLUMNS)
    summary_rows = vix_rows(summary, f"main_eod_{suffix}.csv", SUMMARY_COLUMNS)
    if not tick_rows or len(summary_rows) != 1 or summary_rows[0]["date"] != SAMPLE_DAY.isoformat():
        raise ValueError("Missing VIX evidence for the Cboe sample date")
    observed = []
    offsets = set()
    for row in tick_rows:
        stamped = datetime.fromisoformat(row["datetime"])
        instant = utc(stamped)
        if instant.astimezone(EASTERN).date() != SAMPLE_DAY:
            raise ValueError("VIX tick is outside the sample session date")
        if observed and instant < observed[-1][0]:
            raise ValueError("VIX sample ticks are out of dissemination-time order")
        observed.append((instant, positive(row["price"])))
        offsets.add(stamped.strftime("%z"))
    close = positive(summary_rows[0]["close"])
    # The sample postdates Cboe's documented September 2021 move to 16:16 ET.
    dissemination_end = datetime.combine(SAMPLE_DAY, time(16, 16), tzinfo=EASTERN)
    return {
        "sample_session_et": SAMPLE_DAY.isoformat(),
        "tick_rows": len(observed),
        "serialized_tick_offsets": sorted(offsets),
        "first_dissemination_utc": observed[0][0].isoformat(),
        "last_dissemination_utc": observed[-1][0].isoformat(),
        "sample_reaches_reported_dissemination_end": observed[-1][0] >= dissemination_end,
        "summary_close_matches_public_history": close == reference,
        "last_sample_tick_matches_summary_close": observed[-1][1] == close,
        "historical_local_receipt": "unobserved",
    }


def audit(root, *, fetch=False):
    root = _check(root, collection=True)
    hashes = {}

    def response(directory, name, url, *, fetch=False):
        path = checked_path(root / directory / f"{name}.json")
        body, hashes[name] = archived_response(path, url, {}, fetch=fetch, source="Cboe")
        return body

    ticks = response(ARCHIVE, "main-ticks-sample", TICKS, fetch=fetch)
    summary = response(ARCHIVE, "main-summary-sample", END_OF_DAY, fetch=fetch)
    baseline = response(BASELINE_ARCHIVE, "cboe", CBOE)
    closes = cboe_closes(baseline, SAMPLE_DAY, SAMPLE_DAY)
    return {
        "scope": "cboe_main_channel_public_samples",
        **sample_evidence(ticks, summary, closes[SAMPLE_DAY]),
        "source_hashes": hashes,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--fetch", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        report = audit(root, fetch=args.fetch)
        publish(checked_path(root / ARCHIVE / "coverage.json"), report)
        print(json.dumps(report, indent=2))
    except (BadZipFile, InvalidOperation, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
