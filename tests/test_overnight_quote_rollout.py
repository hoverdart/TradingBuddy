import base64
import json
import sys
from datetime import date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.data.alpaca import FetchError, Page
from tradingbuddy.data.snapshots import normalize
from tradingbuddy.data.validate import validate_quotes

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_overnight_quote_rollout as rollout  # noqa: E402
import audit_overnight_quote_venues as venues  # noqa: E402
import audit_overnight_quote_vintages as vintages  # noqa: E402
import audit_overnight_trade_dates as trade_dates  # noqa: E402
import compare_overnight_delayed_quotes as compare  # noqa: E402
import observe_overnight_delayed_quotes as delayed  # noqa: E402
import opening_receipt_publication as timed  # noqa: E402


def quote(timestamp):
    return {"t": timestamp.isoformat(), "bp": 99, "ap": 101, "bs": 1, "as": 2}


def quote_archive(path, feed, mark, timestamps, *, retrieved_at=None):
    params = rollout.quote_request(feed, mark)
    payload = {
        "quotes": {"SPY": [quote(timestamp) for timestamp in timestamps]},
        "next_page_token": None,
    }
    body = json.dumps(payload).encode()
    path.write_text(
        json.dumps(
            {
                "kind": "quotes",
                "request": params,
                "pages": [
                    {
                        "request": params,
                        "body": base64.b64encode(body).decode(),
                        "sha256": sha256(body).hexdigest(),
                        "retrieved_at_utc": (
                            retrieved_at or mark + timedelta(minutes=17)
                        ).isoformat(),
                    }
                ],
            }
        )
    )


@pytest.mark.parametrize(
    ("event_at_et", "expected"),
    [
        ("2026-12-05T21:00:00", None),
        ("2026-12-06T20:59:59.999999", None),
        ("2026-12-06T21:00:00", date(2026, 12, 7)),
        ("2026-12-07T00:00:00", date(2026, 12, 7)),
        ("2026-12-07T03:59:59.999999", date(2026, 12, 7)),
        ("2026-12-07T04:00:00", None),
        ("2026-12-07T20:45:00", None),
        ("2026-12-07T21:00:00", date(2026, 12, 8)),
        ("2026-12-24T21:00:00", None),
        ("2026-12-25T21:00:00", None),
        ("2026-12-27T21:00:00", date(2026, 12, 28)),
        ("2027-01-17T21:00:00", None),
        ("2027-01-18T21:00:00", date(2027, 1, 19)),
    ],
)
def test_arca_policy_does_not_roll_across_missing_calendar_dates(event_at_et, expected):
    local = trade_dates.schedule("2026-12-04", "2027-01-19")
    at = datetime.fromisoformat(event_at_et).replace(tzinfo=trade_dates.NEW_YORK)
    assert trade_dates.arca_overnight_trade_date(at, set(local.index.date)) == expected


def test_paper_calendar_keeps_trade_and_settlement_dates_on_separate_fields():
    rows = [
        {
            "date": "2026-12-24",
            "settlement_date": "2026-12-28",
            "open": "09:30",
            "close": "13:00",
            "session_open": "0400",
        }
    ]
    mapped = trade_dates.calendar_rows(rows, "SETTLEMENT")
    assert mapped == trade_dates.calendar_rows(rows, "TRADING")
    calendar = trade_dates.schedule("2026-12-24", "2026-12-24")
    local = {row.Index.date(): (row.open, row.close) for row in calendar.itertuples()}
    result = trade_dates.core_calendar_check(mapped, local)
    assert result["matching_core_days"] == 1
    at = datetime(2026, 12, 23, 21, tzinfo=trade_dates.NEW_YORK)
    checkpoint = trade_dates.describe_checkpoint(at, local, mapped)
    assert checkpoint == {
        "event_at_utc": "2026-12-24T02:00:00+00:00",
        "event_date_et": "2026-12-23",
        "projected_arca_overnight_trade_date_et": "2026-12-24",
        "paper_calendar_settlement_date": "2026-12-28",
        "paper_calendar_session_open_et": "0400",
    }


def test_venue_counts_keep_unlabeled_sides_and_half_open_boundary():
    start, mark, end = delayed.marks()
    first = {**quote(start), "bx": "P", "ax": "K"}
    second = {**quote(mark), "bx": " ", "ax": "U"}
    crossed = {**quote(mark), "bp": 105, "bx": "A", "ax": "B"}
    rows = [(start, first), (start, first), (mark, second), (mark, crossed), (end, first)]
    result = venues.summarize_venues(rows, start, mark, end)
    assert result["before"] == {
        "quote_updates": 2,
        "two_sided_updates": 2,
        "bid_venue_codes": {"P": 2},
        "ask_venue_codes": {"K": 2},
        "bid_missing_venue": 0,
        "ask_missing_venue": 0,
    }
    assert result["after"]["quote_updates"] == 2
    assert result["after"]["two_sided_updates"] == 1
    assert result["after"]["bid_venue_codes"] == {}
    assert result["after"]["bid_missing_venue"] == 1
    assert result["after"]["ask_venue_codes"] == {"U": 1}


