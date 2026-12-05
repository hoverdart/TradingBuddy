import sys
from io import BytesIO
from pathlib import Path
from struct import pack_into

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_cta_native_trade_revisions as native  # noqa: E402
from databento_pcap_prefix import PCAP_HEADER, PCAP_RECORD, packets  # noqa: E402


def test_same_day_cancel_can_match_its_native_references_and_sequence():
    body = bytearray(139)
    body[:11] = b"SPY        "
    body[12:16] = b"   I"
    body[35] = ord("T")
    body[52] = ord("1")
    pack_into(">qII", body, 36, -5, 1_792_074_000, 750)
    decoded = native.revision_fields("TE", body, 10)
    assert decoded["prior_participant_reference"] == "0xfffffffffffffffb"
    assert decoded["participant_timestamp_2_utc"].endswith(".000000750+00:00")
    record = {**decoded, "reported_output_sequence": "_42", "capture_suffix": "b"}
    report = {"SPY": [{**record, "reported_transmission_time": "_09:35:00.000"}]}
    assert native.match_cxe(record, report)["status"] == "matched"
    assert native.match_cxe({**record, "reported_output_sequence": "_43"}, report)["status"] == (
        "unmatched"
    )
    assert native.match_cxe(record, {"SPY": report["SPY"] * 2})["status"] == "ambiguous"


def test_cxe_clock_evidence_preserves_identifier_disagreement():
    record = {
        "symbol": "VST",
        "capture_suffix": "a",
        "participant_code": "D",
        "participant_timestamp_2_utc": "2026-09-21T13:35:57.758941434Z",
        "revision": "cancel",
        "reported_output_sequence": "_42",
        "participant_reference": "0x000000000000000a",
        "prior_participant_reference": "0x0000000000000001",
        "trade_reporting_facility_code": "N",
        "sale_conditions": "   I",
        "prior_sale_conditions": "",
    }
    cxe = {
        **record,
        "participant": "FINRA",
        "reported_output_sequence": "_41",
        "participant_reference": "0x000000000000000b",
        "reported_transmission_time": "_09:35:57.758",
        "reported_timestamp_2": "_09/21/2026 09:35:57",
    }
    audit = native.match_cxe(record, {"VST": [cxe]})
    assert audit["status"] == "corroborated_by_reported_clock_and_fields"
    assert audit["different_identifier_fields"] == [
        "reported_output_sequence",
        "participant_reference",
    ]
    cxe["reported_transmission_time"] = "_09:35:57.759"
    assert native.match_cxe(record, {"VST": [cxe]})["status"] == "unmatched"


def test_prior_day_cancel_exposes_the_original_timestamp_from_its_body():
    body = bytearray(46)
    body[:11] = b"XLF        "
    body[12:16] = b"    "
    body[36] = ord("T")
    body[45] = ord("2")
    pack_into(">II", body, 37, 1_792_074_000, 8)
    decoded = native.revision_fields("PE", body, 10)
    assert decoded["revision"] == "error"
    assert decoded["prior_day_trade_time_utc"].endswith(".000000008+00:00")
    assert "prior_participant_reference" not in decoded


@pytest.mark.parametrize("partial_header", [True, False])
def test_full_pcap_requires_a_complete_final_packet(partial_header):
    header = PCAP_HEADER.pack(0xA1B23C4D, 2, 4, 0, 0, 262_144, 1)
    record = PCAP_RECORD.pack(1_792_074_000, 10, 100, 100)
    partial = record[:-1] if partial_header else record + b"\x00"
    assert list(packets(BytesIO(header + partial))) == []
    with pytest.raises(ValueError, match="partial packet"):
        list(packets(BytesIO(header + partial), allow_partial_tail=False))
