"""Compare bounded native CTS captures with the same-day CTA revision file."""

import argparse
import json
from collections import Counter, defaultdict
from datetime import date
from hashlib import sha256
from pathlib import Path
from struct import Struct, unpack_from

import pandas as pd
import pyarrow as pa
from audit_cta_odd_lot_playback import BLOCK_HEADER, MESSAGE_HEADER
from audit_cta_trade_revisions import audit as audit_cxe
from check_forward_coverage import DEFAULT_ROOT
from databento_pcap_prefix import NS_PER_SECOND, packets
from probe_sector_quote_clock import checked_path
from public_http_receipt import now_utc, request_prefix, verify_prefix

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import publish

SESSION = date(2026, 9, 21)
DATASET = "https://sample-pcaps-dl.databento.com/cta/20260921/"
FILES = {"a": 111_065_167, "b": 46_000_793}
ARCHIVE = Path("data/quarantine/cta-native-trade-revisions-v1")
TIMESTAMP = Struct(">II")
TARGETS = ("SPY", "XLF")
NATIVE_REVISIONS = {"TC", "TO", "TX", "TE", "PC", "PO", "PX", "PE"}
MODERN_REVISIONS = {"TO", "TE", "PE"}
SAME_DAY_REVISIONS = {"TO", "TE"}
CXE_IDENTITY = (
    "revision",
    "reported_output_sequence",
    "participant_reference",
    "prior_participant_reference",
    "trade_reporting_facility_code",
    "sale_conditions",
    "prior_sale_conditions",
)
CXE_DETAILS = (
    "revision",
    "trade_reporting_facility_code",
    "sale_conditions",
    "prior_sale_conditions",
)


def iso_clock(nanoseconds):
    return pd.Timestamp(nanoseconds, unit="ns", tz="UTC").isoformat()


def timestamp_at(body, offset):
    seconds, nanos = TIMESTAMP.unpack_from(body, offset)
    if nanos >= NS_PER_SECOND:
        raise ValueError("Invalid CTS timestamp")
    return None if seconds == nanos == 0 else iso_clock(seconds * NS_PER_SECOND + nanos)


def reference_hex(value):
    return f"0x{value & ((1 << 64) - 1):016x}"


def revision_fields(kind, body, reference):
    if len(body) != {"TO": 162, "TE": 139, "PE": 46}[kind]:
        raise ValueError(f"Unexpected {kind} revision message length")
    report = {
        "symbol": body[:11].decode("ascii").rstrip(),
        "participant_reference": reference_hex(reference),
        "sale_conditions": body[12:16].decode("ascii"),
    }
    if kind == "TO":
        return {
            **report,
            "revision": "correction",
            "trade_reporting_facility_code": chr(body[35]),
            "participant_timestamp_2_utc": timestamp_at(body, 36),
            "prior_participant_reference": reference_hex(unpack_from(">q", body, 44)[0]),
            "prior_sale_conditions": body[52:56].decode("ascii"),
        }
    action = chr(body[52] if kind == "TE" else body[45])
    if action not in {"1", "2"}:
        raise ValueError("Unsupported CTS cancellation action")
    report["revision"] = "cancel" if action == "1" else "error"
    if kind == "PE":
        return {
            **report,
            "trade_reporting_facility_code": chr(body[36]),
            "prior_day_trade_time_utc": timestamp_at(body, 37),
        }
    return {
        **report,
        "trade_reporting_facility_code": chr(body[35]),
        "participant_timestamp_2_utc": timestamp_at(body, 44),
        "prior_participant_reference": reference_hex(unpack_from(">q", body, 36)[0]),
        "prior_sale_conditions": "",
    }


def native_messages(raw, count, sequence):
    cursor = BLOCK_HEADER.size
    for offset in range(count):
        if len(raw) < cursor + MESSAGE_HEADER.size:
            raise ValueError("Truncated CTS message header")
        size, category, kind, venue, seconds, nanos, _, _, ref = MESSAGE_HEADER.unpack_from(
            raw, cursor
        )
        end = cursor + size
        if size < MESSAGE_HEADER.size or end > len(raw) or nanos >= NS_PER_SECOND:
            raise ValueError("Invalid CTS message length or timestamp")
        yield (
            (category + kind).decode("ascii"),
            venue.decode("ascii"),
            sequence + offset,
            seconds * NS_PER_SECOND + nanos,
            ref,
            raw[cursor + MESSAGE_HEADER.size : end],
        )
        cursor = end
    if raw[cursor:] not in (b"", b"\0"):
        raise ValueError("CTS message count leaves unread block bytes")


