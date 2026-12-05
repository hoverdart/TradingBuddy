import base64
import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_cftc_positioning as history  # noqa: E402
import cftc_equity_positioning_source as source  # noqa: E402
import observe_opening_cftc_positioning as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402


def platform_row(day, created, updated, *, changes="-50"):
    return {
        "id": f"{day:%y%m%d}{source.CONTRACT}F",
        "market_and_exchange_names": source.MARKET,
        "cftc_contract_market_code": source.CONTRACT,
        source.CLOCK: f"{day}T00:00:00.000",
        "futonly_or_combined": "FutOnly",
        ":created_at": created.isoformat(),
        ":updated_at": updated.isoformat(),
        "open_interest_all": "1000",
        "lev_money_positions_long": "200",
        "lev_money_positions_short": "300",
        "change_in_lev_money_long": changes,
        "change_in_lev_money_short": "20",
    }


def dated_report(day):
    return f"""<pre>
Traders in Financial Futures - Futures Only Positions as of {day:%B} {day.day}, {day.year}
{source.MARKET} ($50 X S&amp;P 500 INDEX)
CFTC Code #{source.CONTRACT}               Open Interest is 1,000
Positions
 0 0 0 0 0 0 200 300 0 0 0 0 0 0

Changes from: earlier reference date
 0 0 0 0 0 0 -50 20 0 0 0 0 0 0
</pre>""".encode()


def test_archive_uses_updated_clock_and_a_monday_holiday_reference_keeps_friday_release():
    earlier, day = date(2025, 11, 4), date(2025, 11, 10)
    nominal = history.regular_release(day)
    assert nominal.isoformat() == "2025-11-14T20:30:00+00:00"
    updated = nominal + timedelta(weeks=4)
    body = json.dumps([platform_row(day, nominal, updated)]).encode()
    with pytest.raises(ValueError, match="Unexpected COT row timestamp"):
        source.report_rows(body, earlier, day, updated - timedelta(microseconds=1))
    row = source.report_rows(body, earlier, day, updated)[day]
    clocks = {earlier: nominal, day: source.stamp(row["api_row_updated_at_utc"])}
    assert history.latest_visible(clocks, updated - timedelta(microseconds=1)) == earlier
    assert history.latest_visible(clocks, updated) == day
    assert row["values"]["published_long_change"] == -50


@pytest.mark.parametrize("changes", ["-50", "-51"])
def test_prospective_check_waits_for_publication_and_preserves_publisher_disagreement(
    tmp_path, monkeypatch, changes
):
    day, cutoff = observer.REFERENCE, observer.CUTOFF
    available = cutoff
    received = available - timedelta(seconds=2)
    created = received - timedelta(days=2)
    body = {
        "platform": json.dumps([platform_row(day, created, created, changes=changes)]).encode(),
        "dated_report": dated_report(day),
    }
    responses = {
        name: {
            "url": url,
            "http_status": 200,
            "error": None,
            "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
            "received_at_utc": received.isoformat(),
            "body": base64.b64encode(body[name]).decode(),
            "body_sha256": sha256(body[name]).hexdigest(),
        }
        for name, url in observer.urls().items()
    }
    path = tmp_path / "exports.json"
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(path, {"scope": observer.SCOPE, "responses": responses})
    assert observer.audit(path, available - timedelta(microseconds=1))["status"] == "pending"
    checked = observer.audit(path, available)
    assert checked["status"] == ("verified_by_cutoff" if changes == "-50" else "unverified")
    assert checked["sources"]["dated_report"]["values"]["published_long_change"] == -50
