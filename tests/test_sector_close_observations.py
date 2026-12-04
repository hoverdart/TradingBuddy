import base64
import gzip
import hashlib
import sys
from pathlib import Path

import pytest

from tradingbuddy.data.snapshots import write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_sector_closes as closing  # noqa: E402


def page(symbol="XLC", day="Dec 03 2026", price="110.57"):
    return f"""
    <meta property="og:title" content="{symbol}: Select Sector fund">
    <section><h2>Fund Net Asset Value <span class="date">as of Dec 04 2026</span></h2></section>
    <section>
      <h2>Fund Market Price <span class="date">as of {day}</span></h2>
      <table>
        <tr><th>Bid/Ask Midpoint</th><td>$110.54</td></tr>
        <tr><th>Closing Price <span>Official closing price as reported by the Primary Listing
        Exchange.</span></th><td>${price}</td></tr>
      </table>
    </section>
    """.encode()


def record(body, time="2026-12-04T13:00:00Z", *, symbol="XLC"):
    return {
        "url": closing.fund_url(symbol),
        "requested_at_utc": "2026-12-04T12:59:59Z",
        "observed_at_utc": time,
        "status_code": 200,
        "transport_error": None,
        "sha256": hashlib.sha256(body).hexdigest(),
        "body_gzip": base64.b64encode(gzip.compress(body, mtime=0)).decode(),
    }


def test_issuer_close_uses_the_fund_market_date_and_explicit_price_definition():
    assert closing.official_close(page(price="1,100.57"), "XLC") == ("2026-12-03", "1100.57")
    with pytest.raises(ValueError, match="Wrong issuer fund identity"):
        closing.official_close(page(symbol="XLP"), "XLC")
    with pytest.raises(ValueError, match="Unverified meaning"):
        closing.official_close(page().replace(b"Official closing price", b"Last sale"), "XLC")
    with pytest.raises(ValueError, match="Unusable"):
        closing.official_close(page(price="0.00"), "XLC")


def test_close_requires_intact_response_and_a_completed_session():
    original = record(page())
    assert closing.observed_close(original, "XLC") == ("2026-12-03", "110.57")
    for day in ("Dec 04 2026", "Dec 05 2026"):
        with pytest.raises(ValueError, match="completed session"):
            closing.observed_close(record(page(day=day)), "XLC")
    with pytest.raises(ValueError, match="Changed issuer response"):
        closing.observed_close({**original, "sha256": "changed"}, "XLC")
    with pytest.raises(ValueError, match="Backward clock"):
        closing.observed_close({**original, "requested_at_utc": "2026-12-04T13:00:01Z"}, "XLC")


def test_audit_keeps_the_first_receipt_and_preserves_a_later_correction(tmp_path):
    archive = tmp_path / "quarantine" / "issuer"
    for index, (price, hour) in enumerate((("110.57", 13), ("110.57", 14), ("110.58", 15))):
        path = archive / "2026-12-04" / str(index) / "XLC.json"
        path.parent.mkdir(parents=True)
        write_json(path, record(page(price=price), f"2026-12-04T{hour}:00:00Z"))

    before = closing.audit(archive, closing.parse_time("2026-12-04T12:59:59Z"))
    assert before["funds_seen_by_session_et"] == {}
    at_cutoff = closing.audit(archive, closing.parse_time("2026-12-04T13:00:00Z"))
    assert at_cutoff["funds_seen_by_session_et"] == {"2026-12-03": 1}
    assert at_cutoff["versions"]["2026-12-03"]["XLC"][0]["available_at_utc"] == (
        "2026-12-04T13:00:00+00:00"
    )
    result = closing.audit(archive, closing.parse_time("2026-12-04T15:00:00Z"))
    assert result["successful_observations"] == 3
    assert [item["price"] for item in result["versions"]["2026-12-03"]["XLC"]] == [
        "110.57",
        "110.58",
    ]


def test_scheduled_windows_respect_early_closes_holidays_and_late_starts():
    parse = closing.parse_time
    assert closing.in_window(parse("2026-12-24T13:45:00Z"), "before-open")
    assert not closing.in_window(parse("2026-12-24T15:00:00Z"), "before-open")
    assert not closing.in_window(parse("2026-12-24T17:59:59Z"), "after-close")
    assert closing.in_window(parse("2026-12-24T18:00:00Z"), "after-close")
    assert not closing.in_window(parse("2026-12-25T23:15:00Z"), "after-close")
    assert not closing.in_window(parse("2027-01-07T23:15:00Z"), "after-close")
    assert closing.in_window(parse("2027-02-01T14:28:00Z"), "before-open", end=closing.SPY_END)
    assert not closing.in_window(parse("2027-02-02T14:28:00Z"), "before-open", end=closing.SPY_END)


def test_spy_official_close_uses_an_isolated_cohort(tmp_path):
    run = tmp_path / "2026-12-04" / "run"
    run.mkdir(parents=True)
    write_json(run / "SPY.json", record(page(symbol="SPY"), symbol="SPY"))
    cutoff = closing.parse_time("2026-12-04T14:32:00Z")
    result = closing.audit(tmp_path, cutoff, symbols=("SPY",))
    assert set(result["versions"]["2026-12-03"]) == {"SPY"}
    with pytest.raises(ValueError, match="Unexpected issuer observation partition"):
        closing.audit(tmp_path, cutoff)
