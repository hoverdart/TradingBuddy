import json
import sys
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import pytest

from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_forward_retrieval_cutoffs as retrieval  # noqa: E402
import check_forward_health as health  # noqa: E402
import collect_huber_active as active  # noqa: E402
import collect_huber_active_receipts as receipts  # noqa: E402
import observe_forward_snapshot_availability as observer  # noqa: E402
import opening_receipt_publication as timed  # noqa: E402
import recheck_huber_active_receipts as recheck  # noqa: E402

SESSION = date(2026, 12, 1)


class History:
    def __init__(self, *, interrupted=False):
        self.interrupted = interrupted

    def pages(self, kind, params):
        for index, (stamp, continuation) in enumerate(
            ((params["start"], "continuation"), (params["end"], None))
        ):
            if index and self.interrupted:
                raise OSError("network interrupted after page one")
            payload = {kind: {"XLF": [{"t": stamp}]}, "next_page_token": continuation}
            request = {**params, "page_token": "continuation"} if index else params
            yield Page(
                json.dumps(payload).encode(), payload, request, datetime.now(UTC).isoformat()
            )


@pytest.fixture
def due():
    day = str(SESSION)
    return schedule(day, day).close.iloc[0] + timedelta(minutes=20)


def test_receipts_bind_original_bytes_and_keep_legacy_receipts_unknown(tmp_path, due):
    legacy = tmp_path / "legacy"
    active.collect(legacy, due, History)
    assert receipts.audit(legacy, SESSION)["status"] == "retrieval_receipts_unknown"
    assert receipts.audit(legacy, SESSION)["archive_publication"]["status"] == "unrecorded"

    (report,) = receipts.collect(tmp_path, due, History)
    assert report == receipts.audit(tmp_path, SESSION)
    assert report["status"] == "verified"
    assert report["original_market_quote_receipt_times"] == "unknown"
    (attempt,) = report["matching_attempts"]
    assert not attempt["tape_present_at_start"]
    assert len(attempt["page_receipts_utc"]) == 2
    assert attempt["page_receipts_utc"] == sorted(attempt["page_receipts_utc"])
    publication = report["archive_publication"]
    assert publication["status"] == "verified" and publication["observation"] == "collection"
    assert publication["attempt"] == attempt["attempt"]
    assert publication["manifest_sha256"] == report["manifest_sha256"]
    assert publication["tape_sha256"] == report["tape_sha256"]
    assert receipts.utc_clock(publication["archive_observed_at_utc"]) >= receipts.utc_clock(
        attempt["page_receipts_utc"][-1]
    )
    for name in ("pages.gz", "manifest.json"):
        relative = active.ARCHIVE / str(SESSION) / name
        assert (legacy / relative).read_bytes() == (tmp_path / relative).read_bytes()

    assert receipts.collect(tmp_path, due, lambda: pytest.fail("duplicate fetch")) == []
    assert receipts.audit(tmp_path, SESSION) == report


@pytest.mark.parametrize("changed", [False, True])
def test_historical_recheck_retains_new_clocks_without_changing_source(tmp_path, due, changed):
    active.collect(tmp_path, due, History)
    folder = tmp_path / active.ARCHIVE / str(SESSION)
    original = [path.read_bytes() for path in (folder / "manifest.json", folder / "pages.gz")]

    class Rechecked(History):
        def pages(self, kind, params):
            for page in super().pages(kind, params):
                if changed:
                    payload = {**page.payload, "changed": True}
                    yield Page(
                        json.dumps(payload).encode(), payload, page.parameters, page.retrieved_at
                    )
                else:
                    yield page

    result = recheck.recheck(tmp_path, SESSION, due, Rechecked)
    assert result["recheck_status"] == ("different_response" if changed else "byte_for_byte_match")
    assert result["archived_page_count"] == result["rechecked_page_count"] == 2
    assert result["archive_publication"] == {"status": "unrecorded"}
    assert [
        path.read_bytes() for path in (folder / "manifest.json", folder / "pages.gz")
    ] == original
    if not changed:
        (match,) = result["matching_attempts"]
        assert match["tape_present_at_start"] and match["manifest_present_at_start"]
        assert match["attempt"] == result["recheck_attempt"]
        existing = recheck.recheck(tmp_path, SESSION, due, lambda: pytest.fail("repeated fetch"))
        assert existing["recheck_status"] == "matching_receipts_already_saved"


