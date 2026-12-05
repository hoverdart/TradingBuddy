import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_fomc_historical_quotes as history  # noqa: E402
import audit_fomc_live_study as live  # noqa: E402
import audit_fomc_quote_calendar as fed  # noqa: E402
import observe_fomc_publication as publication  # noqa: E402
import observe_fomc_quote_window as observer  # noqa: E402
from quote_second_spreads import received_second_spreads  # noqa: E402

SESSION = date(2026, 12, 9)
RECEIVED = datetime(2026, 12, 4, 18, 0, tzinfo=UTC)


def monthly_row(title, at, day):
    return (
        '<div class="row">'
        f'<div class="col-xs-2"><p>{at}</p></div>'
        f'<div class="col-xs-7"><p>{title}</p></div>'
        f'<div class="col-xs-3"><p>{day}</p></div></div>'
    )


def monthly_page():
    return (
        "<title>Federal Reserve Board - Calendar: December 2026</title>"
        + monthly_row("FOMC Minutes", "2:00 p.m.", 30)
        + monthly_row("FOMC Meeting", "2:00 p.m.", 9)
        + monthly_row('<a href="/live-broadcast.htm">FOMC Press Conference</a>', "2:30 p.m.", 9)
    )


def archived_page(url, content):
    body = content.encode()
    return {
        "url": url,
        "requested_at_utc": (RECEIVED - timedelta(seconds=1)).isoformat(),
        "received_at_utc": RECEIVED.isoformat(),
        "http_status": 200,
        "error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }


def calendar_receipt(monthly):
    annual = (
        '<div class="panel"><div class="panel-heading"><h4>2026 FOMC Meetings</h4></div>'
        '<div class="fomc-meeting"><div class="fomc-meeting__month">December</div>'
        '<div class="fomc-meeting__date">8-9*</div></div></div>'
    )
    pages = {
        "monthly": monthly,
        "annual": annual,
        "broadcast": "<h3>FOMC Press Conference</h3><p>October 28, 2026</p>",
    }
    return json.dumps(
        {name: archived_page(url, pages[name]) for name, url in fed.urls(SESSION).items()}
    ).encode()


def test_fed_public_schedule_distinguishes_slots_from_a_stale_broadcast_and_receipt_time():
    raw = calendar_receipt(monthly_page())
    prior = fed.replay(raw, SESSION, RECEIVED - timedelta(microseconds=1))
    assert prior["status"] == "calendar_unverified"
    assert prior["sources"] == {name: {"status": "not_observed"} for name in fed.urls(SESSION)}
    report = fed.replay(raw, SESSION, RECEIVED)
    assert report["status"] == "calendar_verified"
    assert report["sources"]["monthly"]["meeting_slot"] == "2026-12-09T19:00:00+00:00"
    assert report["sources"]["monthly"]["press_conference_slot"] == "2026-12-09T19:30:00+00:00"
    assert report["sources"]["annual"]["economic_projections_planned"] is True
    assert report["sources"]["broadcast"]["page_matches_target"] is False
    assert report["actual_statement_receipt"] == "unmeasured"
    assert report["actual_press_conference_start"] == "unmeasured"


def test_duplicate_conference_slot_and_wrong_calendar_month_are_rejected():
    duplicate = monthly_page() + monthly_row("FOMC Press Conference", "3:00 p.m.", 9)
    with pytest.raises(ValueError, match="ambiguous"):
        fed.monthly_slots(duplicate, SESSION)
    with pytest.raises(ValueError, match="wrong month"):
        fed.monthly_slots(monthly_page().replace("December 2026", "November 2026"), SESSION)


def test_numeric_fed_calendar_fallback_preserves_failed_named_request_and_time():
    receipts = json.loads(calendar_receipt(monthly_page()))
    named = {**receipts["monthly"], "http_status": 404}
    receipts["monthly_named_attempt"] = named
    numeric = archived_page(fed.numeric_month_url(SESSION), monthly_page())
    received = RECEIVED + timedelta(seconds=1)
    receipts["monthly"] = {
        **numeric,
        "requested_at_utc": RECEIVED.isoformat(),
        "received_at_utc": received.isoformat(),
    }
    raw = json.dumps(receipts).encode()
    assert fed.replay(raw, SESSION, RECEIVED)["sources"]["monthly"]["status"] == "not_observed"
    current = fed.replay(raw, SESSION, received)
    assert current["status"] == "calendar_verified"
    assert current["sources"]["monthly"]["url"] == fed.numeric_month_url(SESSION)


def test_historical_fomc_windows_match_eastern_clock_and_split_at_the_event():
    mark = pd.Timestamp("2026-03-11T18:00:00Z")
    comparison = date(2026, 3, 4)
    assert history.matched_clock(comparison, mark).isoformat() == "2026-03-04T19:00:00+00:00"
    tick = pd.Timedelta(nanoseconds=1)
    book = {"bp": 100, "ap": 101, "bs": 2, "as": 1, "bx": "V", "ax": "V"}
    rows = [(mark - tick, book), (mark, {**book, "ap": 100})]
    report = history.window_metrics(rows, mark)
    assert report["before"]["records"] == report["after"]["records"] == 1
    assert report["before"]["latest_event"]["event_age_ns"] == 1
    assert report["before"]["median_spread_bps"] > 0
    assert report["after"]["median_spread_bps"] == 0
    with pytest.raises(ValueError, match="out of order"):
        history.window_metrics(rows[::-1], mark)
    with pytest.raises(ValueError, match="half-open"):
        history.window_metrics([*rows, (mark + history.WINDOW, book)], mark)


def test_sip_quote_pages_and_metrics_keep_a_separate_feed_archive(tmp_path, monkeypatch):
    mark = pd.Timestamp("2026-03-18T18:00:00Z")
    seen = []
    consolidated_book = {"bp": 100, "ap": 101, "bs": 2, "as": 1, "bx": "P", "ax": "Q"}

    def read(path, symbol, start, end, finished, _client, *, feed):
        assert feed == "sip" and start < mark < end == finished
        directory = tmp_path / history.FEED_ARCHIVES[feed] / "2026-03-18" / "statement"
        assert path == directory / f"{symbol}.json"
        seen.append(symbol)
        return [(mark, consolidated_book)], {"request": {"feed": feed}}

    monkeypatch.setattr(history, "history_rows", read)
    report = history.read_window(tmp_path, mark.date(), "statement", mark, object(), feed="sip")
    assert seen == list(history.SYMBOLS)
    spy = report["symbols"]["SPY"]
    assert spy["archive"]["request"]["feed"] == "sip"
    assert spy["after"]["latest_event"]["status"] == "two_sided_quote"
    with pytest.raises(ValueError, match="IEX venue"):
        history.window_metrics([(mark, consolidated_book)], mark, feed="iex")


def test_equal_second_sampling_leaves_gaps_and_rejects_the_latest_conflicting_book():
    end = pd.Timestamp("2026-03-18T18:00:00Z")
    start = end - history.WINDOW
    tight = {"bp": 100, "ap": 100, "bs": 2, "as": 1, "bx": "V", "ax": "V"}
    wide = {**tight, "bp": 99, "ap": 101}
    rows = [(start + pd.Timedelta(milliseconds=i), tight) for i in (0, 100, 200, 300)]
    rows += [
        (start + pd.Timedelta(seconds=1), wide),
        (start + pd.Timedelta(seconds=2), wide),
        (start + pd.Timedelta(seconds=3), wide),
        (start + pd.Timedelta(seconds=3, milliseconds=900), tight),
        (start + pd.Timedelta(seconds=3, milliseconds=900), wide),
        (start + pd.Timedelta(seconds=4), {**wide, "bs": 0}),
    ]
    samples = history.window_metrics(rows, end)["before"]["spread_sampling"]
    assert samples == {
        "unambiguous_timestamp_count": 7,
        "median_by_unambiguous_timestamp_bps": 0,
        "sampled_seconds": 3,
        "seconds_without_update": 55,
        "seconds_with_unusable_or_conflicting_latest": 2,
        "median_by_second_bps": 200,
    }


def test_quote_at_second_end_qualifies_and_later_conflicting_copy_cannot_change_it():
    start = pd.Timestamp("2026-03-18T18:00:00Z")
    end_second = start + pd.Timedelta(seconds=1)
    tick = pd.Timedelta(nanoseconds=1)
    tight = {"bp": 100, "ap": 100, "bs": 1, "as": 1, "bx": "V", "ax": "V"}
    wide = {**tight, "bp": 99, "ap": 101}
    records = [
        (end_second - tick, tight, end_second),
        (end_second - tick, wide, end_second + tick),
        (end_second, wide, end_second + 2 * tick),
    ]
    report = received_second_spreads(records, start, "iex")
    assert report["median_by_second_bps"] == 100
    assert report["sampled_seconds"] == 2
    assert report["seconds_without_update"] == 58
    assert report["records_received_after_second_end"] == 1
    assert report["seconds_with_only_late_updates"] == 0
    assert report["seconds_with_unusable_or_conflicting_latest"] == 0


@pytest.mark.parametrize("comparison", [False, True])
def test_quote_window_replays_calendar_binding_and_two_receipt_views(tmp_path, comparison):
    observed = date(2026, 12, 16) if comparison else SESSION
    mark = datetime(2026, 12, observed.day, 19, 30, tzinfo=UTC)
    tick = timedelta(microseconds=1)
    bound_at = mark - timedelta(minutes=2)
    source = tmp_path / fed.ARCHIVE / str(SESSION) / "calendar.json"
    source.parent.mkdir(parents=True)
    raw = calendar_receipt(monthly_page())
    source.write_bytes(raw)
    plan = observer.plan(tmp_path, SESSION, "press_conference", bound_at, comparison=comparison)
    assert plan["planned_launch_utc"] == bound_at.isoformat()
    assert plan["scheduled_mark_utc"] == mark.isoformat()
    assert plan["session_date_et"] == str(observed)
    assert plan["reference_fomc_session_et"] == str(SESSION)

    attempt = tmp_path / observer.ARCHIVE / str(observed) / "press_conference"
    stream_path = attempt / "stream"
    stream_path.mkdir(parents=True)
    digest = sha256(raw).hexdigest()
    (attempt / "calendar-binding.json").write_text(
        json.dumps(
            {
                "session_date_et": str(observed),
                "reference_fomc_session_et": str(SESSION),
                "checkpoint": "press_conference",
                "calendar_receipt_file": source.name,
                "calendar_receipt_sha256": digest,
                "refresh_receipt_file": source.name,
                "refresh_receipt_sha256": digest,
                "refresh_status": "calendar_verified",
                "bound_at_utc": bound_at.isoformat(),
                "scheduled_mark_utc": mark.isoformat(),
            }
        )
    )
    start, finish = mark - observer.stream.WINDOW, mark + observer.stream.WINDOW
    quote = {"T": "q", "S": "XLF", "bp": 100, "ap": 101, "bs": 2, "as": 1, "bx": "V", "ax": "V"}
    frames = [
        (bound_at, {"T": "success", "msg": "connected"}),
        (bound_at + tick, {"T": "success", "msg": "authenticated"}),
        (start, {"T": "subscription", "quotes": list(observer.stream.SYMBOLS)}),
        (mark - tick, {**quote, "t": start.isoformat()}),
        (mark + tick, {**quote, "t": (mark - tick).isoformat()}),
        (mark + 2 * tick, {**quote, "t": mark.isoformat()}),
    ]
    raw_frames = "".join(
        json.dumps({"received_at": at.isoformat(), "raw": json.dumps([row])}) + "\n"
        for at, row in frames
    ).encode()
    (stream_path / "frames.jsonl").write_bytes(raw_frames)
    manifest = {
        "endpoint": observer.stream.URL,
        "feed": "iex",
        "requested_quotes": list(observer.stream.SYMBOLS),
        "session_date_et": str(observed),
        "mode": "capture",
        "started_at": bound_at.isoformat(),
        "finished_at": (finish + observer.stream.GRACE).isoformat(),
        "window_start_at": start.isoformat(),
        "window_end_at": finish.isoformat(),
        "frames_sha256": sha256(raw_frames).hexdigest(),
        "frame_count": len(frames),
        "interruption": None,
    }
    source = stream_path / "manifest.json"
    source.write_text(json.dumps(manifest))
    result = observer.verify(tmp_path, attempt, SESSION, "press_conference", comparison=comparison)
    assert result["transport_complete"] is True
    assert result["actual_event_clock"] == ("comparison_clock" if comparison else "unmeasured")
    assert result["session_date_et"] == str(observed)
    xlf = result["symbols"]["XLF"]
    assert xlf["event_window"]["before"]["two_sided_updates"] == 2
    assert xlf["received_by_window_end"]["before"]["two_sided_updates"] == 1
    after = result["receipt_cadence"]["symbols"]["XLF"]["after"]
    assert after["quote_events_before_window"] == 1
    assert after["median_two_sided_quote_age_at_receipt_ms"] == 0.002
    per_second = xlf["received_by_event_second_end"]
    assert per_second["before"]["sampled_seconds"] == 0
    assert per_second["before"]["seconds_with_only_late_updates"] == 2
    assert per_second["after"]["sampled_seconds"] == 1
    receipt_time = finish + observer.stream.GRACE
    readout = live.audit(tmp_path, SESSION, receipt_time)
    pair = readout["checkpoints"]["press_conference"]
    role = "comparison_quotes" if comparison else "meeting_quotes"
    assert pair[role]["status"] == "verified"
    assert pair[role]["frames_sha256"] == manifest["frames_sha256"]
    xlf = pair[role]["symbols"]["XLF"]
    assert xlf["before"]["sampled_seconds"] == 0
    assert xlf["after"]["median_two_sided_quote_age_at_receipt_ms"] == 0.002
    assert pair["spread_comparison"]["status"] == "awaiting_verified_windows"
    assert readout["checkpoints"]["statement"][role]["status"] == "no_completed_receipt"
    companions = readout["checkpoints"]["statement"]["companion_publications"]
    assert set(companions) == {"implementation_note", "economic_projections"}
    assert {row["status"] for row in companions.values()} == {"no_scheduled_receipts"}
    source.write_text(json.dumps({**manifest, "finished_at": (receipt_time + tick).isoformat()}))
    assert (
        live.quote_window(tmp_path, plan, SESSION, receipt_time, comparison=comparison)["status"]
        == "no_completed_receipt"
    )
    source.write_text(json.dumps({**manifest, "interruption": "socket closed"}))
    interrupted = live.quote_window(tmp_path, plan, SESSION, receipt_time, comparison=comparison)
    assert interrupted["status"] == "incomplete"
    assert "symbols" not in interrupted
    source.write_text(json.dumps({**manifest, "started_at": (bound_at - tick).isoformat()}))
    with pytest.raises(ValueError, match="before its calendar receipt"):
        observer.verify(tmp_path, attempt, SESSION, "press_conference", comparison=comparison)
    assert (
        live.quote_window(tmp_path, plan, SESSION, receipt_time, comparison=comparison)["status"]
        == "unverifiable"
    )


def test_live_fomc_spread_changes_require_two_verified_matching_clocks_and_eligible_seconds():
    def verified(day, clock, spreads):
        return {
            "status": "verified",
            "session_date_et": day,
            "scheduled_mark_utc": f"{day}T{clock}:00+00:00",
            "symbols": {
                symbol: {
                    side: {"median_by_second_bps": median}
                    for side, median in zip(live.SIDES, pair, strict=True)
                }
                for symbol, pair in spreads.items()
            },
        }

    meeting = verified("2026-03-04", "19:00", {"SPY": (1.1, 2.7), "XLF": (None, 3.4)})
    matched = verified("2026-03-11", "18:00", {"SPY": (1.5, 2), "XLF": (3.4, 3.4)})
    assert live.compare_windows(meeting, matched) == {
        "status": "verified_windows",
        "symbols": {
            "SPY": {
                "meeting_after_minus_before_spread_bps": 1.6,
                "comparison_after_minus_before_spread_bps": 0.5,
                "meeting_minus_comparison_change_bps": 1.1,
            },
            "XLF": {
                "meeting_after_minus_before_spread_bps": None,
                "comparison_after_minus_before_spread_bps": 0.0,
                "meeting_minus_comparison_change_bps": None,
            },
        },
    }
    matched["scheduled_mark_utc"] = "2026-03-11T19:00:00+00:00"
    assert live.compare_windows(meeting, matched) == {"status": "clock_mismatch"}


def test_fomc_comparison_rejects_a_shortened_exchange_session():
    meeting = date(2026, 11, 20)
    sample = {"sources": {"monthly": {"meeting_slot": "2026-11-20T19:00:00+00:00"}}}
    with pytest.raises(ValueError, match="full regular equity session"):
        observer.observation_mark(meeting, sample, "statement", comparison=True)


def test_calendar_refresh_that_moves_slot_stops_before_connecting(tmp_path, monkeypatch):
    expected = datetime(2026, 12, 9, 19, 30, tzinfo=UTC)
    folder = tmp_path / fed.ARCHIVE / str(SESSION)
    folder.mkdir(parents=True)
    original = folder / "old.json"
    original.write_bytes(calendar_receipt(monthly_page()))

    def refresh(directory, session):
        path = directory / "updated.json"
        path.write_bytes(calendar_receipt(monthly_page().replace("2:30 p.m.", "2:35 p.m.")))
        return path

    monkeypatch.setattr(fed, "capture", refresh)
    monkeypatch.setattr(observer, "now_utc", lambda: expected - timedelta(minutes=2))
    attempt = tmp_path / observer.ARCHIVE / str(SESSION) / "press_conference"
    with pytest.raises(ValueError, match="moved the scheduled slot"):
        observer.capture(tmp_path, attempt, SESSION, "press_conference", expected)
    assert not attempt.exists()


def test_statement_first_target_receipt_uses_local_availability(tmp_path):
    mark = datetime(2026, 12, 9, 19, tzinfo=UTC)
    tick = timedelta(microseconds=1)
    folder = tmp_path / publication.ARCHIVE / str(SESSION) / "statement"
    folder.mkdir(parents=True)
    cases = [
        (mark - tick, 404, "<title>Page not found</title>"),
        (mark + tick, 503, "<title>Service unavailable</title>"),
        (
            mark + 3 * tick,
            200,
            '<p class="article__time">December 9, 2026</p>'
            '<h3 class="title">Federal Reserve issues FOMC statement</h3>'
            '<p class="releaseTime">For release at 2:00 p.m. EST<a href="#">Share</a></p>',
        ),
    ]
    for received, code, html in cases:
        url = publication.endpoint(SESSION, "statement")
        receipt = archived_page(url, html)
        requested = received - timedelta(seconds=1)
        receipt.update(
            http_status=code,
            requested_at_utc=requested.isoformat(),
            received_at_utc=received.isoformat(),
        )
        path = folder / f"{requested:{publication.FILE_STAMP}}.json"
        path.write_text(json.dumps(receipt))

    prior = publication.audit(folder, SESSION, "statement", mark + 2 * tick)
    assert prior["first_target_page_receipt"] is None
    assert prior["latest_page_receipt"]["status"] == "response_unavailable"
    report = publication.audit(folder, SESSION, "statement", mark + 3 * tick)
    assert report["first_target_page_receipt"]["received_at_utc"] == (mark + 3 * tick).isoformat()
    assert report["first_target_page_receipt"]["printed_release_at_utc"] == mark.isoformat()
    assert (
        report["last_non_target_page_receipt_before_first"]["status"] == "candidate_url_not_found"
    )
    assert (
        report["last_non_target_page_receipt_before_first"]["received_at_utc"]
        == (mark - tick).isoformat()
    )
    prior_summary = live.publication_window(tmp_path, SESSION, "statement", mark, mark + 2 * tick)
    assert prior_summary["status"] == "pending"
    assert prior_summary["scheduled_poll_receipts"] == 2
    summary = live.publication_window(tmp_path, SESSION, "statement", mark, mark + 3 * tick)
    assert summary["status"] == "target_observed"
    assert summary["actual_event_start"] == "unmeasured"
    assert summary["first_target_page_receipt"] == report["first_target_page_receipt"]
    assert summary["scheduled_poll_receipts"] == 3


def test_public_page_poll_skips_missed_slots_without_bursting(tmp_path, monkeypatch):
    mark = datetime(2026, 12, 9, 19, 30, tzinfo=UTC)
    start = mark - publication.BEFORE
    clock = start - timedelta(seconds=20)
    requests = []

    def advance(seconds):
        nonlocal clock
        clock += timedelta(seconds=seconds)

    def capture(folder, session, checkpoint):
        assert (folder, session, checkpoint) == (tmp_path, SESSION, "press_conference")
        requests.append(clock)
        if len(requests) == 1:
            advance(24)

    monkeypatch.setattr(publication, "now_utc", lambda: clock)
    monkeypatch.setattr(publication, "sleep", advance)
    monkeypatch.setattr(publication, "capture", capture)
    monkeypatch.setattr(observer, "plan", lambda *args: {"scheduled_mark_utc": mark.isoformat()})
    publication.poll(tmp_path, tmp_path, SESSION, "press_conference", mark)
    assert requests[:3] == [start, start + timedelta(seconds=24), start + timedelta(seconds=30)]
    assert requests[-1] == mark + publication.AFTER


@pytest.mark.parametrize("checkpoint", publication.COMPANIONS)
def test_fomc_companion_requires_the_dated_body_by_its_receipt_clock(tmp_path, checkpoint):
    mark = datetime(2026, 12, 9, 19, tzinfo=UTC)
    tick = timedelta(microseconds=1)
    received = mark + 4 * tick
    if checkpoint == "implementation_note":
        html = (
            '<p class="article__time">December 9, 2026</p>'
            "<h3>Implementation Note issued December 9, 2026</h3>"
            "<p><strong>Decisions Regarding Monetary Policy Implementation</strong></p>"
        )
        invalid = html.replace("Decisions Regarding Monetary Policy Implementation", "Coming soon")
        printed = None
    else:
        html = (
            "<h3>December 9, 2026: FOMC Projections materials, accessible version</h3>"
            "<p>For release at 2:00 p.m., EST, December 9, 2026</p>"
            '<h4 id="xt1">Table 1. Economic projections, December 2026</h4>'
            "<table><tr><th>Federal funds rate</th><td>1.0</td></tr></table>"
        )
        invalid = html.replace("projections, December 2026", "projections, September 2026")
        printed = mark.isoformat()
    folder = tmp_path / publication.ARCHIVE / str(SESSION) / checkpoint
    folder.mkdir(parents=True)
    url = publication.endpoint(SESSION, checkpoint)
    assert url.endswith("monetary20261209a1.htm" if printed is None else "fomcprojtabl20261209.htm")
    for at, code, body in (
        (mark - tick, 404, "<title>Page not found</title>"),
        (mark + tick, 200, invalid),
        (received, 200, html),
    ):
        request_at = at - timedelta(seconds=1)
        record = archived_page(url, body)
        record.update(
            http_status=code,
            requested_at_utc=request_at.isoformat(),
            received_at_utc=at.isoformat(),
        )
        (folder / f"{request_at:{publication.FILE_STAMP}}.json").write_text(json.dumps(record))
    early = live.publication_window(tmp_path, SESSION, checkpoint, mark, received - tick)
    assert early["status"] == "pending" and len(early["invalid_attempts"]) == 1
    actual = live.publication_window(tmp_path, SESSION, checkpoint, mark, received)
    assert actual["first_target_page_receipt"]["received_at_utc"] == received.isoformat()
    assert actual["first_target_page_receipt"]["printed_release_at_utc"] == printed
    assert actual["last_non_target_page_receipt_before_first"]["http_status"] == 404


def test_projects_poll_requires_a_verified_projection_meeting(tmp_path, monkeypatch):
    mark = datetime(2026, 12, 9, 19, tzinfo=UTC)

    def plan(root, session, slot, as_of):
        assert slot == "statement"
        return {
            "scheduled_mark_utc": mark.isoformat(),
            "reference_economic_projections_planned": False,
        }

    monkeypatch.setattr(observer, "plan", plan)
    with pytest.raises(ValueError, match="does not schedule economic projections"):
        publication.poll(tmp_path, tmp_path, SESSION, "economic_projections", mark)
