import base64
import sys
from datetime import date
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_iex_spread_units as spreads  # noqa: E402
import observe_cta_symbol_file as cta  # noqa: E402

HEADER = (
    b"Symbol,PrimaryListingMarketParticipantID,RoundLotSize,Test,MinimumPricingIncrementIndicator\n"
)
SYMBOLS = HEADER + b"SPY,P,40,0,1\nXLF,P,100,0,1\n"


def receipt(url, requested, received, body, code=200):
    return {
        "url": url,
        "requested_at_utc": requested,
        "received_at_utc": received,
        "http_status": code,
        "error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode("ascii"),
    }


def listing(*names):
    links = "".join(f'<a href="{name}">{name}</a>' for name in names)
    return f"<title>Index of /cta_symbol_files/</title>{links}".encode()


def test_cta_next_session_reference_waits_for_latest_listed_file_body(tmp_path):
    day = date(2026, 12, 4)
    legacy = "CTA.Symbol.File.20261204.csv"
    first = "CTA.Symbol.File.20261204.201729.csv"
    latest = "CTA.Symbol.File.20261204.203441.csv"
    root = tmp_path / cta.ARCHIVE / str(day)
    first_attempt = root / "first"
    later_attempt = root / "second"
    cta.publish(
        first_attempt / "listing.json",
        receipt(
            cta.DIRECTORY, "2026-12-05T01:18:00Z", "2026-12-05T01:18:01Z", listing(legacy, first)
        ),
    )
    cta.publish(
        first_attempt / f"{first}.http.json",
        receipt(cta.DIRECTORY + first, "2026-12-05T01:18:02Z", "2026-12-05T01:18:04Z", SYMBOLS),
    )
    cta.publish(
        later_attempt / "listing.json",
        receipt(
            cta.DIRECTORY, "2026-12-05T01:35:00Z", "2026-12-05T01:35:01Z", listing(legacy, latest)
        ),
    )
    cta.publish(
        later_attempt / f"{latest}.http.json",
        receipt(cta.DIRECTORY + latest, "2026-12-05T01:35:02Z", "2026-12-05T01:35:04Z", SYMBOLS),
    )

    early = cta.audit(tmp_path, day, cta.stamp("2026-12-05T01:18:04Z"))
    assert early["status"] == "verified"
    assert early["selected_filename"] == first
    assert early["intended_next_session_date_et"] == "2026-12-07"
    assert early["generated_at_utc"] == "2026-12-05T01:17:29+00:00"
    assert early["available_at_utc"] == "2026-12-05T01:18:04+00:00"
    assert early["symbols"]["SPY"]["round_lot_shares"] == 40
    waiting = cta.audit(tmp_path, day, cta.stamp("2026-12-05T01:35:03.999999Z"))
    assert waiting["status"] == "latest_file_unobserved"
    assert waiting["selected_filename"] == latest
    assert "symbols" not in waiting
    revised = cta.audit(tmp_path, day, cta.stamp("2026-12-05T01:35:04Z"))
    assert revised["status"] == "verified"
    assert revised["selected_filename"] == latest
    assert revised["symbols"] == early["symbols"]
    assert revised["file_receipt_sha256"] != early["file_receipt_sha256"]

    next_session = date(2026, 12, 7)
    reference, increments = spreads.opening_tick_reference(
        tmp_path, next_session, pd.Timestamp("2026-12-05T01:35:03.999999Z")
    )
    assert reference["status"] == "latest_file_unobserved"
    assert increments == {}
    reference, increments = spreads.opening_tick_reference(
        tmp_path, next_session, pd.Timestamp("2026-12-07T14:30:00Z")
    )
    assert reference["status"] == "verified"
    assert reference["cta_reference"]["file_receipt_sha256"] == revised["file_receipt_sha256"]
    assert increments == {"SPY": Decimal("0.01"), "XLF": Decimal("0.01")}


def test_spread_study_withholds_a_cta_file_received_after_open(tmp_path):
    next_session = date(2026, 12, 7)
    name = "CTA.Symbol.File.20261204.203441.csv"
    attempt = tmp_path / cta.ARCHIVE / "2026-12-04" / "late"
    cta.publish(
        attempt / "listing.json",
        receipt(cta.DIRECTORY, "2026-12-07T14:29:58Z", "2026-12-07T14:29:59Z", listing(name)),
    )
    cta.publish(
        attempt / f"{name}.http.json",
        receipt(
            cta.DIRECTORY + name, "2026-12-07T14:30:00Z", "2026-12-07T14:30:00.000001Z", SYMBOLS
        ),
    )
    reference, increments = spreads.opening_tick_reference(
        tmp_path, next_session, pd.Timestamp("2026-12-07T14:30:00Z")
    )
    assert reference["status"] == "latest_file_unobserved"
    assert increments == {}


def test_cta_reference_requires_unique_real_symbols_and_known_lot_sizes():
    assert cta.selected_symbols(SYMBOLS)["XLF"]["minimum_quote_increment_usd"] == "0.01"
    with pytest.raises(ValueError, match="Unresolved or duplicated"):
        cta.selected_symbols(SYMBOLS + b"XLF,P,100,0,1\n")
    with pytest.raises(ValueError, match="Unresolved or duplicated"):
        cta.selected_symbols(SYMBOLS.replace(b"40", b"20"))
    with pytest.raises(ValueError, match="missing a requested ETF"):
        cta.selected_symbols(HEADER + b"SPY,P,40,0,1\n")
