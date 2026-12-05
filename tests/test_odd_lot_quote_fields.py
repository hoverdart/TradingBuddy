import base64
import sys
import zlib
from hashlib import sha256
from pathlib import Path

import pytest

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
        "url": audit.NYSE_URL,
        "requested_at_utc": "2026-05-02T12:00:00Z",
        "received_at_utc": "2026-05-02T12:00:01Z",
        "http_status": 206,
        "range_requested": f"bytes=0-{last}",
        "headers": {"Content-Range": f"bytes 0-{last}/{audit.NYSE_COMPRESSED_BYTES}"},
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
