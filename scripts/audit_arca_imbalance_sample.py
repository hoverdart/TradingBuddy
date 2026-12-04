"""Check transport and message coverage in NYSE's public 2018 Arca sample."""

import argparse
import gzip
import json
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path
from struct import unpack, unpack_from

from audit_xlf_basket_sources import safe_path
from check_forward_coverage import DEFAULT_ROOT

from buddycore.contracts import utc
from tradingbuddy.data.access import _check
from tradingbuddy.data.snapshots import sha256
from tradingbuddy.research.registration import publish

ARCHIVE = Path("data/quarantine/arca-imbalance-sample-v1")
FILENAME = "ARCA_XDP_IMB_2.1.pcap.gz"
SOURCE = f"https://ftp.nyse.com/Real%20Time%20Data%20Samples/Arca%20XDP/{FILENAME}"
EXPECTED_SIZE = 15_695_308
SAMPLE_DAY = "2018-06-05"
EPOCH = datetime(1970, 1, 1, tzinfo=UTC)
SYMBOLS = ("SPY", "XLF")


def frames(wire):
    header = wire.read(24)
    if len(header) != 24 or unpack("<IHHIIII", header) != (0xA1B2C3D4, 2, 4, 0, 0, 65535, 1):
        raise ValueError("Expected the sample's microsecond Ethernet pcap header")
    while metadata := wire.read(16):
        if len(metadata) != 16:
            raise ValueError("Incomplete pcap frame header")
        seconds, microseconds, captured, original = unpack("<IIII", metadata)
        if microseconds >= 1_000_000 or not 0 < captured == original <= 65_535:
            raise ValueError("Invalid or truncated pcap frame")
        timestamp = EPOCH + timedelta(seconds=seconds, microseconds=microseconds)
        if timestamp.date().isoformat() != SAMPLE_DAY:
            raise ValueError("Unexpected sample capture date")
        frame = wire.read(captured)
        if len(frame) != captured:
            raise ValueError("Incomplete pcap frame body")
        yield timestamp, frame


def packet_messages(frame):
    if len(frame) < 58 or frame[12:14] != b"\x08\x00" or frame[14] != 0x45 or frame[23] != 17:
        raise ValueError("Expected the sample's IPv4 UDP framing")
    ip_length = unpack_from("!H", frame, 16)[0]
    port, udp_length = unpack_from("!HH", frame, 36)
    payload = frame[42:]
    size, _, count, _, _, _ = unpack_from("<HBBIII", payload)
    if not udp_length == len(frame) - 34 == ip_length - 20 or size != len(payload):
        raise ValueError("Arca sample packet lengths disagree")

    cursor = 16
    messages = []
    for _ in range(count):
        if len(payload) - cursor < 4:
            raise ValueError("Incomplete Arca message header")
        length, kind = unpack_from("<HH", payload, cursor)
        if length < 4 or cursor + length > len(payload):
            raise ValueError("Arca message length is outside the packet")
        messages.append((kind, payload[cursor : cursor + length]))
        cursor += length
    if cursor != len(payload):
        raise ValueError("Arca message count and packet contents disagree")
    return (frame[30:34], port), messages


def coverage(wire):
    first = last = None
    channels = set()
    mappings = {}
    kinds, phases, counts = Counter(), Counter(), Counter()
    packets = 0
    for received, frame in frames(wire):
        first = received if first is None else min(first, received)
        last = received if last is None else max(last, received)
        channel, messages = packet_messages(frame)
        channels.add(channel)
        packets += 1
        for kind, message in messages:
            kinds[kind] += 1
            if kind == 3:
                if len(message) != 44 or unpack_from("<H", message, 20)[0] != 3:
                    raise ValueError("Expected an Arca cash symbol mapping in the sample")
                index = unpack_from("<I", message, 4)[0]
                symbol = message[8:19].split(b"\0", 1)[0].decode("ascii").strip()
                if not symbol or mappings.get(index, symbol) != symbol:
                    raise ValueError("Missing or conflicting Arca symbol mapping")
                mappings[index] = symbol
            elif kind == 105:
                if len(message) != 67:
                    raise ValueError("Expected the sample's 67-byte Arca imbalance message")
                index = unpack_from("<I", message, 12)[0]
                phase = chr(message[38])
                if phase not in ("M", "O", "H", "C"):
                    raise ValueError("Unexpected Arca auction type in the sample")
                phases[phase] += 1
                counts[index, phase] += 1

    if first is None:
        raise ValueError("Arca sample was empty")
    target_counts = {symbol: Counter() for symbol in SYMBOLS}
    for (index, phase), count in counts.items():
        symbol = mappings.get(index)
        if symbol in target_counts:
            target_counts[symbol][phase] += count
    return {
        "first_sample_packet_utc": first.isoformat(),
        "last_sample_packet_utc": last.isoformat(),
        "packets": packets,
        "udp_channels": len(channels),
        "messages_by_type": dict(sorted(kinds.items())),
        "imbalances_by_auction_type": dict(sorted(phases.items())),
        "mapped_symbols": len(mappings),
        "unmapped_imbalance_messages": sum(
            count for (index, _), count in counts.items() if index not in mappings
        ),
        "requested_symbols": {
            symbol: {
                "mapping_observed": symbol in mappings.values(),
                "imbalance_messages_by_auction_type": dict(target_counts[symbol]),
            }
            for symbol in SYMBOLS
        },
    }


def audit(directory):
    path = safe_path(directory / FILENAME)
    receipt = safe_path(directory / "download.json")
    download = json.loads(receipt.read_bytes())
    compressed_digest = sha256(path)
    if (
        download["source_url"] != SOURCE
        or download["http_status"] != 200
        or path.stat().st_size != download["bytes"]
        or download["bytes"] != EXPECTED_SIZE
        or download["body_sha256"] != compressed_digest
        or download["first_packet_date_utc"] != SAMPLE_DAY
    ):
        raise ValueError("Arca sample download provenance disagrees")
    requested, available = (
        utc(datetime.fromisoformat(download[key]))
        for key in ("requested_at_utc", "received_at_utc")
    )
    if requested > available:
        raise ValueError("Arca sample download receipt predates the request")
    with gzip.open(path, "rb") as wire:
        summary = coverage(wire)
    if datetime.fromisoformat(summary["last_sample_packet_utc"]) > requested:
        raise ValueError("Arca sample contains a packet timestamp after its archive request")
    return {
        "scope": "arca_exchange_sample_coverage",
        "source_url": SOURCE,
        "body_sha256": compressed_digest,
        "download_receipt_sha256": sha256(receipt),
        "download_received_at_utc": available.isoformat(),
        **summary,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--retain", action="store_true")
    args = parser.parse_args()
    try:
        directory = safe_path(_check(args.root, collection=True) / ARCHIVE)
        report = audit(directory)
        if args.retain:
            publish(safe_path(directory / "coverage.json"), report)
    except (OSError, EOFError, KeyError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, sort_keys=True))


if __name__ == "__main__":
    main()
