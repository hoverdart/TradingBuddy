import base64
import sys
import zlib
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from struct import pack, pack_into

import pytest

from tradingbuddy.research.cta_odd_lots import publication_batches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_alpaca_cta_quote_clock as clocks  # noqa: E402
import audit_cta_odd_lot_playback as playback  # noqa: E402
import audit_cta_offer_reference as offers  # noqa: E402
import audit_cta_production_capture as production  # noqa: E402
import audit_odd_lot_quote_fields as audit  # noqa: E402


def test_cta_playback_reports_checksum_failure_separately_from_quote_fields():
    odd_lot_header = pack(">11sccBB", b"TEST       ", b"F", b" ", 1, 1)
    bid = pack(">cQB", b"P", 101_001_000, 3)
    offer = pack(">cQB", b"P", 101_004_000, 2)
    body = odd_lot_header + bid + offer
    message = pack(">HcccIIBIq", 26 + len(body), b"Q", b"M", b"P", 1, 2, 1, 0, 0) + body
    header = pack(">BHccIBII", 2, 20 + len(message), b"Q", b"O", 42, 1, 1, 3)
    checksum = sum(header) + sum(message)
    good = header + pack(">H", checksum) + message
    bad = header + pack(">H", checksum + 1) + message

    assert playback.inspect_fixture(good)["checksum_mismatches"] == []
    result = playback.inspect_fixture(bad)
    assert result["checksum_mismatches"] == [
        {
            "block_sequence": 42,
            "message_types": ["QM"],
            "stored_checksum": checksum + 1,
            "computed_checksum": checksum,
        }
    ]
    assert result["quotes_with_both_odd_lot_sides"] == [
        {
            "symbol": "TEST",
            "message_sequence": 42,
            "bolo_indicator": "F",
            "bid": {"participant": "P", "price_usd": "101.001", "shares": 3},
            "offer": {"participant": "P", "price_usd": "101.004", "shares": 2},
        }
    ]
    with pytest.raises(ValueError, match="Incomplete CQS block payload"):
        playback.inspect_fixture(good[:-1])

    assert len(list(playback.messages(message + b"\x00", 1, 42, allow_padding=True))) == 1
    with pytest.raises(ValueError, match="unread block bytes"):
        list(playback.messages(message + b"\x01", 1, 42, allow_padding=True))


def test_cta_production_comparison_reads_national_and_odd_lot_appendages():
    body = bytearray(63)
    body[58:63] = b"UC \x00\x01"
    pack_into(">QI", body, 25, 100_300_000, 100)
    national_bid = pack(">ccQI4s", b"V", b"R", 100_200_000, 100, b"    ")
    national_offer = pack(">ccQI4s", b"V", b"R", 100_250_000, 200, b"    ")
    triggering_odd_offer = pack(">cQB4s", b"P", 100_240_000, 9, b"    ")
    appended_best_offer = pack(">cQB4s", b"Z", 100_210_000, 7, b"    ")
    message = body + national_bid + national_offer + triggering_odd_offer + appended_best_offer

    assert production.quote_details(message, b"P") == {
        "national_indicator": "U",
        "bolo_indicator": "C",
        "national_offer_minus_odd_lot_cents": "4",
        "national_offer_shares": 200,
        "odd_lot_offer_shares": 7,
    }
    with pytest.raises(ValueError, match="counts disagree"):
        production.quote_details(message[:-1], b"P")


