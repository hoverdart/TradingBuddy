"""Check intact production CQS quote packets in a fixed public capture prefix."""

import argparse
import json
from collections import Counter, defaultdict
from decimal import Decimal
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from struct import Struct, unpack_from

import pandas as pd
import pyarrow as pa
from audit_cta_odd_lot_playback import BLOCK_HEADER, messages
from audit_odd_lot_quote_fields import ARCHIVE
from check_forward_coverage import DEFAULT_ROOT
from probe_sector_quote_clock import checked_path
from public_http_receipt import request_prefix, verify_prefix

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

URL = "https://sample-pcaps-dl.databento.com/cta/20260921/ny4-cta-cqs-a-20260921T133000.pcap.zst"
COMPRESSED_SIZE = 3_438_032_378
PREFIX_SIZE = 4 * 1024 * 1024
DECODE_LIMIT = 32 * 1024 * 1024
SESSION_DATE = "2026-09-21"
SYMBOLS = ("SPY", "XLF")
PCAP_HEADER = Struct("<IHHIIII")
PCAP_RECORD = Struct("<IIII")
ROUND_LOT_OFFER = Struct(">QI")
NATIONAL_SIDE = Struct(">ccQI4s")
ODD_LOT_SIDE = Struct(">cQB4s")
NS_PER_SECOND = 1_000_000_000


def decoded_prefix(compressed):
    chunks = bytearray()
    with pa.input_stream(pa.BufferReader(compressed), compression="zstd") as archive:
        try:
            while chunk := archive.read(8192):
                chunks.extend(chunk)
                if len(chunks) > DECODE_LIMIT:
                    raise ValueError("CQS capture prefix exceeds the decompression limit")
        except OSError as error:
            if str(error) != "Truncated compressed stream":
                raise
    return BytesIO(chunks)


def packets(wire):
    header = wire.read(PCAP_HEADER.size)
    if len(header) != PCAP_HEADER.size or PCAP_HEADER.unpack(header) != (
        0xA1B23C4D,
        2,
        4,
        0,
        0,
        262_144,
        1,
    ):
        raise ValueError("Expected the public sample's nanosecond Ethernet capture header")
    while record := wire.read(PCAP_RECORD.size):
        if len(record) != PCAP_RECORD.size:
            break
        seconds, nanos, captured, original = PCAP_RECORD.unpack(record)
        if not 46 <= captured == original <= 262_144 or nanos >= NS_PER_SECOND:
            raise ValueError("Invalid capture packet metadata")
        frame = wire.read(captured)
        if len(frame) != captured:
            break
        if (
            frame[12:14] != b"\x81\x00"
            or frame[16:18] != b"\x08\x00"
            or frame[18] != 0x45
            or frame[27] != 17
        ):
            raise ValueError("Unexpected capture packet envelope")
        ip_length = unpack_from(">H", frame, 20)[0]
        line, udp_length = unpack_from(">HH", frame, 40)
        if ip_length != udp_length + 20 or len(frame) != ip_length + 18:
            raise ValueError("Capture packet lengths disagree")
        yield seconds * NS_PER_SECOND + nanos, line, frame[46:]


def quote_details(body, participant):
    if len(body) < 63:
        raise ValueError("Truncated CQS round-lot quote")
    national, odd_lot, _, bids, offers = body[58:63]
    national, odd_lot = chr(national), chr(odd_lot)
    if national not in "GU" or odd_lot not in "BCFGJKNO":
        return None
    cursor = 63
    if national == "G":
        national_price, national_size = ROUND_LOT_OFFER.unpack_from(body, 25)
    else:
        cursor += 2 * NATIONAL_SIDE.size
        if len(body) < cursor:
            raise ValueError("Truncated CQS national appendages")
        _, _, national_price, national_size, _ = NATIONAL_SIDE.unpack_from(
            body, cursor - NATIONAL_SIDE.size
        )
    offer_cursor = cursor + bids * ODD_LOT_SIDE.size
    appendage_cursor = offer_cursor + offers * ODD_LOT_SIDE.size
    odd_bid_appends = int(odd_lot in "MPNO")
    odd_offer_appends = int(odd_lot in "CGKO")
    if len(body) != appendage_cursor + (odd_bid_appends + odd_offer_appends) * ODD_LOT_SIDE.size:
        raise ValueError("CQS optional quote appendage counts disagree")
    if odd_offer_appends:
        _, odd_price, odd_size, _ = ODD_LOT_SIDE.unpack_from(body, len(body) - ODD_LOT_SIDE.size)
    else:
        participant_offers = [
            (price, size)
            for venue, price, size, _ in ODD_LOT_SIDE.iter_unpack(
                body[offer_cursor:appendage_cursor]
            )
            if venue == participant and price and size
        ]
        if len(participant_offers) != 1:
            return None
        ((odd_price, odd_size),) = participant_offers
    if not all((national_price, national_size, odd_price, odd_size)):
        return None
    difference = Decimal(national_price - odd_price).scaleb(-4)
    return {
        "national_indicator": national,
        "bolo_indicator": odd_lot,
        "national_offer_minus_odd_lot_cents": format(difference.normalize(), "f"),
        "national_offer_shares": national_size,
        "odd_lot_offer_shares": odd_size,
    }


