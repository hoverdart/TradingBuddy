"""Read only the header and latest rows of the Chicago Fed's live NFCI CSV."""

import csv
import re
from datetime import datetime
from decimal import Decimal

from public_http_receipt import request_byte_range, request_prefix, verify_response

CHICAGO_CSV = "https://api.data.chicagofed.org/NFCI/nfci-data-series-csv.csv"
PREFIX_BYTES = 128
SUFFIX_BYTES = 256
PREFIX = f"bytes=0-{PREFIX_BYTES - 1}"
SUFFIX = f"bytes=-{SUFFIX_BYTES}"
FIELDS = ["Friday_of_Week", "NFCI", "ANFCI", "Risk", "Credit", "Leverage", "Nonfinancial_Leverage"]


def strong_etag(receipt):
    value = receipt["headers"].get("ETag", "")
    if not re.fullmatch(r'"[^"\r\n]+"', value):
        raise ValueError("Chicago Fed CSV range does not have a strong ETag")
    return value


def publisher_responses():
    prefix = request_prefix(CHICAGO_CSV, prefix_bytes=PREFIX_BYTES)
    suffix = request_byte_range(
        CHICAGO_CSV, byte_range=SUFFIX, limit=SUFFIX_BYTES, etag=strong_etag(prefix)
    )
    return {"prefix": prefix, "suffix": suffix}


def publisher_rows(prefix, suffix, available, start, end):
    beginning, _ = verify_response(prefix, CHICAGO_CSV, available)
    ending, _ = verify_response(suffix, CHICAGO_CSV, available)
    location = re.fullmatch(
        rf"bytes 0-{PREFIX_BYTES - 1}/(\d+)", prefix["headers"].get("Content-Range", "")
    )
    length = int(location[1]) if location else 0
    if (
        beginning is None
        or ending is None
        or prefix["http_status"] != 206
        or suffix["http_status"] != 206
        or prefix["range_requested"] != PREFIX
        or suffix["range_requested"] != SUFFIX
        or len(beginning) != PREFIX_BYTES
        or len(ending) != SUFFIX_BYTES
        or length <= PREFIX_BYTES + SUFFIX_BYTES
        or suffix["headers"].get("Content-Range")
        != f"bytes {length - SUFFIX_BYTES}-{length - 1}/{length}"
        or strong_etag(prefix) != strong_etag(suffix)
    ):
        raise ValueError("Chicago Fed CSV ranges do not describe one complete object version")

    header = beginning.split(b"\n", 1)
    if len(header) != 2 or next(csv.reader([header[0].decode("utf-8-sig").rstrip("\r")])) != FIELDS:
        raise ValueError("Unexpected Chicago Fed NFCI CSV header")
    # The first suffix line can begin in the middle of a row.
    body = ending.decode("ascii").splitlines()[1:]
    values = {}
    previous = None
    for row in csv.DictReader(body, fieldnames=FIELDS):
        if None in row or None in row.values():
            raise ValueError("Malformed Chicago Fed NFCI CSV tail row")
        day = datetime.strptime(row["Friday_of_Week"], "%m/%d/%Y").date()
        if day.weekday() != 4 or day > end or (previous is not None and day <= previous):
            raise ValueError("Unexpected or unordered Friday in Chicago Fed NFCI CSV tail")
        previous = day
        if day >= start and row["Risk"].strip():
            level = Decimal(row["Risk"])
            if not level.is_finite():
                raise ValueError("Chicago Fed risk subindex value is not finite")
            values[day] = level
    return values