def test_exchange_labels_stay_hidden_until_the_metadata_receipt(tmp_path):
    _, mark, _ = delayed.marks()
    body = json.dumps({"B": "NASDAQ OMX BX"}).encode()
    path = tmp_path / "exchange-codes.json"
    path.write_text(
        json.dumps(
            {
                "url": venues.CODES_URL,
                "requested_at_utc": (mark - timedelta(seconds=1)).isoformat(),
                "received_at_utc": mark.isoformat(),
                "http_status": 200,
                "error": None,
                "body_sha256": sha256(body).hexdigest(),
                "body": base64.b64encode(body).decode(),
            }
        )
    )
    assert venues.exchange_codes(path, mark - timedelta(microseconds=1)) == {
        "status": "not_observed"
    }
    result = venues.exchange_codes(path, mark)
    assert result["label_scope"] == "sip_stock_exchange_codes"
    assert result["labels"] == {"B": "NASDAQ OMX BX"}


def test_historical_venue_labels_stay_scoped_to_sip(tmp_path):
    directory = tmp_path / rollout.ARCHIVE / "launch"
    directory.mkdir(parents=True)
    _, mark, _ = delayed.marks()
    quote_archive(directory / "overnight_boundary-boats.json", "boats", mark, [mark])
    quote_archive(directory / "overnight_boundary-sip.json", "sip", mark, [mark])
    result = venues.historical_venues(tmp_path, "launch", mark + timedelta(minutes=20))
    sources = result["overnight_boundary"]
    assert sources["boats"]["venue_label_scope"] == "raw_feed_codes"
    assert sources["sip"]["venue_label_scope"] == "sip_stock_exchange_codes"
    assert sources["boats"]["symbols"]["SPY"]["after"]["bid_missing_venue"] == 1


def test_overnight_coverage_does_not_fill_another_feed_or_the_regular_grid(tmp_path):
    session = rollout.SESSIONS["launch"]
    periods, opening, _ = rollout.windows(session)
    overnight, _ = periods["overnight_boundary"]
    assert overnight.isoformat() == "2026-12-07T02:00:00+00:00"

    class UnexpectedClient:
        def pages(self, *_):
            pytest.fail("Requested quotes before the historical availability window")

    pending = rollout.audit(
        tmp_path, session, overnight + timedelta(minutes=15), UnexpectedClient()
    )
    assert pending["windows"]["overnight_boundary"]["sip"]["status"] == "pending"

    minute = timedelta(minutes=1)
    tick = timedelta(microseconds=1)
    quote_archive(tmp_path / "overnight_boundary-sip.json", "sip", overnight, ())
    quote_archive(
        tmp_path / "overnight_boundary-boats.json",
        "boats",
        overnight,
        [overnight - tick, overnight, overnight + minute],
    )
    quote_archive(tmp_path / "regular_open-sip.json", "sip", opening, [opening - tick, opening])
    earlier = rollout.audit(tmp_path, session, overnight + timedelta(minutes=17) - tick)
    assert earlier["windows"]["overnight_boundary"]["sip"]["status"] == "not_observed"
    assert "symbols" not in earlier["windows"]["overnight_boundary"]["boats"]
    result = rollout.audit(tmp_path, session, opening + 20 * minute)
    overnight_sources = result["windows"]["overnight_boundary"]
    assert overnight_sources["sip"]["status"] == "verified_archive"
    assert overnight_sources["sip"]["symbols"]["SPY"]["before"]["quote_updates"] == 0
    boats = overnight_sources["boats"]["symbols"]["SPY"]
    assert boats["before"]["quote_updates"] == boats["after"]["quote_updates"] == 1
    assert boats["at_end_excluded"] == 1
    assert boats["events_in_regular_session"] == 0
    assert boats["observed_event_dates_et"] == ["2026-12-06"]
    regular = result["windows"]["regular_open"]["sip"]["symbols"]["SPY"]
    assert regular["events_in_regular_session"] == 1
    assert regular["observed_event_dates_et"] == ["2026-12-07"]


def test_historical_rollout_binds_cutoff_quotes_and_digest_to_one_archive(tmp_path, monkeypatch):
    session = rollout.SESSIONS["launch"]
    periods, opening, closing = rollout.windows(session)
    mark, _ = periods["overnight_boundary"]
    handoff = mark + timedelta(minutes=17)
    path = tmp_path / "overnight_boundary-sip.json"
    quote_archive(path, "sip", mark, [mark])
    original = path.read_bytes()
    read_bytes = Path.read_bytes

    def read_then_replace(target):
        raw = read_bytes(target)
        if target == path:
            quote_archive(path, "sip", mark, [])
            replacement = json.loads(read_bytes(path))
            replacement["pages"][0]["retrieved_at_utc"] = (
                handoff + timedelta(seconds=1)
            ).isoformat()
            path.write_text(json.dumps(replacement))
        return raw

    monkeypatch.setattr(Path, "read_bytes", read_then_replace)
    args = (tmp_path, "overnight_boundary", "sip", mark, opening, closing, handoff, None)
    result = rollout.inspect_window(*args)
    assert result["status"] == "verified_archive"
    assert result["receipt_sha256"] == sha256(original).hexdigest()
    assert result["symbols"]["SPY"]["after"]["quote_updates"] == 1
    assert rollout.inspect_window(*args)["status"] == "not_observed"


