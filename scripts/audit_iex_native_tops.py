"""Verify IEX transport sequencing in a bounded public TOPS packet capture."""

import argparse
import json
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from struct import Struct, unpack_from

import pandas as pd
from check_forward_coverage import DEFAULT_ROOT
from databento_pcap_prefix import decoded_prefix, packets
from probe_sector_quote_clock import checked_path
from public_http_receipt import request_prefix, verify_prefix

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

URL = "https://sample-pcaps-dl.databento.com/iexg/20230822/ny4-iexg-tops-b-20230822T133000.pcap.zst"
ARCHIVE = Path("data/quarantine/iex-native-tops-v1")
SESSION_DATE = "2023-08-22"
COMPRESSED_SIZE = 98_703_248
PREFIX_SIZE = 4 * 1024 * 1024
SYMBOLS = ("SPY", "XLF")
TRANSPORT = Struct("<BBHIIHHQQQ")
QUOTE = Struct("<cBq8sIqqI")


@dataclass(frozen=True)
class TopsQuote:
    event_ns: int
    sent_ns: int
    captured_ns: int
    bid_shares: int
    bid_price: int
    ask_price: int
    ask_shares: int


def segment_messages(payload, count):
    cursor = 0
    for index in range(count):
        if len(payload) - cursor < 2:
            raise ValueError("Incomplete IEX-TP message length")
        length = unpack_from("<H", payload, cursor)[0]
        start, end = cursor + 2, cursor + 2 + length
        if not length or end > len(payload):
            raise ValueError("IEX-TP message crosses its segment boundary")
        yield index, payload[start:end]
        cursor = end
    if cursor != len(payload):
        raise ValueError("IEX-TP message count leaves unread payload bytes")


def clock_utc(nanos):
    return pd.Timestamp(nanos, unit="ns", tz="UTC").isoformat()