def test_historical_recheck_rejects_warmup_and_future_dates_before_fetching(tmp_path, due):
    for day in (date(2026, 11, 30), date(2026, 12, 2)):
        with pytest.raises(ValueError, match="registered active interval is not due"):
            recheck.recheck(tmp_path, day, due, lambda: pytest.fail("unexpected fetch"))


def test_retrieval_cutoff_hides_active_tape_until_bound_publication_is_visible(
    tmp_path, due, monkeypatch
):
    (report,) = receipts.collect(tmp_path, due, History)
    observed = receipts.utc_clock(report["archive_publication"]["archive_observed_at_utc"])
    before = observed - timedelta(microseconds=1)

    def unexpected_tape(*_):
        pytest.fail("Opened the active tape before a publication observation was visible")

    with monkeypatch.context() as waiting:
        waiting.setattr(receipts, "tape_identity", unexpected_tape)
        hidden = retrieval.audit(tmp_path, SESSION, before, include_active_publication=True)
        assert hidden["summary"]["active_tape_publication"] == {"after_audit_clock": 1}
        assert hidden["sessions"][str(SESSION)]["active_tape_publication"] == {
            "status": "after_audit_clock"
        }
        marker = tmp_path / receipts.ARCHIVE / str(SESSION) / receipts.PUBLICATION
        saved = marker.read_bytes()
        marker.unlink()
        legacy = retrieval.audit(tmp_path, SESSION, observed, include_active_publication=True)
        assert legacy["summary"]["active_tape_publication"] == {"unrecorded": 1}
        marker.write_bytes(saved)

    unrelated = tmp_path / receipts.ARCHIVE / str(SESSION) / "unrelated"
    unrelated.mkdir()
    (unrelated / "request.json").write_text("Invalid unrelated receipt")
    visible = retrieval.audit(tmp_path, SESSION, observed, include_active_publication=True)
    assert "active_tape_publication" not in visible["sessions"]["2026-11-30"]
    evidence = visible["sessions"][str(SESSION)]["active_tape_publication"]
    assert evidence["status"] == "after_scheduled_check"
    assert evidence["archive_observed_at_utc"] == observed.isoformat()
    assert evidence["tape_sha256"] == report["tape_sha256"]
    assert (
        evidence["terminal_http_page_received_at_utc"]
        == report["matching_attempts"][0]["page_receipts_utc"][-1]
    )

    linked_page = marker.parent / evidence["attempt"] / "page-000000.json"
    linked = json.loads(linked_page.read_bytes())
    linked_page.write_text(json.dumps({**linked, "body_sha256": "changed"}))
    tampered = retrieval.audit(tmp_path, SESSION, observed, include_active_publication=True)
    assert tampered["summary"]["active_tape_publication"] == {"unverified": 1}


def test_scheduled_observer_retains_a_separate_clock_for_active_tape_verification(
    tmp_path, due, monkeypatch
):
    (collected,) = receipts.collect(tmp_path, due, History)
    observed = receipts.utc_clock(collected["archive_publication"]["archive_observed_at_utc"])
    started = observed + timedelta(seconds=1)
    available = started + timedelta(seconds=1)
    monkeypatch.setattr(observer, "now_utc", lambda: available)
    monkeypatch.setattr(timed, "now_utc", lambda: available)

    hidden = observer.record(tmp_path, SESSION, "manual", observed - timedelta(microseconds=1))
    (earlier,) = hidden["observations"].values()
    assert earlier["active_tape_publication"] == {"status": "after_audit_clock"}
    assert hidden["verified_snapshot_versions"]["active_tape"] == {}

    report = observer.record(tmp_path, SESSION, "manual", started)
    (verified,) = report["verified_snapshot_versions"]["active_tape"].values()
    assert verified["archive_observed_at_utc"] == observed.isoformat()
    assert verified["first_verification_available_at_utc"] == available.isoformat()
    assert verified["tape_sha256"] == collected["tape_sha256"]
    assert (
        verified["terminal_http_page_received_at_utc"]
        == collected["matching_attempts"][0]["page_receipts_utc"][-1]
    )
    assert not verified["verification_available_by_scheduled_check"]
    hidden = observer.audit(tmp_path, SESSION, available - timedelta(microseconds=1))
    assert hidden["observations"] == {}
    assert observer.audit(tmp_path, SESSION, available) == report