def test_bolo_prefix_omits_partial_line_and_distinguishes_blank_zero_and_positive(monkeypatch):
    header = "|".join(audit.NYSE_FIELDS)
    quote = "04:00:00.123456789|TEST|1|C||D|P|100.01|5|||||"
    clear = "04:00:00.123456790|TEST|2|C||L||0|0|||||"
    compressor = zlib.compressobj(wbits=16 + zlib.MAX_WBITS)
    data = f"{header}\n{quote}\n{clear}\n04:00:00.12".encode("ascii")
    body = compressor.compress(data) + compressor.flush(zlib.Z_SYNC_FLUSH)
    last = len(body) - 1
    monkeypatch.setattr(audit, "NYSE_PREFIX_BYTES", len(body))
    record = {
        "url": audit.nyse_url(1),
        "requested_at_utc": "2026-05-02T12:00:00Z",
        "received_at_utc": "2026-05-02T12:00:01Z",
        "http_status": 206,
        "range_requested": f"bytes=0-{last}",
        "headers": {"Content-Range": f"bytes 0-{last}/{audit.NYSE_COMPRESSED_BYTES[1]}"},
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode("ascii"),
    }
    lines, _ = audit.verified_nyse_prefix(record)
    assert lines == [header, quote, clear]
    result = audit.nyse_field_inventory(lines)
    assert result["complete_records_in_prefix"] == 2
    assert result["side_field_states"] == {
        "Bid": {"positive_price_and_positive_size": 1, "zero_price_and_zero_size": 1},
        "Offer": {"blank_price_and_blank_size": 2},
    }
    with pytest.raises(ValueError, match="fixed byte range"):
        audit.verified_nyse_prefix({**record, "http_status": 200})


def bolo_row(symbol, time, sequence, indicator, *, bid=None, offer=None):
    row = dict.fromkeys(audit.NYSE_FIELDS, "")
    row.update(
        {
            "Symbol": symbol,
            "Time": time,
            "Sequence Number": str(sequence),
            "Source of Quote": "C",
            "BOLO Indicator": indicator,
        }
    )
    for name, fields in (("Bid", bid), ("Offer", offer)):
        if fields is not None:
            participant, price, size = fields
            row.update(
                {
                    f"OL {name} Participant": participant,
                    f"OL {name} Price": price,
                    f"OL {name} Size": size,
                }
            )
    return row


def fixture_lines(rows):
    return ["|".join(audit.NYSE_FIELDS), *("|".join(row.values()) for row in rows)]


def test_cta_groups_publication_time_but_preserves_symbol_sequence_and_side_state():
    first, second, third = "040000000000001", "040000000000002", "040000000000003"
    gone = ("", "0", "0")
    rows = [
        bolo_row("XLF", first, 12, "B", offer=("P", "100.02", "5")),
        bolo_row("SPY", first, 11, "M", bid=("P", "500.01", "10")),
        bolo_row("XLF", first, 13, "E", bid=("P", "100.01", "8")),
        bolo_row("XLF", second, 14, "D", offer=gone),
        bolo_row("SPY", second, 15, "L", bid=gone, offer=gone),
        bolo_row("XLF", third, 16, "B", offer=("P", "100.03", "0")),
    ]
    initial, following, trailing = publication_batches(rows, audit.NYSE_SESSION)
    assert initial.records == 3
    assert initial.cross_symbol_sequence_reversals == 1
    assert initial.published_at.isoformat() == "2026-05-01T08:00:00.000000001+00:00"
    assert initial.changes["XLF"].bid.price == Decimal("100.01")
    assert initial.changes["XLF"].offer.price == Decimal("100.02")
    assert initial.changes["SPY"].offer is None
    assert following.changes["XLF"].bid is initial.changes["XLF"].bid
    assert following.changes["XLF"].offer.price is None
    assert trailing.changes["XLF"].offer.size == 0

    report = audit.nyse_book_inventory(fixture_lines(rows))
    assert report["reconstructed_records"] == 5
    assert report["complete_rows_in_withheld_trailing_group"] == 1
    assert report["final_side_states"] == {
        "bid": {"price_and_positive_size": 1, "cleared": 1},
        "offer": {"cleared": 2},
    }


