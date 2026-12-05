import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_treasury_curve as treasury  # noqa: E402
import observe_opening_treasury_curve as observer  # noqa: E402
from treasury_curve_source import BASE, CURRENT, CURRENT_XML, MANIFEST, RATE_TYPE  # noqa: E402


def feed(*rows, next_link=False):
    entries = []
    for day, two_year, ten_year in rows:
        entries.append(
            "<entry><content><m:properties>"
            f"<d:NEW_DATE>{day}T00:00:00</d:NEW_DATE>"
            f"<d:BC_2YEAR>{two_year}</d:BC_2YEAR>"
            f"<d:BC_10YEAR>{ten_year}</d:BC_10YEAR>"
            "</m:properties></content></entry>"
        )
    continuation = '<link rel="next" href="/more"/>' if next_link else ""
    return (
        '<feed xmlns="http://www.w3.org/2005/Atom" '
        'xmlns:d="http://schemas.microsoft.com/ado/2007/08/dataservices" '
        'xmlns:m="http://schemas.microsoft.com/ado/2007/08/dataservices/metadata">'
        + continuation
        + "".join(entries)
        + "</feed>"
    ).encode()


def test_coverage_requires_both_maturities_on_the_same_earlier_day():
    rows = treasury.treasury_rows(
        feed(
            ("2025-02-14", "1.0", "2.0"),
            ("2025-02-18", "1.0", ""),
            ("2025-02-19", "", "2.0"),
            ("2025-02-20", "1.0", "2.0"),
        ),
        date(2025, 2, 1),
    )
    tuesday, wednesday, thursday, friday = (date(2025, 2, day) for day in range(18, 22))
    result = treasury.coverage(
        [tuesday, wednesday, thursday, friday],
        {tuesday: date(2025, 2, 14), wednesday: tuesday, thursday: wednesday, friday: thursday},
        rows,
    )
    assert result["both_maturities_on_previous_equity_session"] == 2
    assert result["previous_equity_session_pairs_by_curve_inputs"] == {
        "before_six_week_bill": 1,
        "with_six_week_bill": 1,
    }
    assert result["openings_with_an_earlier_treasury_pair"] == 4
    assert result["calendar_exceptions"] == [
        {
            "opening_session_et": "2025-02-19",
            "previous_equity_session_et": "2025-02-18",
            "previous_equity_session_maturities_missing": ["10y"],
            "latest_earlier_treasury_pair_date": "2025-02-14",
        },
        {
            "opening_session_et": "2025-02-20",
            "previous_equity_session_et": "2025-02-19",
            "previous_equity_session_maturities_missing": ["2y"],
            "latest_earlier_treasury_pair_date": "2025-02-14",
        },
    ]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        (feed(("2025-02-18", "1", "2"), ("2025-02-18", "1", "2")), "duplicate"),
        (feed(("2025-03-03", "1", "2")), "Unexpected"),
        (feed(("2025-02-18", "1", "NaN")), "Invalid Treasury 10y"),
        (feed(("2025-02-18", "1", "2"), next_link=True), "unpaginated"),
    ],
)
def test_monthly_export_fails_closed_on_wrong_or_incomplete_response(body, error):
    with pytest.raises(ValueError, match=error):
        treasury.treasury_rows(body, date(2025, 2, 1))


def test_monthly_requests_stop_at_the_last_historical_month():
    months = list(treasury.month_starts(date(2025, 12, 20), date(2026, 2, 2)))
    assert [treasury.month_params(month)["field_tdr_date_value_month"] for month in months] == [
        "202512",
        "202601",
        "202602",
    ]


PUBLISHED = "2026-12-04T20:46:00Z"
OPENING = date(2026, 12, 7)
REQUIRED = date(2026, 12, 4)


def encode(value):
    return json.dumps(value).encode()