def test_overnight_vintages_bind_each_feed_and_wait_for_the_morning_receipt(tmp_path, monkeypatch):
    slot = vintages.plan()
    mark = vintages.stamp(slot["boundary_utc"])
    first = vintages.stamp(slot["first_launch_utc"])
    morning = vintages.stamp(slot["morning_launch_utc"])
    assert first.isoformat() == "2026-12-07T02:18:00+00:00"
    assert morning.isoformat() == "2026-12-07T14:48:00+00:00"
    tick = timedelta(microseconds=1)
    first_dir, morning_dir = tmp_path.resolve() / "first", tmp_path.resolve() / "morning"
    first_dir.mkdir()
    morning_dir.mkdir()
    quote_archive(
        first_dir / "overnight_boundary-sip.json", "sip", mark, [mark, mark], retrieved_at=first
    )
    quote_archive(
        morning_dir / "overnight_boundary-sip.json",
        "sip",
        mark,
        [mark, mark + tick],
        retrieved_at=morning,
    )
    quote_archive(
        first_dir / "overnight_boundary-boats.json", "boats", mark, [], retrieved_at=first
    )
    quote_archive(
        morning_dir / "overnight_boundary-boats.json",
        "boats",
        mark,
        [mark - tick],
        retrieved_at=morning,
    )

    hidden = vintages.audit(first_dir, morning_dir, slot, morning - tick)
    assert hidden["results"]["sip"]["status"] == "uncompared"
    assert hidden["results"]["sip"]["morning"]["status"] == "pending"
    result = vintages.audit(first_dir, morning_dir, slot, morning)
    sip = result["results"]["sip"]
    assert sip["status"] == "compared"
    assert sip["symbols"]["SPY"]["after"] == {
        "first_records": 2,
        "morning_records": 2,
        "exact_matches": 1,
        "first_only": 1,
        "morning_only": 1,
        "timestamps_with_unmatched_records_in_both": 0,
    }
    boats = result["results"]["boats"]["symbols"]["SPY"]["before"]
    assert boats["first_records"] == 0 and boats["morning_only"] == 1
    assert sip["symbols"]["XLF"]["after"]["morning_records"] == 0

    monkeypatch.setattr(timed, "now_utc", lambda: morning + tick)
    status, retained = vintages.record_readout(first_dir, morning_dir, slot, morning)
    assert status == "readout_recorded" and retained == result
    path = first_dir / "comparison.json"
    assert timed.read_timed_report(path, morning) is None
    raw, available = timed.read_timed_report(path, morning + tick)
    assert vintages.recheck(raw, available, first_dir, morning_dir, slot) == result
    assert vintages.record_readout(first_dir, morning_dir, slot, morning + tick) == (
        "readout_already_recorded",
        result,
    )
    quote_archive(first_dir / "overnight_boundary-sip.json", "sip", mark, [], retrieved_at=first)
    with pytest.raises(ValueError, match="inputs visible at its audit clock"):
        vintages.recheck(raw, available, first_dir, morning_dir, slot)


def test_vintages_keep_a_refusal_separate_from_an_empty_archive(tmp_path):
    slot = vintages.plan()
    mark = vintages.stamp(slot["boundary_utc"])
    first = vintages.stamp(slot["first_launch_utc"])
    morning = vintages.stamp(slot["morning_launch_utc"])
    first_dir, morning_dir = tmp_path.resolve() / "first", tmp_path.resolve() / "morning"
    first_dir.mkdir()
    morning_dir.mkdir()
    quote_archive(first_dir / "overnight_boundary-sip.json", "sip", mark, [], retrieved_at=first)
    (first_dir / "overnight_boundary-boats-unavailable.json").write_text(
        json.dumps(
            {"received_at_utc": first.isoformat(), "request": rollout.quote_request("boats", mark)}
        )
    )
    for feed in ("sip", "boats"):
        quote_archive(
            morning_dir / f"overnight_boundary-{feed}.json", feed, mark, [], retrieved_at=morning
        )
    report = vintages.audit(first_dir, morning_dir, slot, morning)
    assert report["results"]["sip"]["status"] == "compared"
    assert report["results"]["boats"]["status"] == "uncompared"
    assert report["results"]["boats"]["first"]["status"] == "request_failed"
    assert "symbols" not in report["results"]["boats"]


def test_historical_body_receipt_does_not_advance_page_availability(tmp_path):
    session = rollout.SESSIONS["launch"]
    periods, opening, closing = rollout.windows(session)
    mark, _ = periods["overnight_boundary"]
    handoff = mark + timedelta(minutes=17)
    body = handoff - timedelta(microseconds=1)
    path = tmp_path / "overnight_boundary-sip.json"
    quote_archive(path, "sip", mark, [mark])
    capture = json.loads(path.read_bytes())
    capture["pages"][0]["response_received_at_utc"] = body.isoformat()
    path.write_text(json.dumps(capture))
    args = (tmp_path, "overnight_boundary", "sip", mark, opening, closing)
    assert rollout.inspect_window(*args, body, None)["status"] == "not_observed"
    observed = rollout.inspect_window(*args, handoff, None)
    assert observed["http_body_receipts_utc"] == [body.isoformat()]
    assert observed["last_page_retrieved_at_utc"] == handoff.isoformat()
    capture["pages"][0]["response_received_at_utc"] = (
        handoff + timedelta(microseconds=1)
    ).isoformat()
    path.write_text(json.dumps(capture))
    with pytest.raises(ValueError, match="HTTP body receipt disagrees"):
        rollout.inspect_window(*args, handoff, None)


