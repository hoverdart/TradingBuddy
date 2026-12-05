import base64
import importlib
import json
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def eia(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_eia_crude_inventory")


DAY = date(2026, 12, 9)
INVENTORY = json.dumps(
    {
        "Commercial Crude Oil Stocks (Excluding SPR)<sup>1</sup> (thousand barrels)": [
            {
                "label": "United States",
                "data_points": {
                    "12/4/26": "410,000",
                    "11/27/26": "419,000",
                    "week-on-week change": "-9,001",
                    "12/5/25": "400,000",
                },
            }
        ],
    }
).encode()
EDITION = (
    b"Release_Date,Date,Region,Sourcekey,Value,Suppression_Flag\n"
    b"2026-12-09,2026-11-27,U.S.,WCESTUS1,419000.0,\n"
    b"2026-12-09,2026-12-04,U.S.,WCESTUS1,410000.0,\n"
)


def receipt(eia, role, body, clock):
    return {
        "url": eia.endpoint(eia.FILES[role]),
        "redirect_endpoint": eia.redirect_endpoint(eia.FILES[role]),
        "requested_at_utc": clock.isoformat(),
        "received_at_utc": (clock + timedelta(seconds=1)).isoformat(),
        "http_status": 200,
        "error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode("ascii"),
    }


def test_requires_matching_current_editions_and_keeps_the_reported_change(eia):
    assert (
        eia.source_inventory(INVENTORY, EDITION, DAY)["published_change_thousand_barrels"] == -9001
    )
    with pytest.raises(ValueError, match="different release date"):
        eia.source_inventory(INVENTORY, EDITION.replace(b"2026-12-09", b"2026-12-02"), DAY)
    with pytest.raises(ValueError, match="levels disagree"):
        eia.source_inventory(INVENTORY, EDITION.replace(b"410000.0", b"410001.0"), DAY)
    with pytest.raises(ValueError, match="expected week"):
        eia.source_inventory(INVENTORY.replace(b"12/4/26", b"12/11/26"), EDITION, DAY)


def test_public_redirect_is_followed_without_retaining_the_signed_query(eia, monkeypatch):
    filename = eia.FILES["inventory"]
    target = eia.redirect_endpoint(filename) + "?Policy=test-token"
    requests = []

    def get(url, **kwargs):
        requests.append(url)
        assert kwargs["allow_redirects"] is False
        if url == eia.endpoint(filename):
            return SimpleNamespace(status_code=302, headers={"Location": target}, content=b"")
        return SimpleNamespace(status_code=200, headers={}, content=INVENTORY)

    monkeypatch.setattr(eia.requests, "get", get)
    result = eia.request_file(filename)
    assert requests == [eia.endpoint(filename), target]
    assert result["redirect_endpoint"] == eia.redirect_endpoint(filename)
    assert "test-token" not in json.dumps(result)
    target = "https://unrelated.example/wpsr_html.json"
    assert eia.request_file(filename)["error"] == "unexpected_redirect"
    assert requests[-1] == eia.endpoint(filename)


def test_replay_admits_only_published_attempts_and_retains_later_changes(
    eia, monkeypatch, tmp_path
):
    publications = importlib.import_module("opening_receipt_publication")
    start = eia.scheduled_at(DAY)
    first = start + timedelta(minutes=1)
    second = start + timedelta(minutes=6)
    folder = tmp_path.resolve()

    for name, clock, should_be_stale, inventory in (
        ("stale", first, True, INVENTORY),
        ("initial", first + timedelta(seconds=5), False, INVENTORY),
        ("revised", second, False, INVENTORY.replace(b"-9,001", b"-9,000")),
    ):
        available = clock + timedelta(seconds=4)
        monkeypatch.setattr(publications, "now_utc", lambda available=available: available)
        csv_body = EDITION.replace(b"2026-12-09", b"2026-12-02") if should_be_stale else EDITION
        eia.publish_timed_report(
            folder / f"{name}.json",
            {
                "scope": eia.SCOPE,
                "release_date_et": str(DAY),
                "mode": "scheduled",
                "started_at_utc": clock.isoformat(),
                "responses": {
                    "inventory": receipt(eia, "inventory", inventory, clock),
                    "edition": receipt(eia, "edition", csv_body, clock + timedelta(seconds=2)),
                },
            },
        )

    last_stale_cutoff = first + timedelta(seconds=9, microseconds=-1)
    stale = eia.replay(folder, DAY, last_stale_cutoff)
    assert [row["status"] for row in stale["attempts"]] == ["unverified_edition"]
    assert stale["first_verified"] is None
    at_boundary = eia.replay(folder, DAY, first + timedelta(seconds=9))
    assert at_boundary["first_verified"]["facts"]["published_change_thousand_barrels"] == -9001
    assert at_boundary["latest_verified"] == at_boundary["first_verified"]
    after_revision = eia.replay(folder, DAY, second + timedelta(seconds=4))
    assert after_revision["changed_since_first"] is True
    assert after_revision["first_verified"] == at_boundary["first_verified"]
    assert after_revision["latest_verified"]["facts"]["published_change_thousand_barrels"] == -9000


def test_recovery_marks_current_availability_and_refuses_changed_bytes(eia, monkeypatch, tmp_path):
    publications = importlib.import_module("opening_receipt_publication")
    started = eia.scheduled_at(DAY) + timedelta(minutes=1)
    recovered = started + timedelta(days=1)
    monkeypatch.setattr(publications, "now_utc", lambda: recovered)
    folder = tmp_path.resolve()
    path = folder / "interrupted.json"
    path.write_text(
        json.dumps(
            {
                "scope": eia.SCOPE,
                "release_date_et": str(DAY),
                "mode": "scheduled",
                "started_at_utc": started.isoformat(),
                "responses": {
                    "inventory": receipt(eia, "inventory", INVENTORY, started),
                    "edition": receipt(eia, "edition", EDITION, started + timedelta(seconds=2)),
                },
            }
        )
    )
    assert eia.replay(folder, DAY, recovered)["attempts"] == []
    eia.recover(folder, DAY, recovered)
    assert eia.replay(folder, DAY, recovered - timedelta(microseconds=1))["attempts"] == []
    assert (
        eia.replay(folder, DAY, recovered)["first_verified"]["available_at_utc"]
        == recovered.isoformat()
    )
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="publication report checksum mismatch"):
        eia.replay(folder, DAY, recovered)
