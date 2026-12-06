import base64
import importlib
import json
from datetime import UTC, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

TICK = timedelta(microseconds=1)
ADVANCE_VALUES = {
    "inventory_current_millions": 1000,
    "inventory_prior_millions": 900,
    "inventory_month_change_percent": "11.1",
}
FULL_VALUES = {
    "inventory_current_millions": 1100,
    "inventory_prior_millions": 1050,
    "inventory_month_change_percent": "4.8",
    "sales_current_millions": 720,
    "sales_prior_millions": 750,
    "sales_month_change_percent": "-4.0",
}
ADVANCE_URL = "https://www.census.gov/econ/indicators/2026/advance_report2610.pdf"


@pytest.fixture
def publisher(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_wholesale_release")


def response(url, body, requested, received):
    return {
        "url": url,
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": 200,
        "error": None,
        "headers": {},
        "body": base64.b64encode(body).decode(),
        "body_sha256": sha256(body).hexdigest(),
    }


@pytest.fixture
def baseline(publisher, tmp_path, monkeypatch):
    publication = importlib.import_module("opening_receipt_publication")
    available = publisher.RELEASE.astimezone(UTC) - timedelta(days=1)
    retrieved = available - TICK
    calendar = b"""
    <table>
      <tr><td>Advance Economic Indicators Report (International Trade, Retail, &amp; Wholesale)</td>
        <td>November 27, 2026</td><td>8:30 AM</td><td>October 2026</td>
        <td>A202611270830</td><td>A202610</td></tr>
      <tr><td>Monthly Wholesale Trade: Sales and Inventories</td>
        <td>December 9, 2026</td><td>10:00 AM</td><td>October 2026</td>
        <td>A202612091000</td><td>A202610</td></tr>
    </table>
    """
    index = f'<a href="{ADVANCE_URL}">October 2026</a>'.encode()
    sources = {
        "calendar": (publisher.CALENDAR, calendar),
        "advance-index": (publisher.ADVANCE_INDEX, index),
        "advance-2026-10": (ADVANCE_URL, b"October advance fixture"),
    }
    folder = tmp_path.resolve() / "baselines"
    folder.mkdir()
    hashes = {}
    for name, (url, body) in sources.items():
        raw = json.dumps(response(url, body, retrieved - TICK, retrieved)).encode()
        (folder / f"{name}.json").write_bytes(raw)
        hashes[name] = sha256(raw).hexdigest()

    def source(name):
        url, body = sources[name]
        return {
            "url": url,
            "received_at_utc": retrieved.isoformat(),
            "body_sha256": sha256(body).hexdigest(),
            "last_modified_header": None,
        }

    def parse_pdf(body, month, scheduled, kind):
        if kind == "advance":
            assert body == b"October advance fixture"
            assert month == publisher.MONTH and scheduled == publisher.ADVANCE
            return ADVANCE_VALUES
        if body != b"October full fixture":
            raise ValueError("Stale wholesale PDF")
        assert kind == "full" and month == publisher.MONTH and scheduled == publisher.RELEASE
        return {"release_number": "CB26-001", **FULL_VALUES}

    monkeypatch.setattr(publisher, "parse_pdf", parse_pdf)
    monkeypatch.setattr(publisher, "corroborate_full", lambda *_: None)
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(
        folder / "baseline.json",
        {
            "edition": publisher.EDITION,
            "source_receipt_sha256": hashes,
            "advance": {
                **ADVANCE_VALUES,
                "status": "verified",
                "scheduled_at_utc": publisher.ADVANCE.astimezone(UTC).isoformat(),
                "original_publication_at_utc": None,
                "pdf": source("advance-2026-10"),
                "discovery": source("advance-index"),
                "local_archive_retrieved_by_utc": retrieved.isoformat(),
            },
        },
    )
    return folder, available


def test_wholesale_baseline_gates_source_reads_and_verifies_immutable_receipts(publisher, baseline):
    folder, available = baseline
    assert publisher.load_baseline(folder, available)["inventory_current_millions"] == 1000
    path = folder / "advance-2026-10.json"
    path.write_bytes(path.read_bytes() + b" ")
    assert publisher.load_baseline(folder, available - TICK) is None
    with pytest.raises(ValueError, match="receipt checksum mismatch"):
        publisher.load_baseline(folder, available)


@pytest.mark.parametrize("late_backup", [False, True])
def test_wholesale_pair_requires_current_and_timely_receipts(
    publisher, baseline, tmp_path, monkeypatch, late_backup
):
    publication = importlib.import_module("opening_receipt_publication")
    primary, backup = publisher.SLOTS.values()
    clock = primary

    def get(url, **_):
        nonlocal clock
        requested = clock
        pdf = url == publisher.CURRENT_PDF
        current = requested >= backup
        late = pdf and current and late_backup
        clock += timedelta(minutes=2) if late else TICK
        body = b"October full fixture" if current else b"September full fixture"
        return response(url, body if pdf else b"HTML release fixture", requested, clock)

    monkeypatch.setattr(publisher, "request", get)
    monkeypatch.setattr(publication, "now_utc", lambda: clock + TICK)
    folder = tmp_path.resolve() / "scheduled"
    baseline_folder, _ = baseline
    assert not publisher.run_due(folder, primary - TICK)
    assert publisher.run_due(folder, primary)
    first = publisher.replay(folder, baseline_folder, clock + TICK)["attempts"]["plus-1m"]
    assert first["status"] == "unverified_edition"
    assert set(first["receipt_sha256"]) == {"current-html", "current-pdf"}
    assert "revision" not in first
    clock = backup
    assert publisher.run_due(folder, backup)
    before = publisher.replay(folder, baseline_folder, clock)["attempts"]["plus-6m"]
    assert before == {"status": "capture_unpublished"}
    after = publisher.replay(folder, baseline_folder, clock + TICK)["attempts"]["plus-6m"]
    if late_backup:
        assert after["status"] == "late_receipts"
        assert "revision" not in after
    else:
        assert after["status"] == "verified"
        assert after["available_at_utc"] == (clock + TICK).isoformat()
        assert after["revision"] == {
            "inventory_change_millions": 100,
            "prior_inventory_change_millions": 150,
            "inventory_month_change_percentage_points": "-6.3",
        }


def test_market_readout_checks_release_availability_at_each_minute(publisher):
    market = importlib.import_module("observe_wholesale_market")
    slot = market.plan()
    assert slot["launch_utc"] == "2026-12-09T15:02:00+00:00"
    assert slot["capture_deadline_utc"] == "2026-12-09T15:25:45+00:00"
    assert slot["symbols"] == ["XLI", "SPY"]
    first, backup = publisher.SLOTS.values()
    observed = {"plus-1m": (first + TICK, (1,)), "plus-6m": (backup + TICK, (2,))}
    assert market.publisher_at(observed, first)["verified_pairs"] == []
    assert market.publisher_at(observed, backup) == {
        "verified_pairs": ["plus-1m"],
        "published_values_disagree": False,
    }
    assert market.publisher_at(observed, backup + TICK) == {
        "verified_pairs": ["plus-1m", "plus-6m"],
        "published_values_disagree": True,
    }