def test_overnight_snapshot_rows_keep_the_event_date_and_unknown_receipt():
    session = rollout.SESSIONS["launch"]
    periods, opening, _ = rollout.windows(session)
    overnight, _ = periods["overnight_boundary"]
    payload = {"quotes": {"SPY": [quote(overnight), quote(opening)]}}
    now = opening + timedelta(minutes=20)
    page = Page(json.dumps(payload).encode(), payload, {}, now.isoformat())
    frame = normalize(page, "quotes", "SPY", "sip", "not_applicable")
    assert frame.session_date.tolist() == ["2026-12-06", "2026-12-07"]
    assert frame.regular_session.tolist() == [False, True]
    assert frame.available_at.isna().all()
    assert (
        validate_quotes(frame, session.isoformat(), session.isoformat())["outside_regular_session"]
        == 1
    )


def test_early_window_collects_only_the_registered_sip_request(tmp_path):
    session = rollout.SESSIONS["launch"]
    _, mark, _ = delayed.marks("early-session")
    at = mark + timedelta(minutes=18)
    calls = []

    class Client:
        def pages(self, kind, params):
            calls.append((kind, params))
            payload = {"quotes": {"SPY": [quote(mark)]}, "next_page_token": None}
            yield Page(json.dumps(payload).encode(), payload, params, at.isoformat())

    report = rollout.audit(tmp_path, session, at, Client(), window=rollout.EARLY_WINDOW)
    assert calls == [("quotes", rollout.quote_request("sip", mark))]
    assert list(report["windows"]) == [rollout.EARLY_WINDOW]
    assert list(report["windows"][rollout.EARLY_WINDOW]) == ["sip"]
    source = report["windows"][rollout.EARLY_WINDOW]["sip"]
    assert source["boundary_utc"] == "2026-12-07T09:00:00+00:00"
    assert source["symbols"]["SPY"]["observed_event_dates_et"] == ["2026-12-07"]
    assert source["symbols"]["SPY"]["events_in_regular_session"] == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == ["early_session-sip.json"]
    assert rollout.audit(tmp_path, session, at, window=rollout.EARLY_WINDOW) == report
    with pytest.raises(ValueError, match="window is not configured"):
        rollout.audit(tmp_path, rollout.SESSIONS["reference"], at, window=rollout.EARLY_WINDOW)


def test_failed_feed_request_does_not_become_an_empty_quote_archive(tmp_path, monkeypatch):
    class DeniedClient:
        def pages(self, kind, params):
            assert (kind, params["feed"]) == ("quotes", "boats")
            raise FetchError(403, "entitlement", "Subscription refused", "body")

    session = rollout.SESSIONS["reference"]
    periods, opening, closing = rollout.windows(session)
    overnight, _ = periods["overnight_boundary"]

    class Clock(datetime):
        @classmethod
        def now(cls, _zone):
            return opening + timedelta(seconds=1)

    monkeypatch.setattr(rollout, "datetime", Clock)
    args = (tmp_path, "overnight_boundary", "boats", overnight, opening, closing, opening)
    denied = rollout.inspect_window(*args, DeniedClient())
    assert denied["status"] == "request_failed"
    assert denied["failure"]["entitlement_refusal"]
    assert "symbols" not in denied
    assert rollout.inspect_window(*args, None)["status"] == "not_observed"
    observed_args = (*args[:-1], datetime.fromisoformat(denied["failure"]["received_at_utc"]))
    assert rollout.inspect_window(*observed_args, None) == denied


