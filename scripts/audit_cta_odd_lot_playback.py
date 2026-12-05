"""Audit CTA's public CQS playback fixtures and report wire checksum discrepancies."""

import argparse
import json
from collections import Counter
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from struct import Struct

from audit_odd_lot_quote_fields import ARCHIVE
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request, verify_response

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

DIRECTORY = "https://ftp.nyse.com/cta_playback_test_data/cqs/"
FIXTURES = {"cqs_playback_test": 1188, "cqs_playback_test_odd_lot": 1181}
BLOCK_HEADER = Struct(">BHccIBIIH")
MESSAGE_HEADER = Struct(">HcccIIBIq")
ODD_LOT_HEADER = Struct(">11sccBB")
ODD_LOT_SIDE = Struct(">cQB")


def messages(payload, count, sequence, *, allow_padding=False):
    wire = BytesIO(payload)
    for offset in range(count):
        header = wire.read(MESSAGE_HEADER.size)
        if len(header) != MESSAGE_HEADER.size:
            raise ValueError("Incomplete CQS message header")
        length, category, kind, participant, _, nanoseconds, *_ = MESSAGE_HEADER.unpack(header)
        remaining = length - MESSAGE_HEADER.size
        if remaining < 0 or nanoseconds >= 1_000_000_000:
            raise ValueError("Invalid CQS message header")
        body = wire.read(remaining)
        if len(body) != remaining:
            raise ValueError("Incomplete CQS message body")
        yield (category + kind).decode("ascii"), participant, sequence + offset, body
    tail = wire.read()
    if tail and not (allow_padding and tail == b"\x00" and len(payload) % 2 == 0):
        raise ValueError("CQS message count leaves unread block bytes")


def self_reported_odd_lot(body, participant):
    expected = ODD_LOT_HEADER.size + 2 * ODD_LOT_SIDE.size
    if len(body) != expected:
        raise ValueError("Unexpected length for the playback odd-lot quote")
    symbol, indicator, clear, bids, offers = ODD_LOT_HEADER.unpack_from(body)
    if (indicator, clear, bids, offers) != (b"F", b" ", 1, 1):
        raise ValueError("Expected the playback quote to supply both best odd-lot sides")
    result = {"symbol": symbol.decode("ascii").rstrip(), "bolo_indicator": "F"}
    for index, side in enumerate(("bid", "offer")):
        offset = ODD_LOT_HEADER.size + index * ODD_LOT_SIDE.size
        venue, price, size = ODD_LOT_SIDE.unpack_from(body, offset)
        if venue != participant or not price or not size:
            raise ValueError("Invalid self-reported playback odd-lot side")
        result[side] = {
            "participant": venue.decode("ascii"),
            "price_usd": format(Decimal(price).scaleb(-6).normalize(), "f"),
            "shares": size,
        }
    return result


def inspect_fixture(body):
    wire = BytesIO(body)
    counts = Counter()
    mismatches = []
    full_odd_lot_quotes = []
    round_lot_clears = []
    blocks = 0
    while header := wire.read(BLOCK_HEADER.size):
        if len(header) != BLOCK_HEADER.size:
            raise ValueError("Incomplete CQS block header")
        version, length, feed, transmission, sequence, count, _, nanos, stored = (
            BLOCK_HEADER.unpack(header)
        )
        remaining = length - BLOCK_HEADER.size
        if (
            version != 2
            or feed not in (b"Q", b"T")
            or transmission != b"O"
            or remaining < MESSAGE_HEADER.size
            or not count
            or nanos >= 1_000_000_000
        ):
            raise ValueError("Unexpected CQS playback block header")
        payload = wire.read(remaining)
        if len(payload) != remaining:
            raise ValueError("Incomplete CQS block payload")
        blocks += 1
        computed = (sum(header[:-2]) + sum(payload)) & 0xFFFF
        kinds = []
        for kind, participant, message_sequence, content in messages(payload, count, sequence):
            kinds.append(kind)
            counts[kind] += 1
            if kind == "QM":
                full_odd_lot_quotes.append(
                    {
                        "message_sequence": message_sequence,
                        **self_reported_odd_lot(content, participant),
                    }
                )
            elif kind == "QK":
                if len(content) != 63 or content[58:] != b"OL \x00\x00":
                    raise ValueError("Expected a playback QK with both BOLO sides absent")
                round_lot_clears.append(
                    {"symbol": content[:11].decode("ascii").rstrip(), "sequence": message_sequence}
                )
        if stored != computed:
            mismatches.append(
                {
                    "block_sequence": sequence,
                    "message_types": kinds,
                    "stored_checksum": stored,
                    "computed_checksum": computed,
                }
            )
    if not blocks:
        raise ValueError("Empty CQS playback fixture")
    return {
        "blocks": blocks,
        "message_types": dict(counts),
        "checksum_mismatches": mismatches,
        "round_lot_messages_without_bolo": round_lot_clears,
        "quotes_with_both_odd_lot_sides": full_odd_lot_quotes,
    }


def audit(root, *, fetch):
    fixtures = {}
    for name, size in FIXTURES.items():
        url = DIRECTORY + name
        path = checked_path(root / ARCHIVE / f"{name}.http.json")
        fetched = fetch and not path.is_file()
        receipt = request(url) if fetched else json.loads(path.read_bytes())
        body, received = verify_response(receipt, url, now_utc())
        if receipt["http_status"] != 200 or body is None or len(body) != size:
            raise ValueError(f"Unexpected public CTA playback response for {name}")
        result = inspect_fixture(body)
        if fetched:
            publish(path, receipt)
        fixtures[name] = {
            "url": url,
            "archive_available_at_utc": received.isoformat(),
            "wire_sha256": sha256(body).hexdigest(),
            "receipt_sha256": sha256(path.read_bytes()).hexdigest(),
            **result,
        }
    return {"scope": "public_cta_playback_fixtures", "fixtures": fixtures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        root = _check(args.root, collection=True)
        if not root.is_dir():
            raise ValueError("Expected an existing private quote archive")
        report = audit(root, fetch=args.fetch)
        if args.retain:
            publish(checked_path(root / ARCHIVE / "2026-12-04-cta-odd-lot-playback.json"), report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
