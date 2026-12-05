import base64
import json
import sys
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_finra_next_session_inputs as matched  # noqa: E402
import audit_finra_short_sale_volume as finra  # noqa: E402
import observe_finra_short_sale_volume as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402


def receipt(url, body, now, status=200):
    return {
        "url": url,
        "body": base64.b64encode(body).decode(),
        "body_sha256": sha256(body).hexdigest(),
        "requested_at_utc": now.isoformat(),
        "received_at_utc": (now + timedelta(milliseconds=500)).isoformat(),
        "http_status": status,
        "error": None,
    }


def test_finra_catalog_marks_an_additional_link_for_the_exact_trade_date():
    slots, _ = observer.schedule_observation()
    start = slots["after_finra_deadline"]
    extra = observer.CANONICAL.removesuffix(".txt") + "_updated.txt"
    wrong_day = extra.replace("20261207", "20261208")
    extra_digit = extra.replace("20261207", "202612070")
    wrong_folder = extra.replace("/daily/", "/daily/subfolder/")
    untrusted_host = extra.replace("cdn.finra.org", "example.com")
    body = "".join(
        f'<a href="{url}">FINRA file</a>'
        for url in (observer.CANONICAL, extra, wrong_day, extra_digit, wrong_folder, untrusted_host)
    ).encode()
    summary = observer.catalog_evidence(
        receipt(observer.CATALOG_URL, body, start), start + timedelta(seconds=1)
    )
    assert summary["canonical_listed"]
    assert summary["additional_file_links"] == [extra]


def test_finra_next_open_uses_publication_clock_and_retains_catalog_failure(tmp_path, monkeypatch):
    slots, reference = observer.schedule_observation()
    first, last = "after_finra_deadline", "before_next_open"
    assert reference.isoformat() == "2026-12-08T14:30:00+00:00"
    assert slots[last].isoformat() == "2026-12-08T14:25:00+00:00"
    assert observer.due_slot(slots, slots[last] + observer.MINUTE) is None
    for slot, records, available in (
        (
            first,
            ["20261207|XLF|1|0|2|Q", "20261207|SPY|1|0|3|Q"],
            slots[first] + timedelta(seconds=3),
        ),
        (last, ["20261207|XLF|3|0|4|Q"], reference),
    ):
        start = slots[slot]
        body = "\n".join((finra.HEADER, *records, str(len(records)))).encode()
        payload = {
            "trade_date_et": observer.TRADE_DATE.isoformat(),
            "slot": slot,
            "file": receipt(observer.CANONICAL, body, start),
            "catalog": receipt(observer.CATALOG_URL, b"busy", start + timedelta(seconds=1), 429),
        }
        monkeypatch.setattr(publication, "now_utc", lambda available=available: available)
        publication.publish_timed_report(observer.slot_path(tmp_path, slot), payload)
    before = observer.audit(tmp_path, reference - timedelta(microseconds=1))
    assert before["attempts"][last]["status"] == "missing_publication"
    at_open = observer.audit(tmp_path, reference)
    assert at_open["attempts"][last]["status"] == "verified_file"
    assert at_open["attempts"][first]["catalog"]["http_status"] == 429
    assert at_open["latest_verified_file_before_open"] == first
    assert at_open["verified_file_versions_before_open"] == 1
    assert at_open["both_symbols_covered_in_latest_before_open"]
    checked = reference + timedelta(minutes=40)
    monkeypatch.setattr(
        matched, "iex_opening", lambda *_: {"bar_cutoff_outcome": matched.OPENING_GRID_AVAILABLE}
    )
    ready = matched.audit(tmp_path, checked)
    assert all(row["both_arms_have_common_inputs"] for row in ready["symbols"].values())
    monkeypatch.setattr(
        matched,
        "iex_opening",
        lambda *_: {"bar_cutoff_outcome": "opening_bars_unavailable_at_cutoff"},
    )
    late = matched.audit(tmp_path, checked)
    assert not any(row["both_arms_have_common_inputs"] for row in late["symbols"].values())