@pytest.mark.parametrize(
    ("phase", "event_date"), [("overnight-opening", "2026-12-06"), ("early-session", "2026-12-07")]
)
def test_delayed_stream_replay_uses_local_receipt_and_the_event_date(
    tmp_path, monkeypatch, phase, event_date
):
    start, mark, end = delayed.marks(phase)
    lead = timedelta(seconds=50)
    tick = timedelta(microseconds=1)
    started = start + delayed.DELAY - lead
    cutoff = end + delayed.DELAY
    deadline = cutoff + delayed.CAPTURE_GRACE
    frames = [
        (started, [{"T": "success", "msg": "connected"}]),
        (started, [{"T": "success", "msg": "authenticated"}]),
        (started, [{"T": "subscription", "quotes": ["XLF", "SPY"]}]),
        (mark + delayed.DELAY, [{**quote(mark), "T": "q", "S": "SPY"}]),
        (cutoff + tick, [{**quote(end - tick), "T": "q", "S": "XLF"}]),
        (deadline, [{**quote(end), "T": "q", "S": "SPY"}]),
    ]
    raw = "".join(
        json.dumps({"received_at": receipt.isoformat(), "raw": json.dumps(payload)}) + "\n"
        for receipt, payload in frames
    ).encode()
    attempt = delayed.capture_parent(tmp_path, phase) / "capture"
    attempt.mkdir(parents=True)
    (attempt / "frames.jsonl").write_bytes(raw)
    manifest = {
        "mode": "capture",
        "endpoint": delayed.URL,
        "feed": delayed.FEED,
        "regular_session_date_et": str(delayed.SESSION),
        "requested_quotes": list(delayed.SYMBOLS),
        "started_at_utc": started.isoformat(),
        "finished_at_utc": deadline.isoformat(),
        "frames_sha256": sha256(raw).hexdigest(),
        "interruption": None,
        **({"phase": phase} if phase == "early-session" else {}),
    }
    (attempt / "manifest.json").write_text(json.dumps(manifest))
    report = delayed.verify(attempt, phase=phase)
    assert report["status"] == "verified_capture"
    assert report["overnight_event_date_et"] == event_date
    assert report["regular_session_date_et"] == "2026-12-07"
    checkpoints = report["quote_checkpoints"]
    assert checkpoints["undelayed_window_end"]["status"] == "not_observed"
    assert "symbols" not in checkpoints["undelayed_window_end"]
    assert checkpoints["delayed_window_end"]["status"] == "observed"
    assert checkpoints["capture_deadline"]["status"] == "observed"
    assert checkpoints["delayed_window_end"]["symbols"]["SPY"]["after"]["quote_updates"] == 1
    assert checkpoints["delayed_window_end"]["symbols"]["XLF"]["after"]["quote_updates"] == 0
    assert checkpoints["capture_deadline"]["symbols"]["XLF"]["after"]["quote_updates"] == 1
    assert checkpoints["capture_deadline"]["symbols"]["SPY"]["after"]["quote_updates"] == 1
    assert report["first_post_boundary_quote_received_at_utc"]["XLF"] == (cutoff + tick).isoformat()

    manifest_path = attempt / "manifest.json"
    assert compare.compare(tmp_path, deadline, phase=phase)["reason"] == "capture_not_yet_available"
    capture_available = deadline + tick
    original_manifest = manifest_path.read_bytes()

    class RecoveryClock(datetime):
        @classmethod
        def now(cls, tz):
            return capture_available.astimezone(tz)

    with monkeypatch.context() as recovery:
        recovery.setattr(timed, "now_utc", lambda: capture_available)
        recovery.setattr(delayed, "datetime", RecoveryClock)
        delayed.recover_capture_publication(attempt, phase=phase)
    assert manifest_path.read_bytes() == original_manifest

    read_bytes = Path.read_bytes

    def guard_capture_reads(path):
        if path == manifest_path or path == attempt / "frames.jsonl":
            pytest.fail("Archive bytes were read before publication")
        return read_bytes(path)

    with monkeypatch.context() as early_reader:
        early_reader.setattr(Path, "read_bytes", guard_capture_reads)
        assert (
            compare.compare(tmp_path, deadline, phase=phase)["reason"]
            == "capture_not_yet_available"
        )
        if phase == "overnight-opening":
            assert venues.delayed_venues(tmp_path, deadline)["status"] == "not_observed"
    if phase == "overnight-opening":
        venue_report = venues.delayed_venues(tmp_path, capture_available)
        assert venue_report["manifest_available_at_utc"] == capture_available.isoformat()
        checkpoints = venue_report["checkpoints"]
        assert checkpoints["delayed_window_end"]["symbols"]["XLF"]["after"]["quote_updates"] == 0
        assert checkpoints["capture_deadline"]["symbols"]["XLF"]["after"]["quote_updates"] == 1

    historical = tmp_path / rollout.ARCHIVE / "launch"
    historical.mkdir(parents=True)
    window = delayed.HISTORICAL_WINDOWS[phase]
    unrelated = next(name for name in delayed.HISTORICAL_WINDOWS.values() if name != window)
    quote_archive(historical / f"{unrelated}-sip.json", "sip", mark, [mark])
    assert (
        compare.compare(tmp_path, capture_available, phase=phase)["historical_status"]
        == "not_observed"
    )
    now = capture_available
    elapsed = 0

    class Clock(datetime):
        @classmethod
        def now(cls, tz):
            return now.astimezone(tz)

    def publish_history(wait_seconds):
        nonlocal now, elapsed
        assert wait_seconds == 15
        assert elapsed == 0
        quote_archive(historical / f"{window}-sip.json", "sip", mark, [mark, end])
        assert compare.compare(tmp_path, now, phase=phase)["historical_status"] == "not_observed"
        elapsed += wait_seconds
        now += timedelta(seconds=wait_seconds)

    monkeypatch.setattr(compare, "datetime", Clock)
    monkeypatch.setattr(compare, "monotonic", lambda: elapsed)
    monkeypatch.setattr(compare, "sleep", publish_history)
    reconciliation = compare.compare_when_history_available(tmp_path, 60, phase=phase)
    assert reconciliation["status"] == "compared"
    assert reconciliation["stream_manifest_available_at_utc"] == capture_available.isoformat()
    assert reconciliation["overnight_event_date_et"] == event_date
    compared = reconciliation["checkpoints"]
    assert compared["delayed_window_end"]["symbols"]["SPY"] == {
        "exact_matches": 1,
        "stream_only": 0,
        "historical_only": 0,
        "timestamps_with_unmatched_quotes_in_both_sources": 0,
    }
    assert compared["delayed_window_end"]["symbols"]["XLF"]["stream_only"] == 0
    assert compared["capture_deadline"]["symbols"]["XLF"]["stream_only"] == 1

    args = ["compare_overnight_delayed_quotes.py", "--root", str(tmp_path), "--phase", phase]
    monkeypatch.setattr(sys, "argv", args)
    available = now + tick
    monkeypatch.setattr(timed, "now_utc", lambda: available)
    assert compare.main() == 0
    comparison_path = attempt.parent / "comparison.json"
    assert json.loads(comparison_path.read_bytes()) == reconciliation
    publication = timed.marker_for(comparison_path)
    original_publication = publication.read_bytes()
    assert (
        compare.verify_retained(tmp_path, available - tick, phase=phase)["status"] == "not_observed"
    )
    audit = compare.verify_retained(tmp_path, available, phase=phase)
    assert audit == {
        "status": "verified",
        "phase": phase,
        "available_at_utc": available.isoformat(),
        "comparison_sha256": sha256(comparison_path.read_bytes()).hexdigest(),
        "comparison": reconciliation,
    }
    now = available
    monkeypatch.setattr(sys, "argv", [*args, "--verify", "--as-of", available.isoformat()])
    assert compare.main() == 0
    monkeypatch.setattr(sys, "argv", args)
    monkeypatch.setattr(timed, "now_utc", lambda: available + tick)
    assert compare.main() == 0
    assert publication.read_bytes() == original_publication

    backdated = {**json.loads(original_publication), "available_at_utc": deadline.isoformat()}
    publication.write_text(json.dumps(backdated))
    with pytest.raises(ValueError, match="disagrees with replay at publication"):
        compare.verify_retained(tmp_path, available, phase=phase)
    publication.write_bytes(original_publication)

    history_path = historical / f"{window}-sip.json"
    inspect_window = rollout.inspect_window

    def inspect_then_replace(*args):
        proof = inspect_window(*args)
        quote_archive(history_path, "sip", mark, [])
        return proof

    with monkeypatch.context() as mutation:
        mutation.setattr(rollout, "inspect_window", inspect_then_replace)
        with pytest.raises(ValueError, match="Historical SIP archive changed"):
            compare.compare(tmp_path, now, phase=phase)

    capture_marker = timed.marker_for(manifest_path)
    marker_body = capture_marker.read_bytes()
    capture_marker.write_text(
        json.dumps({**json.loads(marker_body), "available_at_utc": (deadline - tick).isoformat()})
    )
    with pytest.raises(ValueError, match="publication precedes capture completion"):
        compare.compare(tmp_path, now, phase=phase)
    capture_marker.write_bytes(marker_body)

    (attempt / "manifest.json").write_text(
        json.dumps({**manifest, "interruption": "ConnectionClosedError"})
    )
    with pytest.raises(ValueError, match="publication report checksum mismatch"):
        compare.compare(tmp_path, now, phase=phase)
    assert delayed.verify(attempt, phase=phase)["status"] == "incomplete_capture"

    def verify_frames(changes, *, interruption):
        body = "".join(
            json.dumps({"received_at": receipt.isoformat(), "raw": json.dumps(payload)}) + "\n"
            for receipt, payload in changes
        ).encode()
        (attempt / "frames.jsonl").write_bytes(body)
        (attempt / "manifest.json").write_text(
            json.dumps(
                {
                    **manifest,
                    "interruption": interruption,
                    "frames_sha256": sha256(body).hexdigest(),
                }
            )
        )
        return delayed.verify(attempt, phase=phase)["quote_checkpoints"]

    late_ack = list(frames)
    late_ack[2] = (start + delayed.DELAY + tick, frames[2][1])
    late = verify_frames(late_ack, interruption=None)
    assert late["delayed_window_end"]["status"] == "partial"
    assert late["capture_deadline"]["status"] == "partial"

    early_stop = verify_frames(frames[:4], interruption="ConnectionClosedError")
    assert early_stop["delayed_window_end"]["status"] == "partial"
    assert early_stop["delayed_window_end"]["symbols"]["SPY"]["after"]["quote_updates"] == 1
    assert early_stop["capture_deadline"]["status"] == "partial"

    later_stop = verify_frames(frames[:5], interruption="ConnectionClosedError")
    assert later_stop["delayed_window_end"]["status"] == "observed"
    assert later_stop["capture_deadline"]["status"] == "partial"


