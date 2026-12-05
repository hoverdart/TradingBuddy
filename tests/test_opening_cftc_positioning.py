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
import opening_context_receipts as context  # noqa: E402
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


def dated_report(day, changes="-50"):
    return f"""<pre>
Traders in Financial Futures - Futures Only Positions as of {day:%B} {day.day}, {day.year}
{source.MARKET} ($50 X S&amp;P 500 INDEX)
CFTC Code #{source.CONTRACT}               Open Interest is 1,000
Positions
 0 0 0 0 0 0 200 300 0 0 0 0 0 0

Changes from: earlier reference date
 0 0 0 0 0 0 {changes} 20 0 0 0 0 0 0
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


def publish_comparison(
    path, monkeypatch, available, *, slot=None, platform="-50", dated="-50", unavailable=()
):
    day = observer.REFERENCE
    received = available - timedelta(seconds=2)
    created = received - timedelta(days=2)
    body = {
        "platform": json.dumps([platform_row(day, created, created, changes=platform)]).encode(),
        "dated_report": dated_report(day, changes=dated),
    }
    responses = {
        name: {
            "url": url,
            "http_status": 503 if name in unavailable else 200,
            "error": None,
            "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
            "received_at_utc": received.isoformat(),
            "body": base64.b64encode(body[name]).decode(),
            "body_sha256": sha256(body[name]).hexdigest(),
        }
        for name, url in observer.urls().items()
    }
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(
        path,
        {"scope": observer.SCOPE, "responses": responses, **({"slot": slot} if slot else {})},
    )


@pytest.mark.parametrize("changes", ["-50", "-51"])
def test_prospective_check_waits_for_publication_and_preserves_publisher_disagreement(
    tmp_path, monkeypatch, changes
):
    available = observer.CUTOFF
    path = tmp_path / "exports.json"
    publish_comparison(path, monkeypatch, available, platform=changes)
    assert observer.audit(path, available - timedelta(microseconds=1))["status"] == "pending"
    checked = observer.audit(path, available)
    assert checked["status"] == ("verified_by_cutoff" if changes == "-50" else "unverified")
    assert checked["sources"]["dated_report"]["values"]["published_long_change"] == -50


def test_opening_report_keeps_last_agreement_at_cutoff_across_late_revision(tmp_path, monkeypatch):
    day, cutoff = observer.OPENING, observer.CUTOFF
    path = observer.baseline_path(tmp_path)
    publish_comparison(path, monkeypatch, cutoff - timedelta(days=1))
    publish_comparison(
        path.with_name("before_cutoff.json"),
        monkeypatch,
        cutoff,
        slot="before_cutoff",
        platform="-60",
        dated="-60",
    )
    name = "cftc_equity_futures_positioning"
    assert name not in context.opening_context_status(
        tmp_path, day, context.CFTC_SCHEDULE_START - timedelta(microseconds=1)
    )
    assert name not in context.opening_context_status(tmp_path, day + timedelta(days=1), cutoff)
    earlier = context.opening_context_status(tmp_path, day, cutoff - timedelta(microseconds=1))
    assert earlier[name]["evidence"]["comparison"] == "baseline"
    at_cutoff = context.opening_context_status(tmp_path, day, cutoff)[name]
    assert at_cutoff["status"] == "verified_by_cutoff"
    assert at_cutoff["evidence"]["comparison"] == "before_cutoff"
    assert at_cutoff["evidence"]["sources"]["platform"]["values"]["published_long_change"] == -60
    reviewed_at = cutoff + timedelta(minutes=6)
    publish_comparison(
        path.with_name("after_cutoff.json"),
        monkeypatch,
        reviewed_at,
        slot="after_cutoff",
        platform="-70",
        dated="-70",
    )
    reviewed = context.opening_context_status(tmp_path, day, reviewed_at)[name]["evidence"]
    assert reviewed["comparison"] == "before_cutoff"
    assert (
        reviewed["attempts"]["after_cutoff"]["sources"]["platform"]["values"][
            "published_long_change"
        ]
        == -70
    )
    assert context.opening_context_status(tmp_path, day, cutoff)[name] == at_cutoff


@pytest.mark.parametrize(
    ("platform", "unavailable", "status"),
    [
        ("-51", (), "unverified"),
        ("-51", ("dated_report",), "unverified"),
        ("-50", ("dated_report",), "verified_by_cutoff"),
    ],
)
def test_cutoff_disagreement_withholds_old_comparison_but_plain_outage_does_not(
    tmp_path, monkeypatch, platform, unavailable, status
):
    cutoff = observer.CUTOFF
    path = observer.baseline_path(tmp_path)
    publish_comparison(path, monkeypatch, cutoff - timedelta(days=1))
    publish_comparison(
        path.with_name("before_cutoff.json"),
        monkeypatch,
        cutoff,
        slot="before_cutoff",
        platform=platform,
        unavailable=unavailable,
    )
    late = cutoff + timedelta(minutes=6)
    publish_comparison(path.with_name("after_cutoff.json"), monkeypatch, late, slot="after_cutoff")
    assert observer.audit(path, cutoff)["status"] == status
    assert observer.audit(path, late)["status"] == status