def inspect(wire):
    first = last = None
    blocks, kinds, trades, breaks = Counter(), Counter(), Counter(), Counter()
    expected = {}
    revisions = []
    for received, destination, raw in packets(
        wire, allow_partial_tail=False, include_destination_ip=True
    ):
        address = f"{destination[0]}:{destination[1]}"
        if len(raw) < BLOCK_HEADER.size:
            raise ValueError("Truncated CTS block")
        version, length, feed, tx, sequence, count, seconds, nanos, checksum = (
            BLOCK_HEADER.unpack_from(raw)
        )
        if (
            (version, length, feed, tx) != (2, len(raw), b"T", b"O")
            or length % 2
            or not count
            or nanos >= NS_PER_SECOND
            or checksum != (sum(raw[:18]) + sum(raw[20:])) & 0xFFFF
        ):
            raise ValueError(f"Invalid CTS block on {address}, sequence {sequence}")
        published = seconds * NS_PER_SECOND + nanos
        if published > received or (last is not None and received < last):
            raise ValueError("CTS publisher or vendor clock is out of order")
        first = received if first is None else first
        last = received
        blocks[address] += 1
        if not (count == 1 and raw[BLOCK_HEADER.size + 2 : BLOCK_HEADER.size + 4] == b"CT"):
            if address in expected and sequence != expected[address]:
                breaks[address] += 1
            expected[address] = sequence + count
        for kind, venue, serial, event, ref, body in native_messages(raw, count, sequence):
            kinds[kind] += 1
            if kind == "TR" and body[:11].rstrip() in {b"SPY", b"XLF"}:
                trades[body[:11].decode("ascii").rstrip()] += 1
            if kind in MODERN_REVISIONS:
                revisions.append(
                    {
                        **revision_fields(kind, body, ref),
                        "message_type": kind,
                        "participant_code": venue,
                        "reported_output_sequence": f"_{serial}",
                        "sip_block_at_utc": iso_clock(published),
                        "participant_timestamp_1_utc": iso_clock(event),
                        "vendor_capture_at_utc": iso_clock(received),
                        "multicast_destination": address,
                        "reported_adjusted_terms_wire_hex": (
                            body[52:72].hex() if kind == "TO" else body[12:32].hex()
                        ),
                    }
                )
    if first is None:
        raise ValueError("No complete CTS blocks in the capture")
    if any(
        pd.Timestamp(value, unit="ns", tz="UTC").tz_convert("America/New_York").date() != SESSION
        for value in (first, last)
    ):
        raise ValueError("CTS capture does not belong to the selected market date")
    return {
        "first_vendor_capture_at_utc": iso_clock(first),
        "last_vendor_capture_at_utc": iso_clock(last),
        "checksum_verified_blocks": blocks.total(),
        "blocks_by_multicast_destination": dict(sorted(blocks.items())),
        "sequence_discontinuities_by_multicast_destination": dict(sorted(breaks.items())),
        "message_counts": dict(sorted(kinds.items())),
        "revision_message_counts": {
            kind: kinds[kind] for kind in sorted(kinds.keys() & NATIVE_REVISIONS)
        },
        "target_trade_records": {symbol: trades[symbol] for symbol in TARGETS},
        "decoded_revisions": revisions,
    }


def reconcile_originals(compressed, revisions):
    relevant = defaultdict(list)
    for row in revisions:
        key = (
            row["multicast_destination"],
            row["symbol"],
            row["participant_code"],
            row["trade_reporting_facility_code"],
            row["prior_participant_reference"],
        )
        relevant[key].append(row)
    if not relevant:
        return
    origins = {key: [] for key in relevant}
    addresses = {key[0] for key in relevant}
    with pa.input_stream(pa.BufferReader(compressed), compression="zstd") as wire:
        for received, (ip, port), raw in packets(
            wire, allow_partial_tail=False, include_destination_ip=True
        ):
            address = f"{ip}:{port}"
            if address not in addresses:
                continue
            _, _, _, _, sequence, count, _, _, _ = BLOCK_HEADER.unpack_from(raw)
            for kind, venue, serial, event, ref, body in native_messages(raw, count, sequence):
                if kind not in {"TR", "TO"}:
                    continue
                if len(body) != (50 if kind == "TR" else 162):
                    raise ValueError(f"Unexpected {kind} trade body length")
                key = (
                    address,
                    body[:11].decode("ascii").rstrip(),
                    venue,
                    chr(body[35]),
                    reference_hex(ref),
                )
                if key in origins:
                    origins[key].append((serial, received, event, body[12:32].hex(), kind))
    for key, group in relevant.items():
        for row in group:
            cutoff = pd.Timestamp(row["vendor_capture_at_utc"]).value
            serial = int(row["reported_output_sequence"].lstrip("_"))
            matches = [item for item in origins[key] if item[0] < serial and item[1] <= cutoff]
            row["prior_native_version"] = {"status": "ambiguous" if matches else "unobserved"}
            if len(matches) == 1:
                prior_serial, received, event, terms, kind = matches[0]
                consistent = terms == row["reported_adjusted_terms_wire_hex"]
                row["prior_native_version"] = {
                    "status": "matched" if consistent else "terms_differ",
                    "reported_output_sequence": prior_serial,
                    "message_type": kind,
                    "participant_timestamp_1_utc": iso_clock(event),
                    "vendor_capture_at_utc": iso_clock(received),
                }