def test_independent_active_verification_can_bind_tape_without_original_receipts(
    tmp_path, due, monkeypatch
):
    active.collect(tmp_path, due, History)
    folder = tmp_path / active.ARCHIVE / str(SESSION)
    manifest = (folder / "manifest.json").read_bytes()
    tape = folder / "pages.gz"
    original = tape.read_bytes()
    started = observer.scheduled_check(SESSION) + timedelta(days=1)
    available = started + timedelta(seconds=1)
    monkeypatch.setattr(observer, "now_utc", lambda: available)
    monkeypatch.setattr(timed, "now_utc", lambda: available)

    report = observer.record(tmp_path, SESSION, "manual", started, verify_active_archive=True)
    (observation,) = report["observations"].values()
    assert observation["active_tape_publication"] == {"status": "unrecorded"}
    (verified,) = report["verified_snapshot_versions"]["active_tape_integrity"].values()
    assert verified == {
        "status": "verified",
        "manifest_sha256": receipts.sha256(manifest).hexdigest(),
        "tape_sha256": receipts.sha256(original).hexdigest(),
        "page_count": 2,
        "quote_count_before_expiry": 1,
        "first_verification_available_at_utc": available.isoformat(),
        "verification_available_by_scheduled_check": False,
        "verification_observation": observer.receipt_name("manual", started),
    }
    assert report["verified_snapshot_versions"]["active_tape"] == {}
    assert (
        observer.audit(tmp_path, SESSION, available - timedelta(microseconds=1))["observations"]
        == {}
    )
    assert observer.audit(tmp_path, SESSION, available) == report
    assert tape.read_bytes() == original
    assert (folder / "manifest.json").read_bytes() == manifest
    assert receipts.audit(tmp_path, SESSION)["status"] == "retrieval_receipts_unknown"

    tape.write_bytes(original + b"changed")
    retry = available + timedelta(seconds=1)
    available = retry + timedelta(seconds=1)
    failed = observer.record(tmp_path, SESSION, "manual", retry, verify_active_archive=True)
    attempt = failed["observations"][observer.receipt_name("manual", retry)]
    assert attempt["active_tape_integrity"]["status"] == "invalid"
    assert (verified,) == tuple(
        failed["verified_snapshot_versions"]["active_tape_integrity"].values()
    )


def test_interrupted_receipts_remain_distinct_from_the_completed_retry(tmp_path, due):
    with pytest.raises(OSError, match="network interrupted"):
        receipts.collect(tmp_path, due, lambda: History(interrupted=True))
    assert receipts.audit(tmp_path, SESSION)["status"] == "archive_pending"
    evidence = tmp_path / receipts.ARCHIVE / str(SESSION)
    (partial,) = evidence.glob("*/page-*.json")
    original = partial.read_bytes()

    (report,) = receipts.collect(tmp_path, due, History)
    assert report["status"] == "verified"
    assert partial.read_bytes() == original
    assert len(list(evidence.glob("*/request.json"))) == 2
    (attempt,) = report["matching_attempts"]
    assert attempt["attempt"] != partial.parent.name

    retained = evidence / attempt["attempt"] / "page-000000.json"
    record = json.loads(retained.read_bytes())
    retained.write_text(json.dumps({**record, "body_sha256": "different"}))
    assert receipts.audit(tmp_path, SESSION)["status"] == "no_matching_attempt"


def test_retry_after_tape_publication_records_the_later_retrieval_separately(
    tmp_path, due, monkeypatch
):
    publish = active.publish

    def interrupted(*_):
        raise OSError("manifest interrupted")

    monkeypatch.setattr(active, "publish", interrupted)
    with pytest.raises(OSError, match="manifest interrupted"):
        receipts.collect(tmp_path, due, History)
    path = tmp_path / active.ARCHIVE / str(SESSION) / "pages.gz"
    original = path.stat().st_ino

    monkeypatch.setattr(active, "publish", publish)
    (report,) = receipts.collect(tmp_path, due, History)
    assert path.stat().st_ino == original
    assert [item["tape_present_at_start"] for item in report["matching_attempts"]] == [False, True]
    assert report["archive_publication"]["attempt"] == report["matching_attempts"][-1]["attempt"]


