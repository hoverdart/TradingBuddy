import json
import sys
from base64 import b64encode
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import observe_opening_fdic_margins as observer  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402

OPEN = datetime(2027, 2, 24, 14, 30, tzinfo=UTC)
MICROSECOND = timedelta(microseconds=1)
PRESS = "https://www.fdic.gov/news/press-releases/2027/fixture"
BRIEFING = "https://www.fdic.gov/news/speeches/2027/fixture"


def _response(url, started, text, status=200):
    body = f"<main>{text}</main>".encode()
    return {
        "url": url,
        "requested_at_utc": started.isoformat(),
        "received_at_utc": (started + MICROSECOND).isoformat(),
        "http_status": status,
        "error": None,
        "body": b64encode(body).decode(),
        "body_sha256": sha256(body).hexdigest(),
    }


def _attempt(available, *, unavailable=None, press_bp=1, briefing_bp=1, day="February 23, 2027"):
    start = available - timedelta(seconds=1)
    overview = _response(
        observer.overview_url(observer.EDITION),
        start,
        "<h2>Fourth Quarter 2026</h2>"
        f'<a href="{PRESS}">Press</a><a href="{BRIEFING}">Briefing</a>'
        "<p>The industry net interest margin was down 1 basis point.</p>",
    )
    responses = {"overview": overview}
    if unavailable == "overview":
        responses["overview"] = _response(overview["url"], start, "Not yet posted", status=404)
    else:
        date_element = f'<div class="news-date">{day}</div>'
        for role, url, bp in (("press", PRESS, press_bp), ("briefing", BRIEFING, briefing_bp)):
            direction = "up" if bp > 0 else "down"
            status = 503 if unavailable == role else 200
            responses[role] = _response(
                url,
                start + MICROSECOND,
                "<h1>FDIC Quarterly Banking Profile Fourth Quarter 2026</h1>"
                + date_element
                + f"<p>The industry net interest margin was {direction} {abs(bp)} basis points "
                "to 3.26 percent.</p>",
                status=status,
            )
    return {
        "scope": observer.SCOPE,
        "edition": observer.identifier(observer.EDITION),
        "mode": "scheduled",
        "started_at_utc": start.isoformat(),
        "responses": responses,
    }


def _publish(folder, monkeypatch, number, available, **settings):
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    path = folder / f"capture-{number}.json"
    publication.publish_timed_report(path, _attempt(available, **settings))
    return path


def test_staggered_responses_combine_at_publication_and_late_revision_cannot_change_opening(
    tmp_path, monkeypatch
):
    earlier = OPEN - timedelta(minutes=30)
    future = OPEN + timedelta(seconds=1)
    _publish(tmp_path, monkeypatch, 1, earlier, unavailable="briefing")
    _publish(tmp_path, monkeypatch, 2, OPEN, unavailable="press")
    _publish(tmp_path, monkeypatch, 3, future, day="February 24, 2027")

    before = observer.replay(tmp_path, observer.EDITION, OPEN - MICROSECOND)
    assert len(before["attempts"]) == 1
    assert before["latest"]["status"] == "incomplete"
    assert before["opening_status"] == "awaiting_verified_release_date"

    after = observer.replay(tmp_path, observer.EDITION, future)
    assert after["first_open_session_et"] == "2027-02-24"
    assert after["first_open_utc"] == OPEN.isoformat()
    assert after["opening_status"] == "verified"
    assert after["publisher_date_disagrees"]
    selected = after["candidate_at_open"]
    assert selected["facts"]["overview_disagrees"]
    assert selected["sources"]["press"]["available_at_utc"] == earlier.isoformat()
    assert selected["sources"]["briefing"]["available_at_utc"] == OPEN.isoformat()
    assert selected == observer.replay(tmp_path, observer.EDITION, OPEN)["candidate_at_open"]


def test_conflict_before_opening_withholds_previous_pair(tmp_path, monkeypatch):
    _publish(tmp_path, monkeypatch, 1, OPEN - timedelta(minutes=40))
    _publish(tmp_path, monkeypatch, 2, OPEN - timedelta(minutes=10), briefing_bp=-1)
    _publish(tmp_path, monkeypatch, 3, OPEN + MICROSECOND)
    report = observer.replay(tmp_path, observer.EDITION, OPEN + MICROSECOND)
    assert report["latest"]["status"] == "reconciled"
    assert report["opening_status"] == "unverified"
    assert report["candidate_at_open"] is None


def test_orphan_recovery_records_only_the_later_publication_time(tmp_path, monkeypatch):
    path = tmp_path / "orphan.json"
    path.write_text(json.dumps(_attempt(OPEN - timedelta(seconds=15))))
    assert not observer.replay(tmp_path, observer.EDITION, OPEN)["attempts"]
    recovered = OPEN + timedelta(seconds=2)
    monkeypatch.setattr(publication, "now_utc", lambda: recovered)
    observer.recover(tmp_path, observer.EDITION, recovered)
    assert not observer.replay(tmp_path, observer.EDITION, recovered - MICROSECOND)["attempts"]
    report = observer.replay(tmp_path, observer.EDITION, recovered)
    assert report["opening_status"] == "unverified"
    assert report["latest"]["status"] == "reconciled"
    assert report["latest"]["available_at_utc"] == recovered.isoformat()
    path.write_text("altered")
    with pytest.raises(ValueError, match="publication report checksum mismatch"):
        observer.replay(tmp_path, observer.EDITION, recovered)


def test_capture_readback_and_outside_window_requests(tmp_path, monkeypatch):
    attempt = _attempt(OPEN, unavailable="press")
    records = {value["url"]: value for value in attempt["responses"].values()}
    calls = []

    def request(url):
        calls.append(url)
        return records[url]

    monkeypatch.setattr(observer, "request", request)
    monkeypatch.setattr(observer, "now_utc", lambda: datetime(2027, 1, 31, 14, tzinfo=UTC))
    assert observer.capture(tmp_path, observer.EDITION) is None
    assert not calls
    clock = iter([observer.stamp(attempt["started_at_utc"]), OPEN])
    monkeypatch.setattr(observer, "now_utc", lambda: next(clock))
    monkeypatch.setattr(publication, "now_utc", lambda: OPEN)
    observer.capture(tmp_path, observer.EDITION)
    assert calls == [observer.overview_url(observer.EDITION), PRESS, BRIEFING]
    current = observer.replay(tmp_path, observer.EDITION, OPEN)
    assert current["attempts"][0]["sources"]["press"]["status"] == "http_unavailable"
    assert current["opening_status"] == "awaiting_verified_release_date"
