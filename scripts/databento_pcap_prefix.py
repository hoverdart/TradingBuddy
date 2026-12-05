"""Decode complete packets in a bounded Databento nanosecond PCAP prefix."""

from io import BytesIO
from socket import inet_ntoa
from struct import Struct, unpack_from

import pyarrow as pa

DECODE_LIMIT = 32 * 1024 * 1024
PCAP_HEADER = Struct("<IHHIIII")
PCAP_RECORD = Struct("<IIII")
NS_PER_SECOND = 1_000_000_000


def decoded_prefix(compressed):
    chunks = bytearray()
    with pa.input_stream(pa.BufferReader(compressed), compression="zstd") as archive:
        try:
            while chunk := archive.read(8192):
                chunks.extend(chunk)
                if len(chunks) > DECODE_LIMIT:
                    raise ValueError("Capture prefix exceeds the decompression limit")
        except OSError as error:
            if str(error) != "Truncated compressed stream":
                raise
    return BytesIO(chunks)


def packets(wire, *, allow_partial_tail=True, include_destination_ip=False):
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
            if allow_partial_tail:
                break
            raise ValueError("Capture ended in a partial packet header")
        seconds, nanos, captured, original = PCAP_RECORD.unpack(record)
        if not 46 <= captured == original <= 262_144 or nanos >= NS_PER_SECOND:
            raise ValueError("Invalid capture packet metadata")
        frame = wire.read(captured)
        if len(frame) != captured:
            if allow_partial_tail:
                break
            raise ValueError("Capture ended in a partial packet body")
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
        destination = (inet_ntoa(frame[34:38]), line) if include_destination_ip else line
        yield seconds * NS_PER_SECOND + nanos, destination, frame[46:]
