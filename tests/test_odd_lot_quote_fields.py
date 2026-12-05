import base64
import sys
import zlib
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.research.cta_odd_lots import publication_batches

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_odd_lot_quote_fields as audit  # noqa: E402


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