def inspect_packets(capture):
    stream = expected = first = last = None
    first_sequence = blocks = adjacent = 0
    messages = Counter()
    per_symbol = Counter()
    previous_event = {}
    first_books = {}
    first_conflict = None
    selected_quotes = {symbol: [] for symbol in SYMBOLS}
    repeated_timestamps = set()
    conflicting_timestamps = set()
    backwards_timestamps = Counter()
    for received, port, packet in capture:
        if len(packet) < TRANSPORT.size:
            raise ValueError("Incomplete IEX-TP segment header")
        version, reserved, protocol, channel, session, length, count, offset, sequence, sent = (
            TRANSPORT.unpack_from(packet)
        )
        if (version, reserved, protocol, channel) != (1, 0, 0x8003, 1):
            raise ValueError("Expected a native TOPS IEX-TP v1 segment")
        if length != len(packet) - TRANSPORT.size:
            raise ValueError("IEX-TP payload length disagrees with the packet")
        key = (port, channel, session)
        if stream is None:
            stream, first, first_sequence = key, received, sequence
        elif key != stream or (offset, sequence) != expected:
            raise ValueError("IEX-TP stream, byte offset or message sequence is discontinuous")
        else:
            adjacent += 1
        if sent > received or (last is not None and received < last):
            raise ValueError("IEX-TP send clock or vendor capture order is invalid")
        last = received
        blocks += 1
        expected = (offset + length, sequence + count)
        for index, message in segment_messages(packet[TRANSPORT.size :], count):
            kind = chr(message[0])
            messages[kind] += 1
            if kind != "Q":
                continue
            if len(message) != QUOTE.size:
                raise ValueError("Unexpected IEX TOPS quote message length")
            _, _, event, symbol_bytes, bid_shares, bid, ask, ask_shares = QUOTE.unpack(message)
            symbol = symbol_bytes.decode("ascii").rstrip()
            if not symbol or not 0 < event <= sent:
                raise ValueError("Invalid IEX TOPS quote symbol or event clock")
            if symbol in selected_quotes:
                selected_quotes[symbol].append(
                    TopsQuote(event, sent, received, bid_shares, bid, ask, ask_shares)
                )
            per_symbol[symbol] += 1
            if event < previous_event.get(symbol, 0):
                backwards_timestamps[symbol] += 1
            previous_event[symbol] = event
            event_key = (symbol, event)
            book = (bid_shares, bid, ask, ask_shares)
            if event_key in first_books:
                repeated_timestamps.add(event_key)
                earlier_book, earlier_sequence = first_books[event_key]
                if earlier_book != book:
                    conflicting_timestamps.add(event_key)
                    if first_conflict is None:
                        first_conflict = {
                            "symbol": symbol,
                            "event_at_utc": clock_utc(event),
                            "first_message_sequence": earlier_sequence,
                            "competing_message_sequence": sequence + index,
                        }
            else:
                first_books[event_key] = (book, sequence + index)
    if first is None or not per_symbol:
        raise ValueError("No complete IEX TOPS quotes in the capture prefix")
    first_date = pd.Timestamp(first, unit="ns", tz="UTC").tz_convert("America/New_York")
    last_date = pd.Timestamp(last, unit="ns", tz="UTC").tz_convert("America/New_York")
    if first_date.date().isoformat() != SESSION_DATE or last_date.date() != first_date.date():
        raise ValueError("Unexpected IEX TOPS capture session")
    port, channel, session = stream
    repeated = Counter(symbol for symbol, _ in repeated_timestamps)
    conflicting = Counter(symbol for symbol, _ in conflicting_timestamps)
    report = {
        "udp_destination_port": port,
        "iex_tp_channel": channel,
        "iex_tp_session_id": session,
        "first_vendor_capture_at_utc": clock_utc(first),
        "last_vendor_capture_at_utc": clock_utc(last),
        "complete_segments": blocks,
        "verified_adjacent_segment_pairs": adjacent,
        "first_message_sequence": first_sequence,
        "last_message_sequence": expected[1] - 1,
        "message_types": dict(sorted(messages.items())),
        "symbols_with_quotes": len(per_symbol),
        "repeated_quote_event_timestamps": len(repeated_timestamps),
        "event_timestamps_with_distinct_books": len(conflicting_timestamps),
        "first_event_timestamp_with_distinct_books": first_conflict,
        "event_clock_decreases": sum(backwards_timestamps.values()),
        "symbols": {
            symbol: {
                "quote_messages": per_symbol[symbol],
                "repeated_quote_event_timestamps": repeated[symbol],
                "event_timestamps_with_distinct_books": conflicting[symbol],
                "event_clock_decreases": backwards_timestamps[symbol],
            }
            for symbol in SYMBOLS
        },
    }
    return report, selected_quotes


def read_sample(root, *, fetch):
    path = checked_path(root / ARCHIVE / f"{SESSION_DATE}-databento-4mib.http.json")
    fetched = fetch and not path.is_file()
    receipt = (
        request_prefix(URL, prefix_bytes=PREFIX_SIZE) if fetched else json.loads(path.read_bytes())
    )
    compressed, received = verify_prefix(receipt, URL, COMPRESSED_SIZE, prefix_bytes=PREFIX_SIZE)
    result, selected_quotes = inspect_packets(packets(decoded_prefix(compressed)))
    if fetched:
        publish(path, receipt)
    report = {
        "scope": "databento_public_historical_iex_native_tops_prefix",
        "source_url": URL,
        "session_date_et": SESSION_DATE,
        "archive_available_at_utc": received.isoformat(),
        "compressed_bytes": PREFIX_SIZE,
        "receipt_sha256": sha256(path.read_bytes()).hexdigest(),
        **result,
    }
    return report, selected_quotes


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
        report, _ = read_sample(root, fetch=args.fetch)
        if args.retain:
            publish(checked_path(root / ARCHIVE / f"{SESSION_DATE}-sequence-audit.json"), report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