def test_completed_tape_without_publication_receipt_can_recover_without_refetching(
    tmp_path, due, monkeypatch
):
    retain = receipts.retain_publication

    def interrupted(*_):
        raise OSError("publication receipt interrupted")

    monkeypatch.setattr(receipts, "retain_publication", interrupted)
    with pytest.raises(OSError, match="publication receipt interrupted"):
        receipts.collect(tmp_path, due, History)
    assert receipts.audit(tmp_path, SESSION)["archive_publication"]["status"] == "unrecorded"

    monkeypatch.setattr(receipts, "retain_publication", retain)
    (recovered,) = receipts.collect(tmp_path, due, lambda: pytest.fail("duplicate fetch"))
    publication = recovered["archive_publication"]
    assert publication["status"] == "verified" and publication["observation"] == "recovery"
    assert recovered == receipts.audit(tmp_path, SESSION)
    assert receipts.collect(tmp_path, due, lambda: pytest.fail("duplicate fetch")) == []

    marker = tmp_path / receipts.ARCHIVE / str(SESSION) / receipts.PUBLICATION
    raw = json.loads(marker.read_bytes())
    marker.write_text(json.dumps({**raw, "archive_observed_at_utc": due.isoformat()}))
    report = receipts.audit(tmp_path, SESSION)
    assert report["status"] == "verified"
    assert report["archive_publication"] == {"status": "unverified"}


def test_byte_cap_retains_received_page_metadata_without_claiming_a_tape(
    tmp_path, due, monkeypatch
):
    monkeypatch.setattr(active, "LIMIT", 1)
    (report,) = receipts.collect(tmp_path, due, History)
    assert report["status"] == "exceeds_limit"
    assert report["archive_publication"] == {"status": "not_applicable"}
    assert list((tmp_path / receipts.ARCHIVE / str(SESSION)).glob("*/page-000000.json"))
    assert not (tmp_path / active.ARCHIVE / str(SESSION) / "pages.gz").exists()


@pytest.mark.parametrize(
    ("evidence", "expected"),
    [
        ("none", "1 unknown"),
        ("initial", "1 with a match from before publication"),
        ("later", "1 matched later only"),
        ("conflict", "1 unmatched"),
        ("invalid", "1 invalid"),
        ("invalid_transport", "1 invalid"),
    ],
)
def test_health_distinguishes_fetch_provenance_from_tape_integrity(
    tmp_path, due, capsys, evidence, expected
):
    if evidence == "initial":
        receipts.collect(tmp_path, due, History)
    else:
        active.collect(tmp_path, due, History)
    if evidence in {"later", "conflict", "invalid", "invalid_transport"}:
        manifest = tmp_path / active.ARCHIVE / str(SESSION) / "manifest.json"
        params = json.loads(manifest.read_bytes())["params"]
        client = receipts.ReceiptClient(tmp_path, History())
        list(client.pages("quotes", params))
        (path,) = (tmp_path / receipts.ARCHIVE / str(SESSION)).glob("*/page-000000.json")
        if evidence == "conflict":
            record = json.loads(path.read_bytes())
            path.write_text(json.dumps({**record, "body_sha256": "different"}))
        elif evidence == "invalid":
            path.write_text("invalid json")
        elif evidence == "invalid_transport":
            request = path.parent / "request.json"
            record = json.loads(request.read_bytes())
            request.write_text(json.dumps({**record, "transport": "unknown"}))

    status = health.archive_status(tmp_path, due)
    output = capsys.readouterr().out
    assert status["huber-account-active"] is True
    assert "Active intervals (optional): 1/1 verified" in output
    assert expected in output
    assert "Original market reception remains unknown." in output
    if evidence == "initial":
        assert "archive publication (1 due): 1 observed after collection" in output
    elif evidence in {"invalid", "invalid_transport"}:
        assert "0 unrecorded, 1 unverified" in output
    else:
        assert "1 unrecorded, 0 unverified" in output