def artifacts(*, effective=REQUIRED, published=PUBLISHED, xml_two_year="1.0", update_manifest=None):
    current = encode(
        {
            "schema_version": 1,
            "render_mode": "rate_type",
            "legacy_type": RATE_TYPE,
            "rate_type": "par_yield_curve",
            "complete": True,
            "effective_date": effective.isoformat(),
            "published_at": published,
            "current": {"Date": effective.strftime("%m/%d/%Y"), "2 Yr": "1.0", "10 Yr": "2.0"},
        }
    )
    xml = feed((effective.isoformat(), xml_two_year, "2.0"))
    parts = {CURRENT: current, CURRENT_XML: xml}
    manifest = {
        "schema_version": 1,
        "pipeline": "dfu-rates-publisher",
        "manifest_path": MANIFEST,
        "complete": True,
        "effective_date": effective.isoformat(),
        "published_at": published,
        "artifacts": [
            {"path": path, "bytes": len(body), "sha256": sha256(body).hexdigest()}
            for path, body in parts.items()
        ],
    }
    if update_manifest is not None:
        update_manifest(manifest)
    return {**parts, MANIFEST: encode(manifest)}


def response_records(parts, received):
    return {
        path: {
            "url": f"{BASE}{path}",
            "requested_at_utc": (received - timedelta(seconds=1)).isoformat(),
            "received_at_utc": received.isoformat(),
            "http_status": 200,
            "error": None,
            "body_sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode(),
        }
        for path, body in parts.items()
    }


@pytest.mark.parametrize("delay", [timedelta(0), timedelta(microseconds=1)])
def test_observer_uses_verified_archive_time_at_opening_cutoff(monkeypatch, tmp_path, delay):
    cutoff = observer.opening_cutoff(OPENING)
    records = response_records(artifacts(), cutoff - timedelta(seconds=1))
    monkeypatch.setattr(observer, "request", lambda url: records[url.removeprefix(BASE)])
    monkeypatch.setattr(observer, "now_utc", lambda: cutoff + delay)
    observer.capture(tmp_path, "before_cutoff", OPENING, REQUIRED)
    result = observer.audit(tmp_path, OPENING, REQUIRED, cutoff)
    assert result["expected_pair_visible_by_cutoff"] is (not delay)
    late = observer.audit(tmp_path, OPENING, REQUIRED, cutoff + delay)
    assert late["first_verified_pair_at_utc"] == (cutoff + delay).isoformat()
    assert late["attempts"]["before_cutoff"]["status"] == "expected_pair"
    assert late["expected_pair_visible_by_cutoff"] is (not delay)


def test_wrong_treasury_date_is_distinct_from_unverified_release():
    cutoff = observer.opening_cutoff(OPENING)
    parts = artifacts(effective=date(2026, 12, 3))
    report = observer.inspect(response_records(parts, cutoff), cutoff, REQUIRED)
    assert report["status"] == "different_effective_date"
    assert report["effective_date"] == "2026-12-03"


def test_rejects_mixed_release_hashes_clocks_and_values():
    cutoff = observer.opening_cutoff(OPENING)
    versions = (
        (artifacts(xml_two_year="1.01"), "disagree on the pair"),
        (
            artifacts(
                update_manifest=lambda manifest: manifest.update(
                    published_at="2026-12-04T21:01:00Z"
                )
            ),
            "publication clocks disagree",
        ),
        ({**artifacts(), CURRENT_XML: b"modified XML"}, "does not match the manifest"),
        (
            artifacts(
                update_manifest=lambda manifest: manifest["artifacts"].append(
                    manifest["artifacts"][0]
                )
            ),
            "lacks a unique entry",
        ),
    )
    for parts, error in versions:
        report = observer.inspect(response_records(parts, cutoff), cutoff, REQUIRED)
        assert report["status"] == "unverified_release"
        assert error in report["error"]


def test_scheduled_windows_are_bounded_and_manual_archive_is_immutable(monkeypatch, tmp_path):
    at_opening = datetime(2026, 12, 7, 14, 45, tzinfo=UTC)
    assert observer.due_slot(at_opening) == "before_cutoff"
    assert observer.due_slot(at_opening.replace(hour=15, minute=12)) == "review"
    assert observer.due_slot(at_opening.replace(hour=15, minute=25)) is None
    assert observer.due_slot(at_opening.replace(day=14)) is None
    records = response_records(artifacts(), at_opening)
    monkeypatch.setattr(observer, "request", lambda url: records[url.removeprefix(BASE)])
    monkeypatch.setattr(observer, "now_utc", lambda: at_opening)
    observer.capture(tmp_path, "manual", OPENING, REQUIRED)
    responses = tmp_path / "manual.responses.json"
    responses.write_bytes(responses.read_bytes() + b" ")
    with pytest.raises(ValueError, match="archive checksum mismatch"):
        observer.audit(tmp_path, OPENING, REQUIRED, at_opening)


