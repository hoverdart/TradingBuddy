import base64
import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_employment_cutoffs as combined  # noqa: E402
import observe_employment_news_copy as observer  # noqa: E402

MARK = observer.anchor(observer.RELEASE)
SECOND = timedelta(seconds=1)
TARGET_PATH = "/newsroom/economicdata/empsit_12042026.pdf"
TARGET_URL = "https://www.dol.gov" + TARGET_PATH


def link_html(href):
    return f'<html><a href="{href}">Employment Situation</a></html>'.encode()


def response(url, requested, received, body, status=200):
    return {
        "url": url,
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": status,
        "error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }


def test_dol_index_matches_the_public_document_path():
    assert observer.index_document(link_html(TARGET_PATH)) == (TARGET_URL, date(2026, 12, 4))
    with pytest.raises(ValueError, match="outside the expected public document path"):
        observer.index_document(link_html(f"https://example.com{TARGET_PATH}"))
    with pytest.raises(ValueError, match="one Employment Situation document"):
        observer.index_document(link_html(TARGET_PATH) + link_html(TARGET_PATH.replace("04", "05")))


def test_first_page_requires_the_actual_month_heading_and_embargo_clock():
    previous = """
        Transmission of material in this news release is embargoed until USDL-26-1632
        8:30 a.m. (ET) Friday, November 6, 2026
        THE EMPLOYMENT SITUATION — OCTOBER 2026
        The Employment Situation for November 2026 is scheduled to be published in December.
    """
    month, stamp, issue = observer.header(previous)
    assert month == date(2026, 10, 1)
    assert stamp.isoformat() == "2026-11-06T08:30:00-05:00"
    assert issue == "USDL-26-1632"
    with pytest.raises(ValueError, match="embargo clock"):
        observer.header(previous.replace("(ET)", "(PT)"))


def test_index_link_cannot_make_a_late_copy_visible_before_its_receipt(tmp_path, monkeypatch):
    folder = tmp_path / observer.ARCHIVE / observer.RELEASE.isoformat()
    folder.mkdir(parents=True)
    index = response(observer.INDEX, MARK - SECOND, MARK, link_html(TARGET_PATH))
    copy = response(TARGET_URL, MARK, MARK + SECOND, b"%PDF-fixture")
    attempt = folder / f"{MARK - SECOND:%Y%m%dT%H%M%S%fZ}.json"
    attempt.write_text(json.dumps({"index": index, "pdf": copy}))
    future_attempt = folder / f"{MARK + SECOND:%Y%m%dT%H%M%S%fZ}.json"
    future_attempt.write_bytes(b"malformed")
    parsed = []

    def read_header(body):
        parsed.append(body)
        return date(2026, 11, 1), MARK.astimezone(observer.NEW_YORK), "USDL-26-1234"

    monkeypatch.setattr(observer, "pdf_header", read_header)
    early = observer.audit(folder, MARK)
    assert early["first_target_copy"] is None and early["invalid_attempts"] == []
    assert early["observations"][0]["status"] == "copy_not_observed"
    assert parsed == []
    at_receipt = observer.audit(folder, MARK + SECOND)
    assert len(at_receipt["invalid_attempts"]) == 1
    assert at_receipt["first_target_copy"]["copy_received_at_utc"] == (MARK + SECOND).isoformat()
    assert parsed == [b"%PDF-fixture"]

    audit = combined.audit(tmp_path, MARK + SECOND, include_dol_copy=True)
    assert audit["actual_bls_news_release_receipt"] == "unverified"
    assert audit["dol_post_release_copy"]["at_scheduled_release"] == early
    assert audit["dol_post_release_copy"]["at_audit"] == at_receipt
    assert "dol_post_release_copy" not in combined.audit(tmp_path, MARK + SECOND)


def test_capture_never_fetches_the_target_pdf_before_the_release_clock(tmp_path, monkeypatch):
    requested = MARK - SECOND
    calls = []

    def fake_request(url):
        calls.append(url)
        return response(url, requested, requested, link_html(TARGET_PATH))

    monkeypatch.setattr(observer, "request", fake_request)
    path = observer.capture(tmp_path)
    assert calls == [observer.INDEX]
    assert (
        observer.replay(path.read_bytes(), MARK)["status"] == "linked_document_outside_observation"
    )


def test_pdf_request_and_document_identity_have_to_match_the_index(monkeypatch):
    index = response(observer.INDEX, MARK, MARK, link_html(TARGET_PATH))
    copy = response(TARGET_URL, MARK, MARK + SECOND, b"%PDF-fixture")
    wrong = {**copy, "url": TARGET_URL.replace("1204", "1106")}
    with pytest.raises(ValueError, match="request or receipt provenance disagrees"):
        observer.replay(json.dumps({"index": index, "pdf": wrong}).encode(), MARK + SECOND)
    monkeypatch.setattr(
        observer,
        "pdf_header",
        lambda _: (date(2026, 10, 1), MARK.astimezone(observer.NEW_YORK), "ID"),
    )
    with pytest.raises(ValueError, match="scheduled study release"):
        observer.replay(json.dumps({"index": index, "pdf": copy}).encode(), MARK + SECOND)


def test_prior_index_view_ignores_later_pdf_metadata_and_combined_digest():
    index = response(observer.INDEX, MARK, MARK, link_html(TARGET_PATH))
    bad_url = response(TARGET_URL.replace("1204", "1106"), MARK, MARK + SECOND, b"%PDF-fixture")
    too_early = response(TARGET_URL, MARK - SECOND, MARK + SECOND, b"%PDF-fixture")
    index_only = observer.replay(json.dumps({"index": index, "pdf": None}).encode(), MARK)
    assert index_only["status"] == "copy_not_observed"
    assert "attempt_sha256" not in index_only

    for bad_copy in (bad_url, too_early):
        raw = json.dumps({"index": index, "pdf": bad_copy}).encode()
        assert observer.replay(raw, MARK) == index_only
        with pytest.raises(ValueError, match="request"):
            observer.replay(raw, MARK + SECOND)
