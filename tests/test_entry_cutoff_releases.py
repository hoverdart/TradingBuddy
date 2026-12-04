import base64
import json
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_employment_cutoffs as combined  # noqa: E402
import observe_entry_cutoff_releases as observer  # noqa: E402

MICHIGAN = "michigan_consumer_sentiment"
FED = "new_york_fed_supply_chain_pressure"
CENSUS = "census_business_formation"
DSGE = "new_york_fed_dsge"
MARK = observer.SOURCES[MICHIGAN].scheduled_at
SECOND = timedelta(seconds=1)
OLD_MICHIGAN = b"<h1>Final Results for November 2026</h1><td>Index of Consumer Sentiment</td>"
TARGET_MICHIGAN = OLD_MICHIGAN.replace(b"Final", b"Preliminary").replace(b"November", b"December")
WAITING_MICHIGAN = b'<div id="waiting">Please refresh your browser at 10:00 AM Eastern</div>'
TARGET_FED = b"Date,46327,46357\n31-Oct-2026,1,2\n30-Nov-2026,,3\n"
TARGET_FED_SHORT = b"Date,11/1/2026,12/1/2026\n30-Sep-97,1,2\n31-Oct-26,1,2\n30-Nov-26,,3\n"
TARGET_CENSUS = (
    b"<h4>FOR IMMEDIATE RELEASE: Friday, December 11, 2026</h4>"
    b"<span>Business Applications for November 2026, adjusted for seasonal variation</span>"
)
TARGET_DSGE = """
<div class="ts-blog-strap">December 11, 2026</div>
<div class="entry">
  <h2 class="ts-blog-article-title">
    <a href="https://libertystreeteconomics.newyorkfed.org/2026/12/the-new-york-fed-dsge-model-forecast-december-2026/">
      The New York Fed DSGE Model Forecast—December 2026
    </a>
  </h2>
</div>
""".encode()


def response(url, requested, received, body, *, status=200, error=None):
    return {
        "url": url,
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": status,
        "error": error,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }


def retain(root, source, record):
    requested = observer.stamp(record["requested_at_utc"])
    directory = root / source
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{requested:{observer.ATTEMPT_FORMAT}}.json"
    path.write_text(json.dumps(record))
    return path


def test_source_parsers_require_a_single_result_and_a_finite_current_vintage():
    assert observer.michigan_issue(TARGET_MICHIGAN) == {
        "reference_month": "2026-12-01",
        "stage": "preliminary",
    }
    with pytest.raises(ValueError, match="one survey issue"):
        observer.michigan_issue(OLD_MICHIGAN + TARGET_MICHIGAN)
    with pytest.raises(ValueError, match="table is absent"):
        observer.michigan_issue(b"<h1>Preliminary Results for December 2026</h1>")
    assert observer.supply_chain_issue(TARGET_FED) == {
        "reference_month": "2026-11-01",
        "vintage_label": "2026-12-01",
    }
    with pytest.raises(ValueError, match="month starts"):
        observer.supply_chain_issue(TARGET_FED.replace(b"46357", b"46327"))
    with pytest.raises(ValueError, match="current vintage observation"):
        observer.supply_chain_issue(TARGET_FED.replace(b",,3", b",,nan"))
    with pytest.raises(ValueError, match="increasing month ends"):
        observer.supply_chain_issue(TARGET_FED.replace(b"30-Nov-2026", b"29-Nov-2026"))


def test_receipt_clock_and_source_failures_are_independent(tmp_path):
    retain(
        tmp_path,
        MICHIGAN,
        response(observer.MICHIGAN, MARK - 3 * SECOND, MARK - 2 * SECOND, OLD_MICHIGAN),
    )
    retain(
        tmp_path,
        MICHIGAN,
        response(observer.MICHIGAN, MARK - SECOND, MARK + SECOND, TARGET_MICHIGAN),
    )
    retain(
        tmp_path,
        FED,
        response(observer.NEW_YORK_FED, MARK - SECOND, MARK, b"outage", status=503),
    )
    retain(
        tmp_path,
        FED,
        response(observer.NEW_YORK_FED, MARK + SECOND, MARK + 2 * SECOND, TARGET_FED),
    )
    at_cutoff = observer.audit(tmp_path, MARK)["sources"]
    assert at_cutoff[MICHIGAN]["first_target_observation"] is None
    assert [item["status"] for item in at_cutoff[MICHIGAN]["observations"]] == ["previous_issue"]
    assert at_cutoff[FED]["first_target_observation"] is None
    assert at_cutoff[FED]["observations"][0]["http_status"] == 503
    after = observer.audit(tmp_path, MARK + 2 * SECOND)["sources"]
    assert (
        after[MICHIGAN]["first_target_observation"]["received_at_utc"]
        == (MARK + SECOND).isoformat()
    )
    assert (
        after[FED]["first_target_observation"]["received_at_utc"] == (MARK + 2 * SECOND).isoformat()
    )