def test_finra_captures_separate_publication_clocks_for_catalog_linked_files(tmp_path, monkeypatch):
    slots, reference = observer.schedule_observation()
    slot = "before_next_open"
    start = slots[slot]
    base_clock = start + timedelta(seconds=3)
    linked = observer.CANONICAL.removesuffix(".txt") + "_updated.txt"
    late = observer.CANONICAL.removesuffix(".txt") + "_updated-2.txt"
    broken = observer.CANONICAL.removesuffix(".txt") + "_updated-3.txt"
    paths = [observer.CANONICAL, observer.CATALOG_URL, *sorted((linked, late, broken))]
    observed_urls = []
    catalog = "".join(f'<a href="{url}">Updated</a>' for url in (linked, late, broken))
    body = f"{finra.HEADER}\n20261207|XLF|3.125|0.125|4.500|Q\n1".encode()

    def request(url, *, headers):
        assert headers == observer.HEADERS
        index = len(observed_urls)
        observed_urls.append(url)
        if url == observer.CATALOG_URL:
            return receipt(url, catalog.encode(), start + timedelta(seconds=index))
        if url == broken:
            return receipt(url, b"not found", start + timedelta(seconds=index + 2), status=404)
        delay = index + 2 if url != observer.CANONICAL else index
        return receipt(url, body, start + timedelta(seconds=delay))

    clocks = {
        observer.slot_path(tmp_path, slot): base_clock,
        observer.linked_path(tmp_path, slot, linked): base_clock + timedelta(seconds=4),
        observer.linked_path(tmp_path, slot, late): reference,
        observer.linked_path(tmp_path, slot, broken): base_clock + timedelta(seconds=3),
    }
    original_publish = publication.publish_timed_report

    def publish_on_clock(path, payload):
        monkeypatch.setattr(publication, "now_utc", lambda: clocks[path])
        original_publish(path, payload)

    def now():
        # The native run begins before the slot's receipts and ends after they all publish.
        return reference if len(observed_urls) == len(paths) else start + timedelta(seconds=10)

    monkeypatch.setattr(observer, "request", request)
    monkeypatch.setattr(observer, "now_utc", now)
    monkeypatch.setattr(observer, "publish_timed_report", publish_on_clock)
    report = observer.capture(tmp_path)
    assert observed_urls == paths
    attempt = report["attempts"][slot]
    assert attempt["linked_files"][broken]["status"] == "http_unavailable"
    assert attempt["linked_files"][late]["status"] == "verified_file"
    (version,) = report["verified_linked_versions_before_open"]
    assert version["url"] == linked
    assert version["reported_rows"]["XLF"] == {
        "short_volume": "3.125",
        "short_exempt_volume": "0.125",
        "total_volume": "4.500",
        "reporting_facilities": ["Q"],
    }
    before_linked = observer.audit(
        tmp_path, clocks[observer.linked_path(tmp_path, slot, linked)] - timedelta(microseconds=1)
    )
    assert before_linked["latest_verified_file_before_open"] == slot
    assert before_linked["attempts"][slot]["linked_files"][linked] == {"status": "not_captured"}
    assert before_linked["verified_linked_versions_before_open"] == []

    checked = reference + timedelta(minutes=40)
    monkeypatch.setattr(
        matched, "iex_opening", lambda *_: {"bar_cutoff_outcome": matched.OPENING_GRID_AVAILABLE}
    )
    paired = matched.audit(tmp_path, checked)
    # Both receipts for the same bytes are kept, while the known late and failed files
    # leave the matching observations unresolved at the pre-open source cutoff.
    (version,) = paired["finra_versions"].values()
    assert {source["url"] for source in version["sources"]} == {observer.CANONICAL, linked}
    assert paired["finra_as_of_utc"] == (reference - timedelta(microseconds=1)).isoformat()
    assert paired["catalog_links_without_verified_file"] == sorted((late, broken))
    assert paired["symbols"]["XLF"]["status"] == "consistent_observed_share"
    assert not paired["symbols"]["XLF"]["both_arms_have_common_inputs"]


def test_matched_finra_context_distinguishes_exact_ratios_missing_and_zero_totals():
    def rows(short, total):
        return {"rows": {"XLF": {"short_volume": short, "total_volume": total}}}

    first = rows("1.125", "4.5")
    revisions = {"a": first, "b": rows("2.25", "9")}
    same = matched.observed_share(revisions, "XLF")
    assert same["status"] == "consistent_observed_share"
    assert (
        same["by_version"]["a"]
        == same["by_version"]["b"]
        == {
            "status": "available",
            "short_share_numerator": 1,
            "short_share_denominator": 4,
        }
    )
    assert matched.observed_share(revisions, "SPY")["status"] == "incomplete_observed_versions"
    zero = matched.observed_share({"a": first, "b": rows("0", "0")}, "XLF")
    assert zero["by_version"]["b"] == {"status": "zero_total_volume"}
    assert zero["status"] == "incomplete_observed_versions"
    changed = matched.observed_share({"a": first, "b": rows("2.250001", "9")}, "XLF")
    assert changed["status"] == "conflicting_observed_shares"


def test_matched_inputs_require_visible_and_reproduced_opening_verification(tmp_path, monkeypatch):
    session = observer.NEXT_SESSION
    opening, deadline = matched.opening_bounds(session, minutes=matched.MODEL_MINUTES)
    available = deadline + timedelta(seconds=2)
    manifest = json.dumps({"finished_at": deadline.isoformat()}).encode()
    digest = sha256(manifest).hexdigest()
    replay = {"manifest_sha256": digest}
    monkeypatch.setattr(
        matched.opening_stream, "opening_capture", lambda *_: (tmp_path, manifest, None)
    )
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(tmp_path / "verification.json", replay)
    with monkeypatch.context() as unseen:
        unseen.setattr(
            matched.opening_stream,
            "read_attempt",
            lambda *_a, **_k: pytest.fail("unpublished verification"),
        )
        before = matched.iex_opening(
            tmp_path, session, available - timedelta(microseconds=1), opening, deadline
        )
        assert before == {"status": "not_verified", "reason": "verification_not_observed"}
    monkeypatch.setattr(matched.opening_stream, "read_attempt", lambda *_a, **_k: (replay, []))
    monkeypatch.setattr(
        matched.opening_stream, "cutoff_outcome", lambda *_: (matched.OPENING_GRID_AVAILABLE, 0)
    )
    admitted = matched.iex_opening(tmp_path, session, available, opening, deadline)
    assert admitted["manifest_sha256"] == digest
    assert admitted["verification_available_at_utc"] == available.isoformat()
    monkeypatch.setattr(matched.opening_stream, "read_attempt", lambda *_a, **_k: ({}, []))
    with pytest.raises(ValueError, match="disagrees with its capture"):
        matched.iex_opening(tmp_path, session, available, opening, deadline)