@pytest.mark.parametrize("expected", [True, False])
def test_review_uses_an_existing_timely_pair_or_records_a_late_one(monkeypatch, tmp_path, expected):
    before = datetime(2026, 12, 7, 14, 45, tzinfo=UTC)
    review = before.replace(hour=15, minute=12)
    priors = {OPENING: REQUIRED}
    folder = tmp_path / observer.ARCHIVE / OPENING.isoformat()
    effective = REQUIRED if expected else date(2026, 12, 3)
    early = response_records(artifacts(effective=effective), before)
    monkeypatch.setattr(observer, "request", lambda url: early[url.removeprefix(BASE)])
    monkeypatch.setattr(observer, "now_utc", lambda: before)
    observer.capture(folder, "before_cutoff", OPENING, REQUIRED)

    late = response_records(artifacts(), review)
    monkeypatch.setattr(observer, "request", lambda url: late[url.removeprefix(BASE)])
    monkeypatch.setattr(observer, "now_utc", lambda: review)
    observed = observer.observe(tmp_path, "run-due", None, priors, review)
    assert observed["opening"]["expected_pair_visible_by_cutoff"] is expected
    if expected:
        assert observed["attempt_status"] == "already_verified_by_cutoff"
        assert not (folder / "review.responses.json").exists()
    else:
        assert observed["attempt_status"] == "expected_pair"
        assert observed["opening"]["first_verified_pair_at_utc"] == review.isoformat()


def test_afternoon_samples_belong_to_next_opening_and_replay_only_visible_receipts(
    monkeypatch, tmp_path
):
    scheduled = datetime(2026, 12, 7, 20, 24, tzinfo=UTC)
    next_opening = observer.PRIOR_RELEASE_OPENING
    required = observer.PRIOR_RELEASE_DATE
    priors = observer.previous_sessions()
    assert priors[next_opening] == required
    assert observer.due_slot(scheduled) == "prior_1524"
    assert observer.due_slot(scheduled + timedelta(minutes=6)) is None
    assert observer.due_slot(scheduled + timedelta(days=1)) is None

    def run(start, parts):
        received = start + timedelta(seconds=2)
        available = received + timedelta(seconds=1)
        records = response_records(parts, received)
        monkeypatch.setattr(observer, "request", lambda url: records[url.removeprefix(BASE)])
        monkeypatch.setattr(observer, "now_utc", lambda: available)
        return observer.observe(tmp_path, "run-due", None, priors, start), available

    earlier, earlier_at = run(scheduled, artifacts())
    assert earlier["opening"]["opening_session_et"] == next_opening.isoformat()
    assert earlier["attempt_status"] == "different_effective_date"
    published = "2026-12-07T20:46:00Z"
    seen, seen_at = run(
        scheduled.replace(minute=55), artifacts(effective=required, published=published)
    )
    assert seen["opening"]["expected_pair_visible_by_cutoff"]
    assert seen["opening"]["first_verified_pair_at_utc"] == seen_at.isoformat()
    summary = seen["opening"]["prior_release_samples"]
    assert summary["last_verified_earlier_curve"]["available_at_utc"] == earlier_at.isoformat()
    assert summary["first_verified_expected_curve"]["slot"] == "prior_1555"
    assert summary["first_verified_expected_curve"]["publisher_timestamp_utc"] == (
        observer.stamp(published).isoformat()
    )
    folder = tmp_path / observer.ARCHIVE / next_opening.isoformat()
    assert not (tmp_path / observer.ARCHIVE / required.isoformat()).exists()
    assert observer.audit(folder, next_opening, required, earlier_at) == earlier["opening"]
    assert not observer.audit(folder, next_opening, required, earlier_at - timedelta(seconds=1))[
        "attempts"
    ]
