import base64
import sys
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import nfci_release_source as publisher  # noqa: E402
import observe_opening_nfci_risk as observer  # noqa: E402


def receipt(url, body, when, *, status=200, headers=None):
    return {
        "url": url,
        "requested_at_utc": when.isoformat(),
        "received_at_utc": when.isoformat(),
        "http_status": status,
        "headers": headers or {},
        "error": None,
        "body": base64.b64encode(body).decode(),
        "body_sha256": sha256(body).hexdigest(),
    }


def publisher_receipts(when, *, suffix_etag='"batch"', final_row=b"12/04/2026,0,0,0.25,0,0,0\n"):
    header = (",".join(publisher.FIELDS) + "\n").encode().ljust(publisher.PREFIX_BYTES, b"p")
    rows = b"11/27/2026,0,0,0.10,0,0,0\n" + final_row
    tail = b"p" * (publisher.SUFFIX_BYTES - len(rows) - 1) + b"\n" + rows
    return {
        "prefix": {
            **receipt(
                publisher.CHICAGO_CSV,
                header,
                when,
                status=206,
                headers={
                    "Content-Range": f"bytes 0-{publisher.PREFIX_BYTES - 1}/1000",
                    "ETag": '"batch"',
                },
            ),
            "range_requested": publisher.PREFIX,
        },
        "suffix": {
            **receipt(
                publisher.CHICAGO_CSV,
                tail,
                when,
                status=206,
                headers={
                    "Content-Range": f"bytes {1000 - publisher.SUFFIX_BYTES}-999/1000",
                    "ETag": suffix_etag,
                },
            ),
            "range_requested": publisher.SUFFIX,
        },
    }


def test_publisher_requires_same_object_and_friday_order():
    current = publisher_receipts(observer.RELEASE)
    rows = publisher.publisher_rows(
        current["prefix"], current["suffix"], observer.CUTOFF, observer.START, observer.EXPECTED
    )
    assert rows[observer.EXPECTED] == Decimal("0.25")

    mixed = publisher_receipts(observer.RELEASE, suffix_etag='"new"')
    with pytest.raises(ValueError, match="one complete object version"):
        publisher.publisher_rows(
            mixed["prefix"], mixed["suffix"], observer.CUTOFF, observer.START, observer.EXPECTED
        )

    unordered = publisher_receipts(observer.RELEASE, final_row=b"11/20/2026,0,0,0.25,0,0,0\n")
    with pytest.raises(ValueError, match="Unexpected or unordered Friday"):
        publisher.publisher_rows(
            unordered["prefix"],
            unordered["suffix"],
            observer.CUTOFF,
            observer.START,
            observer.EXPECTED,
        )


def test_sources_use_separate_cutoff_clocks_and_compare_first_observed_values(
    monkeypatch, tmp_path
):
    before = observer.CUTOFF - timedelta(seconds=1)
    clocks = iter((before, observer.CUTOFF, observer.CUTOFF))
    monkeypatch.setattr(observer, "now_utc", lambda: next(clocks))
    monkeypatch.setattr(observer, "publisher_responses", lambda: publisher_receipts(before))
    observer.capture(tmp_path, "before_cutoff", "chicago_fed")

    review = datetime(2026, 12, 9, 15, 14, tzinfo=UTC)
    monkeypatch.setattr(observer, "now_utc", lambda: review)
    monkeypatch.setattr(
        observer,
        "request",
        lambda url: receipt(url, b"observation_date,NFCIRISK_20261209\n2026-12-04,0.25\n", review),
    )
    observer.capture(tmp_path, "review", "alfred")

    hidden = observer.audit(tmp_path, before)
    assert hidden["sources"]["chicago_fed"]["attempts"] == {}
    at_cutoff = observer.audit(tmp_path, observer.CUTOFF)
    assert at_cutoff["sources"]["chicago_fed"]["expected_week_visible_by_cutoff"]
    assert at_cutoff["sources"]["alfred"]["attempts"] == {}
    final = observer.audit(tmp_path, review)
    assert final["first_observed_values_agree"] is True
    assert final["sources"]["alfred"]["first_expected_week_at_utc"] == review.isoformat()
    assert not final["sources"]["alfred"]["expected_week_visible_by_cutoff"]


def test_review_captures_only_sources_that_missed_cutoff(monkeypatch, tmp_path):
    early = datetime(2026, 12, 9, 13, 38, tzinfo=UTC)
    late = datetime(2026, 12, 9, 15, 14, tzinfo=UTC)
    assert observer.due_slot(early.replace(hour=14, minute=52)) == "before_cutoff"
    assert observer.due_slot(late.replace(day=10)) is None
    monkeypatch.setattr(observer, "now_utc", lambda: early)
    monkeypatch.setattr(observer, "publisher_responses", lambda: publisher_receipts(early))
    observer.capture(tmp_path, "after_release", "chicago_fed")

    monkeypatch.setattr(observer, "now_utc", lambda: late)
    monkeypatch.setattr(
        observer, "publisher_responses", lambda: pytest.fail("Timely source requested again")
    )
    monkeypatch.setattr(observer, "request", lambda url: receipt(url, b"", late, status=503))
    result = observer.observe(tmp_path, "run-due", late)
    assert result["slot"] == "review"
    sources = result["opening"]["sources"]
    assert list(sources["chicago_fed"]["attempts"]) == ["after_release"]
    assert sources["alfred"]["attempts"]["review"]["status"] == "unverified"