def test_new_york_fed_export_can_use_calendar_vintages_and_short_reference_years(tmp_path):
    assert observer.supply_chain_issue(TARGET_FED_SHORT) == observer.supply_chain_issue(TARGET_FED)
    with pytest.raises(ValueError, match="increasing month ends"):
        observer.supply_chain_issue(TARGET_FED_SHORT.replace(b"31-Oct-26", b"31-Oct-96"))
    with pytest.raises(ValueError):
        observer.supply_chain_issue(TARGET_FED_SHORT.replace(b"11/1/2026", b"46327"))

    retain(
        tmp_path,
        FED,
        response(observer.NEW_YORK_FED, MARK, MARK + SECOND, TARGET_FED_SHORT),
    )
    assert observer.audit_source(tmp_path, FED, MARK)["first_target_observation"] is None
    audit = observer.audit_source(tmp_path, FED, MARK + SECOND)
    assert audit["first_target_observation"]["received_at_utc"] == (MARK + SECOND).isoformat()
    assert audit["invalid_attempts"] == []


def test_michigan_publication_notice_is_visible_after_receipt_and_carries_no_issue(tmp_path):
    retain(
        tmp_path,
        MICHIGAN,
        response(observer.MICHIGAN, MARK - 4 * SECOND, MARK - 3 * SECOND, WAITING_MICHIGAN),
    )
    retain(
        tmp_path,
        MICHIGAN,
        response(observer.MICHIGAN, MARK, MARK + SECOND, TARGET_MICHIGAN),
    )
    assert observer.audit_source(tmp_path, MICHIGAN, MARK - 4 * SECOND)["observations"] == []

    cutoff = observer.audit_source(tmp_path, MICHIGAN, MARK)
    (notice,) = cutoff["observations"]
    assert notice["status"] == "publication_pending_notice"
    assert notice["publication_notice"] == "Please refresh your browser at 10:00 AM Eastern"
    assert "reference_month" not in notice
    assert cutoff["first_target_observation"] is None
    assert cutoff["invalid_attempts"] == []

    later = observer.audit_source(tmp_path, MICHIGAN, MARK + SECOND)
    assert later["first_target_observation"]["status"] == "target_observed"
    with pytest.raises(ValueError, match="ambiguous release notice"):
        observer.michigan_issue(WAITING_MICHIGAN + TARGET_MICHIGAN)
    with pytest.raises(ValueError, match="ambiguous release notice"):
        observer.michigan_issue(WAITING_MICHIGAN.replace(b"10:00", b"11:00"))


def test_pre_schedule_target_and_damaged_later_receipt(tmp_path):
    source = observer.NEW_YORK_FED
    early = response(source, MARK - 2 * SECOND, MARK - SECOND, TARGET_FED)
    retain(tmp_path, FED, early)
    late = response(source, MARK, MARK + SECOND, TARGET_FED)
    late["body_sha256"] = "wrong"
    retain(tmp_path, FED, late)

    as_of = observer.audit_source(tmp_path, FED, MARK)
    assert as_of["observations"][0]["status"] == "target_before_schedule"
    assert as_of["first_target_observation"] is None
    assert as_of["invalid_attempts"] == []
    later = observer.audit_source(tmp_path, FED, MARK + SECOND)
    assert later["first_target_observation"] is None
    assert "checksum mismatch" in later["invalid_attempts"][0]["reason"]


def test_future_http_receipt_cannot_expose_invalid_request_metadata(tmp_path):
    record = response("https://example.com/", MARK, MARK + SECOND, TARGET_MICHIGAN)
    retain(tmp_path, MICHIGAN, record)
    earlier = observer.audit_source(tmp_path, MICHIGAN, MARK)
    assert earlier["observations"] == earlier["invalid_attempts"] == []
    later = observer.audit_source(tmp_path, MICHIGAN, MARK + SECOND)
    assert "request or receipt provenance disagrees" in later["invalid_attempts"][0]["reason"]


