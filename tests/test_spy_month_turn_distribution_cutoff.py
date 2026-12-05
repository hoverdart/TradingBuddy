import base64
import json
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.data.snapshots import write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_sector_distributions as sponsor  # noqa: E402
import observe_spy_month_turn_distribution as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402


def response(requested, received, amount=None, *, status=200):
    def payment(ex_date, rate):
        return {
            "exDate": ex_date,
            "payableDate": "01/29/2027",
            "dividend": rate,
            "shortTeamCapital": "-",
            "longTeamCapital": "-",
        }

    rows = [payment("12/18/2026", "1.00")]
    if amount is not None:
        rows.append(payment("12/31/2026", amount))
    body = json.dumps(rows).encode() if status == 200 else b"temporarily unavailable"
    return {
        "url": sponsor.SOURCE,
        "request": sponsor.issuer_request("SPY"),
        "requested_at_utc": requested.isoformat(),
        "observed_at_utc": received.isoformat(),
        "status_code": status,
        "transport_error": None,
        "sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }


def publish_slot(root, monkeypatch, slot, record, available):
    source, output = observer.paths_for(root, slot)
    source.parent.mkdir(parents=True)
    write_json(source, record)
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(
        output, observer.envelope(slot, source.read_bytes(), available)
    )
    return source


@pytest.mark.parametrize(
    ("http_status", "expected"),
    [(200, "complete_response_without_declaration"), (503, "declaration_observed")],
)
def test_latest_complete_response_can_withdraw_a_declaration_but_an_outage_cannot(
    tmp_path, monkeypatch, http_status, expected
):
    first, second = observer.SLOTS.values()
    publish_slot(tmp_path, monkeypatch, "preclose-45", response(first, first, "0.25"), first)
    publish_slot(
        tmp_path, monkeypatch, "preclose-48", response(second, second, status=http_status), second
    )
    report = observer.audit(tmp_path, observer.CUTOFF)
    assert report["status_at_reference"] == expected
    selected = report["latest_usable_publication_before_reference"]
    assert (selected.get("declaration") is None) == (http_status == 200)
    assert len(report["attempts_visible_as_of"]) == 2


def test_pre_reference_http_receipt_with_late_publication_stays_outside_decision_view(
    tmp_path, monkeypatch
):
    cutoff = observer.CUTOFF
    first = observer.SLOTS["preclose-45"]
    assert (
        observer.audit(tmp_path, cutoff - timedelta(microseconds=1))["status_at_reference"]
        == "pending"
    )
    source = publish_slot(
        tmp_path, monkeypatch, "preclose-45", response(first, first, "0.30"), cutoff
    )
    before = observer.audit(tmp_path, cutoff - timedelta(microseconds=1))
    assert before["attempts_visible_as_of"] == []
    at_cutoff = observer.audit(tmp_path, cutoff)
    assert at_cutoff["status_at_reference"] == "no_usable_publication_before_reference"
    assert at_cutoff["latest_usable_publication_before_reference"] is None
    assert at_cutoff["attempts_visible_as_of"][0]["status"] == "declaration_observed"

    late = cutoff + timedelta(hours=3)
    later_source = source.parent.parent / "after-close" / "SPY.json"
    later_source.parent.mkdir()
    write_json(later_source, response(late, late, "0.31"))
    after = observer.audit(tmp_path, late)
    assert after["status_at_reference"] == at_cutoff["status_at_reference"]
    (revision,) = after["later_issuer_versions_by_http_receipt"]
    assert revision["issuer_record"]["exact_amount"] == "0.31"

    source.write_bytes(source.read_bytes() + b"\n")
    with pytest.raises(ValueError, match="differs from its archived response"):
        observer.audit(tmp_path, cutoff)


def test_capture_recovers_unpublished_response_without_a_second_request(tmp_path, monkeypatch):
    slot = "preclose-48"
    started = observer.SLOTS[slot]
    source, output = observer.paths_for(tmp_path, slot)
    source.parent.mkdir(parents=True)
    write_json(source, response(started, started, "0.10"))
    known_at = started + timedelta(seconds=1)

    def unexpected(symbol):
        pytest.fail(f"Unexpected second issuer request for {symbol}")

    monkeypatch.setattr(observer, "fetch_symbol", unexpected)
    monkeypatch.setattr(observer, "now_utc", lambda: known_at)
    monkeypatch.setattr(publication, "now_utc", lambda: known_at)
    assert observer.capture(tmp_path, slot)["status_at_reference"] == "declaration_observed"
    assert source.is_file() and publication.marker_for(output).is_file()
    assert observer.capture(tmp_path, slot) == observer.audit(tmp_path, known_at)