def test_cta_rejects_symbol_sequence_regression_and_side_fields_that_disagree_with_indicator():
    time = "040000000000001"
    gone = ("", "0", "0")
    first = bolo_row("XLF", time, 3, "L", bid=gone, offer=gone)
    duplicate = {**first, "Sequence Number": "2"}
    with pytest.raises(ValueError, match="sequence did not advance"):
        list(publication_batches([first, duplicate], audit.NYSE_SESSION))
    contradiction = {**first, "BOLO Indicator": "D"}
    with pytest.raises(ValueError, match="Unchanged CTA Bid contains a side update"):
        list(publication_batches([contradiction], audit.NYSE_SESSION))


def test_exact_offer_join_uses_national_price_and_the_matching_message_state():
    time, end = "040000000000001", "040000000000002"
    cleared = ("", "0", "0")
    odd_lots = [
        bolo_row("A", time, 1, "B", offer=("P", "99.99", "5")),
        bolo_row("A", time, 2, "D", offer=cleared),
        bolo_row("A", end, 3, "B", offer=("P", "99.50", "5")),
    ]
    quote = {
        "Symbol": "A",
        "Time": time,
        "Source_Of_Quote": "C",
        "Exchange": "P",
        "National_BBO_Ind": "U",
        "Offer_Price": "100.20",
        "Offer_Size": "100",
    }
    quotes = [
        {**quote, "Sequence_Number": "1"},
        {**quote, "Sequence_Number": "2"},
        {**quote, "Sequence_Number": "3", "Time": end},
    ]
    national = [
        {
            **row,
            "Best_Offer_Price": "100.00",
            "Best_Offer_Size": "100",
            "Best_Offer_Exchange": "N",
        }
        for row in quotes
    ]
    report = offers.compare_offers(odd_lots, quotes, national, "A")
    assert report["counts"] == {
        "matched_message_with_both_offers": 1,
        "matched_message_without_both_offers": 1,
    }
    assert report["offer_differences"] == [
        {
            "published_at_utc": "2026-05-01T08:00:00.000000001+00:00",
            "sequence": 1,
            "national_minus_odd_lot_offer_cents": "1",
        }
    ]

    changed = [{**national[0], "Offer_Price": "100.50"}, *national[1:]]
    with pytest.raises(ValueError, match="disagree about the same message"):
        offers.compare_offers(odd_lots, quotes, changed, "A")


def test_alpaca_clock_join_withholds_conflicting_and_unsequenced_target_quotes():
    a, b, c, d = (f"04000000000000{index}" for index in range(1, 5))
    batches = list(
        publication_batches(
            [
                bolo_row("XLF", a, 1, "B", offer=("P", "99.90", "5")),
                bolo_row("XLF", b, 2, "B", offer=("P", "99.91", "5")),
                bolo_row("XLF", b, 3, "B", offer=("P", "99.92", "5")),
                bolo_row("XLF", c, 4, "B", offer=("P", "99.93", "5")),
                bolo_row("XLF", d, 5, "B", offer=("P", "99.94", "5")),
            ],
            audit.NYSE_SESSION,
        )
    )
    quote = {"bp": "99.80", "ap": "100", "bs": 100, "as": 100, "bx": "P", "ax": "N", "z": "B"}
    first, second, third, fourth = (batch.published_at for batch in batches)
    states = clocks.historical_quote_states(
        [
            (first, quote),
            (first, {**quote, "ap": "101"}),
            (second, quote),
            (third, {**quote, "bp": "100"}),
            (fourth, quote),
            (fourth, quote),
        ],
        "B",
    )
    report = clocks.compare_quote_clock(batches, states, "XLF")
    assert report["counts"] == {
        "cta_publications_in_window": 4,
        "exact_clock_matches": 4,
        "conflicting_alpaca_quotes": 1,
        "ambiguous_cta_message_sequence": 1,
        "alpaca_quote_unusable": 1,
        "unique_two_sided_clock_matches": 1,
        "matches_with_positive_odd_lot_offer_size": 1,
    }
    assert (
        report["historical_offer_differences"][0]["alpaca_offer_minus_odd_lot_offer_cents"] == "6"
    )
