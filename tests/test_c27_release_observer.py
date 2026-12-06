import base64
import importlib
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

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


@pytest.fixture
def publisher_source(observer, tmp_path, monkeypatch):
    publication = importlib.import_module("opening_receipt_publication")
    source = SimpleNamespace(
        clock=observer.stamp("2027-02-02T15:30:00Z"),
        release=observer.stamp("2027-02-09T15:30:00Z"),
        press_url="https://www.newyorkfed.org/newsevents/news/research/2027/20270209",
        requested=[],
        root=tmp_path.resolve(),
    )
    monkeypatch.setattr(observer, "now_utc", lambda: source.clock)
    monkeypatch.setattr(publication, "now_utc", lambda: source.clock)
    extra = f'<a class="paraHeader" href="{ADVISORY}">{TITLE}</a>'
    source.pages = {
        observer.INDEX: advisory_index(observer.KNOWN_ADVISORY, extra),
        ADVISORY: HEADLINE + ANNOUNCEMENT,
        source.press_url: PRESS,
    }

    def request(url, *, headers):
        assert headers == {"Cache-Control": "no-cache"}
        source.requested.append(url)
        body = source.pages[url]
        started = source.clock
        source.clock += timedelta(milliseconds=1)
        return {
            "url": url,
            "requested_at_utc": started.isoformat(),
            "received_at_utc": source.clock.isoformat(),
            "http_status": 200,
            "error": None,
            "body": base64.b64encode(body).decode(),
            "body_sha256": sha256(body).hexdigest(),
        }

    monkeypatch.setattr(observer, "request", request)
    source.advisory = observer.discover(source.root, source.clock)
    return source


def test_c27_scheduled_capture_replays_only_after_publication(observer, publisher_source):
    source = publisher_source
    assert source.advisory["scheduled_at_utc"] == source.release.isoformat()
    assert source.requested == [observer.INDEX, ADVISORY]

    source.clock = source.release - timedelta(microseconds=1)
    before = observer.observe(source.root, source.advisory, source.clock, collect=True)
    assert before["capture_status"] == "outside_capture_window"
    assert before["attempts"]["scheduled-release"] == {"status": "pending"}
    assert source.requested == [observer.INDEX, ADVISORY]

    source.clock = source.release
    captured = observer.observe(source.root, source.advisory, source.clock, collect=True)
    active = captured["attempts"]["scheduled-release"]
    assert active["rates_annualized_balance_share"]["auto_loans"]["current_percent"] == "2.95"
    assert active["advisory_report_sha256"] == source.advisory["report_sha256"]
    assert active["published_by_deadline"] is True
    assert source.requested == [observer.INDEX, ADVISORY, source.press_url]
    assert observer.observe(source.root, source.advisory, source.clock, collect=True) == captured
    assert source.requested == [observer.INDEX, ADVISORY, source.press_url]
    early = observer.observe(source.root, source.advisory, source.clock - timedelta(microseconds=1))
    assert early["attempts"]["scheduled-release"] == {"status": "capture_unpublished"}


def test_c27_market_rejects_a_release_moved_in_the_launch_refresh(
    observer, publisher_source, monkeypatch
):
    market = importlib.import_module("observe_c27_market")
    source = publisher_source
    monkeypatch.setattr(market, "now_utc", lambda: source.clock)
    monkeypatch.setattr(
        market.Credentials, "from_environment", lambda: pytest.fail("stream lookup")
    )
    slot = market.plan(source.advisory)
    attempt = source.root / "market"
    source.clock = observer.stamp(slot["launch_utc"]) - timedelta(microseconds=1)
    assert (
        market.run_due(source.root, attempt, slot, source.clock)["status"]
        == "outside_capture_window"
    )
    assert source.requested == [observer.INDEX, ADVISORY]
    source.clock += timedelta(microseconds=1)
    source.pages[ADVISORY] = source.pages[ADVISORY].replace(b"10:30 AM ET", b"11:00 AM ET")
    report = market.run_due(source.root, attempt, slot, source.clock)
    assert report["status"] == "schedule_unconfirmed_at_launch"
    assert report["refreshed_advisory"]["scheduled_at_utc"] == "2027-02-09T16:00:00+00:00"
    assert not attempt.exists()