def inspect_capture(root, suffix, *, fetch=False):
    name = f"ny4-cta-cts-{suffix}-{SESSION:%Y%m%d}T133000.pcap.zst"
    url = DATASET + name
    path = checked_path(root / ARCHIVE / f"{SESSION}-cts-{suffix}-full.http.json")
    size = FILES[suffix]
    if fetch and not path.is_file():
        publish(path, request_prefix(url, prefix_bytes=size))
    receipt_bytes = path.read_bytes()
    digest = sha256(receipt_bytes).hexdigest()
    receipt = json.loads(receipt_bytes)
    del receipt_bytes
    compressed, received = verify_prefix(receipt, url, size, prefix_bytes=size)
    del receipt
    with pa.input_stream(pa.BufferReader(compressed), compression="zstd") as wire:
        result = inspect(wire)
    reconcile_originals(
        compressed,
        [row for row in result["decoded_revisions"] if row["message_type"] in SAME_DAY_REVISIONS],
    )
    return {
        "url": url,
        "compressed_bytes": size,
        "archive_received_at_utc": received.isoformat(),
        "receipt_sha256": digest,
        **result,
    }


def match_cxe(native, cxe):
    def key(revision):
        return tuple(revision[field] for field in CXE_IDENTITY)

    candidates = cxe.get(native["symbol"], ())
    matches = [item for item in candidates if key(item) == key(native)]
    result = {
        "symbol": native["symbol"],
        "capture_suffix": native["capture_suffix"],
        "native_reported_output_sequence": native["reported_output_sequence"],
        "status": ("matched" if len(matches) == 1 else "ambiguous" if matches else "unmatched"),
        "cxe_reported_transmission_times": [row["reported_transmission_time"] for row in matches],
    }
    if (
        matches
        or native.get("participant_code") != "D"
        or not native.get("participant_timestamp_2_utc")
    ):
        return result
    reported = pd.Timestamp(native["participant_timestamp_2_utc"]).tz_convert("America/New_York")
    milliseconds = f"_{reported:%H:%M:%S}.{reported.microsecond // 1000:03d}"
    corroborating = [
        row
        for row in candidates
        if row["participant"] == "FINRA"
        and row["reported_transmission_time"] == milliseconds
        and row["reported_timestamp_2"] == f"_{reported:%m/%d/%Y %H:%M:%S}"
        and all(native[field] == row[field] for field in CXE_DETAILS)
    ]
    if len(corroborating) == 1:
        (row,) = corroborating
        result |= {
            "status": "corroborated_by_reported_clock_and_fields",
            "cxe_reported_transmission_times": [row["reported_transmission_time"]],
            "different_identifier_fields": [
                field for field in CXE_IDENTITY if native[field] != row[field]
            ],
        }
    elif corroborating:
        result["status"] = "ambiguous_clock_and_fields"
    return result


def audit(root, *, fetch=False):
    captures = {suffix: inspect_capture(root, suffix, fetch=fetch) for suffix in FILES}
    native = [
        {**row, "capture_suffix": suffix}
        for suffix, report in captures.items()
        for row in report["decoded_revisions"]
        if row["message_type"] in SAME_DAY_REVISIONS
    ]
    selected = sorted({row["symbol"] for row in native})
    cxe = audit_cxe(root, SESSION, now_utc(), selected_symbols=selected)
    return {
        "scope": "september_21_native_cts_opening_revision_coverage",
        "session_date_et": str(SESSION),
        "captures": captures,
        "cxe_status": cxe["status"],
        "cxe_receipt_sha256": cxe.get("receipt_sha256"),
        "cxe_received_at_utc": cxe.get("archive_received_at_utc"),
        "cxe_selected_revisions": cxe.get("symbols"),
        "same_day_revision_matches": (
            [match_cxe(row, cxe["symbols"]) for row in native]
            if cxe["status"] == "verified"
            else []
        ),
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
            raise ValueError("Expected an existing private archive")
        report = audit(root, fetch=args.fetch)
        if args.retain and report["cxe_status"] == "verified":
            publish(checked_path(root / ARCHIVE / f"{SESSION}-native-cxe-audit-v2.json"), report)
        print(json.dumps(report, indent=2, sort_keys=True))
    except (KeyError, OSError, RuntimeError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
