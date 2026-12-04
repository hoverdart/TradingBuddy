import sys
from io import BytesIO
from pathlib import Path
from struct import pack, pack_into

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_arca_imbalance_sample as observer  # noqa: E402


def symbol_mapping(index, symbol):
    message = bytearray(44)
    pack_into("<HHI", message, 0, len(message), 3, index)
    message[8 : 8 + len(symbol)] = symbol.encode("ascii")
    pack_into("<H", message, 20, 3)
    return message


def imbalance(index, phase):
    message = bytearray(67)
    pack_into("<HH", message, 0, len(message), 105)
    pack_into("<I", message, 12, index)
    message[38] = ord(phase)
    return message


def sample(messages):
    body = b"".join(messages)
    payload = pack("<HBBIII", 16 + len(body), 11, len(messages), 1, 1528221592, 100) + body
    frame = bytearray(42)
    frame[12:14] = b"\x08\x00"
    frame[14], frame[23] = 0x45, 17
    pack_into("!H", frame, 16, 28 + len(payload))
    pack_into("!HHH", frame, 34, 1, 2, 8 + len(payload))
    frame.extend(payload)
    pcap = pack("<IHHIIII", 0xA1B2C3D4, 2, 4, 0, 0, 65535, 1)
    return pcap + pack("<IIII", 1528221592, 10, len(frame), len(frame)) + frame


def test_sample_coverage_distinguishes_mapping_from_opening_imbalance():
    wire = sample(
        (
            symbol_mapping(1, "SPY"),
            symbol_mapping(2, "XLF"),
            imbalance(1, "M"),
            imbalance(9, "C"),
        )
    )
    report = observer.coverage(BytesIO(wire))
    assert report["packets"] == 1
    assert report["mapped_symbols"] == 2
    assert report["imbalances_by_auction_type"] == {"C": 1, "M": 1}
    assert report["unmapped_imbalance_messages"] == 1
    assert report["requested_symbols"] == {
        "SPY": {"mapping_observed": True, "imbalance_messages_by_auction_type": {"M": 1}},
        "XLF": {"mapping_observed": True, "imbalance_messages_by_auction_type": {}},
    }
    with pytest.raises(ValueError, match="Incomplete pcap frame body"):
        observer.coverage(BytesIO(wire[:-1]))


def test_observed_mapping_must_identify_one_symbol():
    wire = sample((symbol_mapping(1, "SPY"), symbol_mapping(1, "XLF")))
    with pytest.raises(ValueError, match="conflicting Arca symbol mapping"):
        observer.coverage(BytesIO(wire))