def iso_clock(nanos):
    return pd.Timestamp(nanos, unit="ns", tz="UTC").isoformat()


def inspect_capture(wire):
    first = last = None
    block_count = 0
    types = Counter()
    lines = defaultdict(list)
    observations = {
        symbol: {
            "message_types": Counter(),
            "bolo_indicators": Counter(),
            "same_message_offers": [],
        }
        for symbol in SYMBOLS
    }
    for received, line, data in packets(wire):
        if len(data) < BLOCK_HEADER.size:
            raise ValueError("Truncated production CQS block")
        version, length, feed, transmission, sequence, count, seconds, nanos, checksum = (
            BLOCK_HEADER.unpack_from(data)
        )
        if (
            version != 2
            or feed not in (b"Q", b"T")
            or transmission != b"O"
            or length != len(data)
            or length % 2 != 0
            or nanos >= NS_PER_SECOND
            or not count
            or checksum != ((sum(data[:18]) + sum(data[20:])) & 0xFFFF)
        ):
            raise ValueError(f"Invalid CQS block on port {line}, sequence {sequence}")
        published = seconds * NS_PER_SECOND + nanos
        if (last is not None and received < last) or received < published:
            raise ValueError("Production capture and SIP clocks are out of order")
        first = received if first is None else first
        last = received
        block_count += 1
        lines[line].append(received - published)
        for kind, participant, message_sequence, body in messages(
            data[BLOCK_HEADER.size :], count, sequence, allow_padding=True
        ):
            types[kind] += 1
            if kind not in {"QK", "QM", "QR"}:
                continue
            symbol_length = 5 if kind == "QR" else 11
            symbol = body[:symbol_length].decode("ascii").rstrip()
            if symbol not in observations:
                continue
            target = observations[symbol]
            target["message_types"][kind] += 1
            indicator_offset = 59 if kind == "QK" else symbol_length
            if len(body) <= indicator_offset:
                raise ValueError("Truncated CQS quote indicator")
            target["bolo_indicators"][chr(body[indicator_offset])] += 1
            if kind == "QK" and (quote := quote_details(body, participant)) is not None:
                target["same_message_offers"].append(
                    {
                        **quote,
                        "cta_sequence": message_sequence,
                        "udp_destination_port": line,
                        "sip_block_published_at_utc": iso_clock(published),
                        "vendor_capture_at_utc": iso_clock(received),
                    }
                )
    if first is None:
        raise ValueError("No complete CQS production packets")
    return {
        "first_vendor_capture_at_utc": iso_clock(first),
        "last_vendor_capture_at_utc": iso_clock(last),
        "checksum_verified_blocks": block_count,
        "message_types": dict(types),
        "lines": {
            str(port): {
                "blocks": len(clocks),
                "min_sip_to_vendor_capture_ns": min(clocks),
                "max_sip_to_vendor_capture_ns": max(clocks),
            }
            for port, clocks in lines.items()
        },
        "symbols": observations,
    }


def audit(root, *, fetch):
    path = checked_path(root / ARCHIVE / "2026-09-21-databento-cqs-a-4mib.http.json")
    fetched = fetch and not path.is_file()
    receipt = (
        request_prefix(URL, prefix_bytes=PREFIX_SIZE) if fetched else json.loads(path.read_bytes())
    )
    compressed, received = verify_prefix(receipt, URL, COMPRESSED_SIZE, prefix_bytes=PREFIX_SIZE)
    result = inspect_capture(decoded_prefix(compressed))
    if fetched:
        publish(path, receipt)
    return {
        "scope": "databento_public_historical_cqs_packet_prefix",
        "source_url": URL,
        "session_date_et": SESSION_DATE,
        "archive_available_at_utc": received.isoformat(),
        "compressed_bytes": PREFIX_SIZE,
        "receipt_sha256": sha256(path.read_bytes()).hexdigest(),
        **result,
    }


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
            publish(
                checked_path(root / ARCHIVE / "2026-09-21-cta-production-offer-fields.json"), report
            )
        print(json.dumps(report, indent=2, sort_keys=True))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