def test_c27_market_replays_only_bars_and_quotes_received_by_the_publisher_clock(
    observer, publisher_source, monkeypatch
):
    market = importlib.import_module("observe_c27_market")
    source = publisher_source
    release = source.release
    slot = market.plan(source.advisory)
    monkeypatch.setattr(market, "now_utc", lambda: source.clock)
    monkeypatch.setattr(market.Credentials, "from_environment", lambda: object())

    async def capture(attempt, _credentials, session, start, end, *, symbols, include_bars, grace):
        assert symbols == ("XLF", "SPY") and include_bars
        assert start == release - timedelta(minutes=1) and end == release + timedelta(hours=1)
        started = source.clock
        source.clock = release
        observer.observe(source.root, source.advisory, source.clock, collect=True)
        quote = {
            "T": "q",
            "S": "XLF",
            "t": (release - timedelta(seconds=1)).isoformat(),
            "bx": "V",
            "ax": "V",
            "bp": 100,
            "ap": 101,
            "bs": 1,
            "as": 1,
        }
        bar = {
            "T": "b",
            "S": "XLF",
            "t": start.isoformat(),
            "o": 100,
            "h": 101,
            "l": 99,
            "c": 100,
            "v": 30,
        }
        rows = [
            (started, {"T": "success", "msg": "connected"}),
            (started, {"T": "success", "msg": "authenticated"}),
            (
                started,
                {"T": "subscription", "quotes": symbols, "bars": symbols, "updatedBars": symbols},
            ),
            (release + timedelta(microseconds=1), quote),
            (release + timedelta(milliseconds=2), bar),
        ]
        raw = "".join(
            json.dumps({"received_at": at.isoformat(), "raw": json.dumps([row])}) + "\n"
            for at, row in rows
        ).encode()
        attempt.mkdir()
        (attempt / "frames.jsonl").write_bytes(raw)
        source.clock = end + grace
        market.publish(
            attempt / "manifest.json",
            {
                "endpoint": market.stream.URL,
                "feed": "iex",
                "mode": "capture",
                "requested_quotes": symbols,
                "requested_bars": symbols,
                "requested_updated_bars": symbols,
                "session_date_et": str(session),
                "started_at": started.isoformat(),
                "finished_at": source.clock.isoformat(),
                "capture_deadline_at": source.clock.isoformat(),
                "window_start_at": start.isoformat(),
                "window_end_at": end.isoformat(),
                "websockets_version": "synthetic",
                "interruption": None,
                "frame_count": len(rows),
                "frames_sha256": sha256(raw).hexdigest(),
            },
        )

    monkeypatch.setattr(market.stream, "capture_quote_window", capture)
    source.clock = observer.stamp(slot["launch_utc"])
    attempt = source.root / "market"

    def fail_publication(*_):
        raise OSError("synthetic interruption after capture")

    with monkeypatch.context() as publication:
        publication.setattr(market, "publish_timed_report", fail_publication)
        with pytest.raises(OSError, match="synthetic interruption"):
            market.run_due(source.root, attempt, slot, source.clock)
    assert market.read_report(source.root, attempt, slot, source.clock)["status"] == "not_observed"
    result = market.run_due(source.root, attempt, slot, source.clock)
    assert source.requested == [
        observer.INDEX,
        ADVISORY,
        observer.INDEX,
        ADVISORY,
        source.press_url,
    ]
    assert result["status"] == "observed"
    assert result["checkpoints"]["0"]["quotes"]["XLF"]["status"] == "no_visible_quote"
    assert result["publisher_alignment"]["quotes"]["XLF"]["status"] == "two_sided_quote"
    assert result["publisher_alignment"]["completed_bars"]["XLF"]["available_minutes"] == 0
    assert result["checkpoints"]["1"]["completed_bars"]["XLF"]["available_minutes"] == 1
    assert result["checkpoints"]["60"]["completed_bars"]["SPY"]["available_minutes"] == 0
    assert market.read_report(source.root, attempt, slot, source.clock) == result
    assert market.read_report(
        source.root, attempt, slot, source.clock - timedelta(microseconds=1)
    ) == {
        "status": "not_observed",
        "slot": slot,
    }
