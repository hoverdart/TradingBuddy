import base64
import importlib
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_c27_release")


ADVISORY = "https://www.newyorkfed.org/newsevents/mediaadvisory/2027/0202-2027"
TITLE = "New York Fed to Release Q4 2026 Household Debt and Credit Report on February 9, 2027"
HEADLINE = f"<h1>{TITLE}</h1>".encode()
ANNOUNCEMENT = (
    b"<p>The New York Fed will release its Q4 2026 Household Debt and Credit Report on "
    b"Tuesday, February 9 at 10:30 AM ET.</p><p>The press call starts at 9:30 AM ET.</p>"
)
PRESS = b"""
<div class="ts-contact-info">February 9, 2027</div>
<p>Flow into Serious Delinquency (90 days or more delinquent)</p>
<table>
  <tr><th>Category</th><th>Q4 2025</th><th>Q4 2026</th></tr>
  <tr><td>Auto Loan Debt</td><td>2.90%</td><td>2.95%</td></tr>
  <tr><td>Credit Card Debt</td><td>6.99%</td><td>6.95%</td></tr>
</table>
<p>Rates represent annualized shares of balances transitioning into delinquency.</p>
"""


def advisory_index(known_link, extra=""):
    return (
        f'<table><tr><td class="dirColR"><a class="paraHeader" href="{known_link}">'
        f"Previous edition</a>{extra}</td></tr></table>"
    ).encode()


def test_only_the_publisher_index_and_consistent_advisory_establish_a_clock(observer):
    known = observer.KNOWN_ADVISORY
    assert observer.advisory_link(advisory_index(known)) is None
    with pytest.raises(ValueError, match="missing the last verified edition"):
        observer.advisory_link(advisory_index("/unrelated"))
    extra = f'<a class="paraHeader" href="https://example.org/advisory">{TITLE}</a>'
    with pytest.raises(ValueError, match="outside the dated NY Fed source"):
        observer.advisory_link(advisory_index(known, extra))
    _, clock = observer.parse_advisory(HEADLINE + ANNOUNCEMENT)
    assert clock.isoformat() == "2027-02-09T15:30:00+00:00"
    with pytest.raises(ValueError, match="does not corroborate"):
        observer.parse_advisory(HEADLINE + ANNOUNCEMENT.replace(b"February 9 at", b"February 8 at"))


def test_c27_scheduled_capture_replays_only_after_publication(observer, tmp_path, monkeypatch):
    publication = importlib.import_module("opening_receipt_publication")
    clock = observer.stamp("2027-02-02T15:30:00Z")
    monkeypatch.setattr(observer, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "now_utc", lambda: clock)
    extra = f'<a class="paraHeader" href="{ADVISORY}">{TITLE}</a>'
    release = observer.stamp("2027-02-09T15:30:00Z")
    press_url = "https://www.newyorkfed.org/newsevents/news/research/2027/20270209"
    pages = {
        observer.INDEX: advisory_index(observer.KNOWN_ADVISORY, extra),
        ADVISORY: HEADLINE + ANNOUNCEMENT,
        press_url: PRESS,
    }
    requested = []

    def request(url, *, headers):
        nonlocal clock
        assert headers == {"Cache-Control": "no-cache"}
        requested.append(url)
        body = pages[url]
        started = clock
        clock += timedelta(milliseconds=1)
        return {
            "url": url,
            "requested_at_utc": started.isoformat(),
            "received_at_utc": clock.isoformat(),
            "http_status": 200,
            "error": None,
            "body": base64.b64encode(body).decode(),
            "body_sha256": sha256(body).hexdigest(),
        }

    monkeypatch.setattr(observer, "request", request)
    root = tmp_path.resolve()
    receipt = observer.receipts.preflight(
        root, clock, observer.capture_advisory, observer.reconstruct_advisory
    )
    folder = observer.attempt(root, receipt["archive"])
    advisory = observer.read_advisory(folder, clock)
    assert advisory["scheduled_at_utc"] == release.isoformat()
    assert requested == [observer.INDEX, ADVISORY]

    clock = release - timedelta(microseconds=1)
    before = observer.observe(root, advisory, clock, collect=True)
    assert before["capture_status"] == "outside_capture_window"
    assert before["attempts"]["scheduled-release"] == {"status": "pending"}
    assert requested == [observer.INDEX, ADVISORY]

    clock = release
    captured = observer.observe(root, advisory, clock, collect=True)
    active = captured["attempts"]["scheduled-release"]
    assert active["rates_annualized_balance_share"]["auto_loans"]["current_percent"] == "2.95"
    assert active["advisory_report_sha256"] == advisory["report_sha256"]
    assert active["published_by_deadline"] is True
    assert requested == [observer.INDEX, ADVISORY, press_url]
    assert observer.observe(root, advisory, clock, collect=True) == captured
    assert requested == [observer.INDEX, ADVISORY, press_url]
    early = observer.observe(root, advisory, clock - timedelta(microseconds=1))
    assert early["attempts"]["scheduled-release"] == {"status": "capture_unpublished"}