@pytest.mark.parametrize("phase", delayed.PHASES)
def test_overnight_comparison_preserves_the_observed_cutoff_after_disconnect(
    tmp_path, monkeypatch, phase
):
    start, mark, end = delayed.marks(phase)
    tick = timedelta(microseconds=1)
    started = start + delayed.DELAY - timedelta(seconds=50)
    cutoff = end + delayed.DELAY
    deadline = cutoff + delayed.CAPTURE_GRACE
    history_receipt = deadline + timedelta(seconds=1)
    attempt = delayed.capture_parent(tmp_path, phase) / "capture"
    attempt.mkdir(parents=True)
    frames = [
        (started, {"T": "success", "msg": "connected"}),
        (started, {"T": "success", "msg": "authenticated"}),
        (started, {"T": "subscription", "quotes": ["XLF", "SPY"]}),
        (cutoff - tick, {**quote(mark), "T": "q", "S": "SPY"}),
        (cutoff + tick, {**quote(end - tick), "T": "q", "S": "SPY"}),
    ]
    history = tmp_path / rollout.ARCHIVE / "launch"
    history.mkdir(parents=True)
    window = delayed.HISTORICAL_WINDOWS[phase]
    quote_archive(
        history / f"{window}-sip.json",
        "sip",
        mark,
        [mark, end - tick],
        retrieved_at=history_receipt,
    )

    def write_capture(entries):
        finished = entries[-1][0]
        raw = "".join(
            json.dumps({"received_at": received.isoformat(), "raw": json.dumps([frame])}) + "\n"
            for received, frame in entries
        ).encode()
        (attempt / "frames.jsonl").write_bytes(raw)
        manifest_path = attempt / "manifest.json"
        manifest_path.unlink(missing_ok=True)
        timed.marker_for(manifest_path).unlink(missing_ok=True)
        monkeypatch.setattr(timed, "now_utc", lambda: finished + tick)
        timed.publish_timed_report(
            manifest_path,
            {
                "mode": "capture",
                "endpoint": delayed.URL,
                "feed": delayed.FEED,
                "phase": phase,
                "regular_session_date_et": str(delayed.SESSION),
                "requested_quotes": list(delayed.SYMBOLS),
                "started_at_utc": started.isoformat(),
                "finished_at_utc": finished.isoformat(),
                "frames_sha256": sha256(raw).hexdigest(),
                "interruption": "ConnectionClosedError",
            },
        )

    write_capture(frames[:-1])
    assert (
        compare.compare(tmp_path, history_receipt, phase=phase)["reason"] == "capture_not_verified"
    )
    incomplete_venues = venues.delayed_venues(tmp_path, history_receipt, phase=phase)
    assert incomplete_venues["status"] == "incomplete"
    assert all("symbols" not in row for row in incomplete_venues["checkpoints"].values())

    write_capture(frames)
    partial = compare.compare(tmp_path, history_receipt, phase=phase)
    assert partial["status"] == "partially_compared"
    assert partial["stream_coverage_through_utc"] == (cutoff + tick).isoformat()
    assert partial["checkpoints"]["delayed_window_end"]["symbols"]["SPY"]["exact_matches"] == 1
    assert partial["checkpoints"]["delayed_window_end"]["symbols"]["SPY"]["historical_only"] == 1
    assert partial["checkpoints"]["capture_deadline"] == {
        "receipt_cutoff_utc": deadline.isoformat(),
        "status": "uncompared",
        "stream_coverage": "partial",
    }
    partial_venues = venues.delayed_venues(tmp_path, history_receipt, phase=phase)
    assert partial_venues["status"] == "partially_observed"
    assert partial_venues["stream_coverage_through_utc"] == (cutoff + tick).isoformat()
    observed = partial_venues["checkpoints"]["delayed_window_end"]["symbols"]
    assert observed["SPY"]["after"]["quote_updates"] == 1
    assert partial_venues["checkpoints"]["capture_deadline"] == {
        "receipt_cutoff_utc": deadline.isoformat(),
        "stream_coverage": "partial",
    }

    published_at = history_receipt + tick
    monkeypatch.setattr(timed, "now_utc", lambda: published_at)
    monkeypatch.setattr(compare, "compare_when_history_available", lambda *_, **__: partial)
    monkeypatch.setattr(
        sys,
        "argv",
        ["compare_overnight_delayed_quotes.py", "--root", str(tmp_path), "--phase", phase],
    )
    assert compare.main() == 3
    assert (
        compare.verify_retained(tmp_path, history_receipt, phase=phase)["status"] == "not_observed"
    )
    assert compare.verify_retained(tmp_path, published_at, phase=phase)["comparison"] == partial

    other = next(item for item in delayed.PHASES if item != phase)
    other_attempt = delayed.capture_parent(tmp_path, other) / "capture"
    other_attempt.mkdir(parents=True)
    timed.publish_timed_report(
        other_attempt / "manifest.json", {"mode": "capture", "finished_at_utc": cutoff.isoformat()}
    )
    audit_at = max(published_at, delayed.marks(other)[2] + delayed.DELAY + delayed.CAPTURE_GRACE)
    report = venues.audit(tmp_path, "launch", audit_at)
    valid_key = "original_stream" if phase == "overnight-opening" else "early_session_stream"
    other_key = "early_session_stream" if phase == "overnight-opening" else "original_stream"
    assert report[valid_key] == partial_venues
    assert report[other_key]["status"] == "invalid_archive"