def test_capture_keeps_the_exact_source_response_and_hash(tmp_path, monkeypatch):
    original = response(observer.MICHIGAN, MARK, MARK + SECOND, TARGET_MICHIGAN)
    monkeypatch.setattr(observer, "request", {observer.MICHIGAN: original}.__getitem__)
    existing = observer.capture(tmp_path, MICHIGAN)
    assert json.loads(existing.read_bytes()) == original
    assert observer.capture(tmp_path, MICHIGAN) == existing
    observation = observer.replay(existing, MICHIGAN, MARK + SECOND)
    assert observation["receipt_sha256"] == sha256(existing.read_bytes()).hexdigest()


def test_comparison_publisher_parsers_check_title_dates_and_official_link():
    assert observer.census_issue(TARGET_CENSUS) == {
        "reference_month": "2026-11-01",
        "issue_date": "2026-12-11",
    }
    with pytest.raises(ValueError, match="one issue date"):
        observer.census_issue(TARGET_CENSUS + TARGET_CENSUS)
    assert observer.dsge_issue(TARGET_DSGE) == {
        "edition_month": "2026-12-01",
        "issue_date": "2026-12-11",
    }
    with pytest.raises(ValueError, match="link disagrees"):
        observer.dsge_issue(
            TARGET_DSGE.replace(b"libertystreeteconomics.newyorkfed.org", b"example.com")
        )
    with pytest.raises(ValueError, match="date disagrees"):
        observer.dsge_issue(TARGET_DSGE.replace(b"December 11, 2026", b"November 11, 2026"))


def test_comparison_receipts_use_separate_release_clocks_and_session(tmp_path):
    release_census = observer.SOURCES[CENSUS]
    release_dsge = observer.SOURCES[DSGE]
    quote_cutoff = release_census.scheduled_at
    dsge_mark = release_dsge.scheduled_at
    retain(
        tmp_path,
        CENSUS,
        response(release_census.url, dsge_mark, dsge_mark + SECOND, TARGET_CENSUS),
    )
    retain(
        tmp_path,
        CENSUS,
        response(release_census.url, quote_cutoff - SECOND, quote_cutoff + SECOND, TARGET_CENSUS),
    )
    retain(
        tmp_path,
        DSGE,
        response(release_dsge.url, dsge_mark, dsge_mark + SECOND, TARGET_DSGE),
    )
    as_of = observer.audit(tmp_path, quote_cutoff, observer.COMPARISON)
    assert as_of["entry_cutoff_utc"] == quote_cutoff.isoformat()
    assert set(as_of["sources"]) == {CENSUS, DSGE}
    assert as_of["sources"][CENSUS]["observations"][0]["status"] == "target_before_schedule"
    assert as_of["sources"][CENSUS]["first_target_observation"] is None
    assert as_of["sources"][DSGE]["scheduled_at_utc"] == dsge_mark.isoformat()
    assert (
        as_of["sources"][DSGE]["first_target_observation"]["received_at_utc"]
        == (dsge_mark + SECOND).isoformat()
    )
    after = observer.audit(tmp_path, quote_cutoff + SECOND, observer.COMPARISON)["sources"]
    assert (
        after[CENSUS]["first_target_observation"]["received_at_utc"]
        == (quote_cutoff + SECOND).isoformat()
    )


def test_combined_report_keeps_release_entry_and_audit_cutoffs_separate(tmp_path):
    comparison = observer.COMPARISON.isoformat()
    directory = tmp_path / observer.ARCHIVE / comparison
    dsge = observer.SOURCES[DSGE]
    received = dsge.scheduled_at + SECOND
    retain(directory, DSGE, response(dsge.url, dsge.scheduled_at, received, TARGET_DSGE))

    before_entry = combined.entry_publication_context(tmp_path, received)[comparison]
    assert before_entry[DSGE]["at_scheduled_release"]["first_target_observation"] is None
    assert before_entry[DSGE]["at_entry"]["status"] == "pending"
    assert before_entry[DSGE]["at_audit"]["first_target_observation"]["status"] == "target_observed"

    at_entry = combined.entry_publication_context(tmp_path, observer.SOURCES[CENSUS].scheduled_at)[
        comparison
    ]
    assert at_entry[DSGE]["at_entry"]["first_target_observation"]["received_at_utc"] == (
        received.isoformat()
    )
