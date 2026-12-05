import sys
from decimal import Decimal
from pathlib import Path
from struct import pack

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_iex_historical_quote_clocks as clocks  # noqa: E402
import audit_iex_native_tops as tops  # noqa: E402

OPEN_NS = 1_692_711_000_000_000_000


def segment(sequence, offset, sent, *messages):
    payload = b"".join(pack("<H", len(message)) + message for message in messages)
    header = pack(
        "<BBHIIHHQQQ", 1, 0, 0x8003, 1, 3, len(payload), len(messages), offset, sequence, sent
    )
    return header + payload


def quote(size):
    return pack("<cBq8sIqqI", b"Q", 0, OPEN_NS + 1, b"SPY     ", size, 4_000_000, 4_000_100, 400)


def test_iex_native_sequence_keeps_equal_event_times_distinct():
    first, second = quote(100), quote(200)
    second_offset = 440 + len(first) + 2
    capture = [
        (OPEN_NS + 3, 10377, segment(500, 440, OPEN_NS + 2, first)),
        (OPEN_NS + 5, 10377, segment(501, second_offset, OPEN_NS + 4)),
        (OPEN_NS + 7, 10377, segment(501, second_offset, OPEN_NS + 6, second)),
    ]
    report, quotes = tops.inspect_packets(capture)
    assert [quote.bid_shares for quote in quotes["SPY"]] == [100, 200]
    assert report["complete_segments"] == 3
    assert report["verified_adjacent_segment_pairs"] == 2
    assert report["symbols"]["SPY"]["event_timestamps_with_distinct_books"] == 1
    assert report["first_event_timestamp_with_distinct_books"] == {
        "symbol": "SPY",
        "event_at_utc": "2023-08-22T13:30:00.000000001+00:00",
        "first_message_sequence": 500,
        "competing_message_sequence": 501,
    }


@pytest.mark.parametrize(("sequence", "offset"), [(502, 484), (501, 485)])
def test_iex_native_rejects_gaps_in_either_sequence_or_byte_offset(sequence, offset):
    capture = [
        (OPEN_NS + 3, 10377, segment(500, 440, OPEN_NS + 2, quote(100))),
        (OPEN_NS + 5, 10377, segment(sequence, offset, OPEN_NS + 4, quote(200))),
    ]
    with pytest.raises(ValueError, match="message sequence is discontinuous"):
        tops.inspect_packets(capture)


def test_iex_clock_comparison_withholds_ambiguous_ordered_price_positions():
    native = [
        tops.TopsQuote(OPEN_NS + 10, OPEN_NS + 11, OPEN_NS + 12, 145, 4_000_000, 4_000_100, 200),
        tops.TopsQuote(OPEN_NS + 20, OPEN_NS + 21, OPEN_NS + 22, 111, 4_000_000, 4_000_100, 300),
        tops.TopsQuote(OPEN_NS + 30, OPEN_NS + 31, OPEN_NS + 32, 207, 4_010_000, 4_010_100, 900),
    ]
    alpaca = [
        (
            pd.Timestamp(OPEN_NS + 15, tz="UTC"),
            {"bp": 400, "ap": Decimal("400.01"), "bs": 1, "as": 2},
        ),
        (
            pd.Timestamp(OPEN_NS + 37, tz="UTC"),
            {"bp": 401, "ap": Decimal("401.01"), "bs": 2, "as": 9},
        ),
    ]
    result = clocks.compare_quotes(native, alpaca)
    assert result["ordered_price_alignment"] == "ambiguous"
    assert result["ambiguous_price_positions"] == result["uniquely_aligned_quotes"] == 1
    assert result["aligned_sizes_equal_floored_100_share_lots"] == 1
    assert result["aligned_native_quotes_with_partial_round_lot"] == 1
    assert result["median_alpaca_event_minus_native_clocks_ns"] == {
        "native_event": 7,
        "native_transport_send": 6,
        "vendor_packet_capture": 5,
    }