@pytest.mark.parametrize(
    ("outcome", "expected_sleeps"),
    [
        ({"status": "incomplete", "historical_status": "not_observed"}, [15, 1]),
        ({"status": "incomplete", "historical_status": "request_failed"}, []),
        ({"status": "incomplete", "reason": "capture_manifest_missing"}, [15, 1]),
        ({"status": "pending", "reason": "capture_not_yet_available"}, [15, 1]),
        ({"status": "pending", "reason": "capture_window_open"}, []),
    ],
)
def test_wait_for_overnight_history_is_bounded_and_refusal_is_terminal(
    tmp_path, monkeypatch, outcome, expected_sleeps
):
    sleeps = []
    monkeypatch.setattr(compare, "compare", lambda *_, **__: outcome)
    monkeypatch.setattr(compare, "monotonic", lambda: sum(sleeps))
    monkeypatch.setattr(compare, "sleep", sleeps.append)
    assert compare.compare_when_history_available(tmp_path, 16) == outcome
    assert sleeps == expected_sleeps


@pytest.mark.parametrize("phase", ["overnight-opening", "early-session"])
def test_delayed_capture_preserves_the_band_values_and_later_receipts(tmp_path, monkeypatch, phase):
    _, mark, end = delayed.marks(phase)
    early = phase == "early-session"
    expected_mark = "2026-12-07T09:00:00+00:00" if early else "2026-12-07T02:00:00+00:00"
    assert mark.isoformat() == expected_mark
    started = mark - delayed.REFERENCE_LEAD + delayed.DELAY - timedelta(minutes=1)
    cutoff = end + delayed.DELAY
    deadline = cutoff + delayed.CAPTURE_GRACE
    tick = timedelta(microseconds=1)
    band_event = mark if early else mark - timedelta(minutes=5)
    band_received = band_event + delayed.DELAY + (tick if early else timedelta())
    band = {
        "T": "l",
        "S": "SPY",
        "u": 0 if early else 120,
        "d": 0 if early else 80,
        "i": "G",
        "z": "B",
        "t": band_event.isoformat(),
    }
    status = {"T": "s", "S": "SPY", "sc": "2", "rc": "N", "z": "B", "t": (end - tick).isoformat()}
    subscription = {
        "T": "subscription",
        "quotes": ["SPY", "XLF"],
        "lulds": ["SPY", "XLF"],
        "statuses": ["SPY"],
    }
    frames = [
        (started, {"T": "success", "msg": "connected"}),
        (started, {"T": "success", "msg": "authenticated"}),
        (started, subscription),
        (band_received, band),
        (mark + delayed.DELAY, {**quote(mark), "T": "q", "S": "SPY"}),
        (cutoff + tick, status),
    ]
    raw = "".join(
        json.dumps({"received_at": received.isoformat(), "raw": json.dumps([row])}) + "\n"
        for received, row in sorted(frames, key=lambda frame: frame[0])
    ).encode()
    attempt = tmp_path / delayed.ARCHIVE / str(delayed.SESSION) / "capture"
    attempt.mkdir(parents=True)
    (attempt / "frames.jsonl").write_bytes(raw)
    manifest = {
        "mode": "capture",
        "endpoint": delayed.URL,
        "feed": delayed.FEED,
        "regular_session_date_et": str(delayed.SESSION),
        "requested_quotes": list(delayed.SYMBOLS),
        "reference_data_requested": True,
        "started_at_utc": started.isoformat(),
        "finished_at_utc": deadline.isoformat(),
        "frames_sha256": sha256(raw).hexdigest(),
        "interruption": None,
    }
    if early:
        manifest["phase"] = phase
    (attempt / "manifest.json").write_text(json.dumps(manifest))
    report, quotes = delayed.read_capture(attempt, phase=phase)
    assert report["status"] == "verified_capture"
    assert len(quotes["SPY"]) == 1 and quotes["XLF"] == []
    references = report["reference_data"]
    assert references["subscription_covers_reference_start"]
    assert references["acknowledged_symbols"] == {"statuses": ["SPY"], "lulds": ["SPY", "XLF"]}
    checkpoints = references["checkpoints"]
    assert checkpoints["delayed_open"]["coverage"] == {
        "SPY": {"statuses": "observed", "lulds": "observed"},
        "XLF": {"statuses": "subscription_unverified", "lulds": "observed"},
    }
    at_boundary = checkpoints["delayed_open"]["symbols"]["SPY"]
    assert at_boundary["statuses"] == []
    band_record = [
        {
            "event_at_utc": band_event.isoformat(),
            "received_at_utc": band_received.isoformat(),
            "tape": "B",
            "indicator": "G",
            "upper_price": str(band["u"]),
            "lower_price": str(band["d"]),
        }
    ]
    assert at_boundary["lulds"] == ([] if early else band_record)
    assert checkpoints["delayed_window_end"]["symbols"]["SPY"]["lulds"] == band_record
    assert checkpoints["delayed_window_end"]["symbols"]["SPY"]["statuses"] == []
    assert checkpoints["capture_deadline"]["symbols"]["SPY"]["statuses"][0]["reason_code"] == "N"
    if early:
        with pytest.raises(ValueError, match="receipt provenance"):
            delayed.read_capture(attempt)
    else:
        available = deadline + tick
        monkeypatch.setattr(timed, "now_utc", lambda: available)
        timed.publish_timed_report(attempt / "manifest.json", manifest)
        assert venues.delayed_venues(tmp_path, available)["status"] == "verified_capture"
