import base64
import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pandas as pd
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_employment_cutoffs as cutoffs  # noqa: E402
import audit_employment_entry_quote_context as entry_context  # noqa: E402
import audit_employment_quote_window as quotes  # noqa: E402
import observe_employment_entry_quotes as entry_quotes  # noqa: E402
import observe_employment_iex_quotes as stream  # noqa: E402
import observe_employment_release as payroll  # noqa: E402
from compare_iex_opening_quotes import quote_request  # noqa: E402


def test_employment_reference_skips_the_thanksgiving_early_close(tmp_path):
    assert quotes.reference_session() == date(2026, 11, 20)
    mark = quotes.anchor(quotes.RELEASE)
    assert mark.isoformat() == "2026-12-04T13:30:00+00:00"
    before_historical_receipt = mark + quotes.WINDOW + quotes.HISTORICAL_DELAY
    with pytest.raises(ValueError, match="still pending"):
        quotes.audit(tmp_path, before_historical_receipt - timedelta(microseconds=1), fetch=True)
    assert not list(tmp_path.iterdir())


def test_entry_quote_context_needs_all_history_pages_at_its_own_replay_clock(tmp_path, monkeypatch):
    session, comparison = date(2025, 12, 5), date(2025, 12, 12)
    monkeypatch.setattr(entry_quotes, "SESSIONS", {session: "release", comparison: "comparison"})
    mark = pd.Timestamp(entry_quotes.cutoff_for(session))
    minute = pd.Timedelta(minutes=1)
    book = {"bp": 100, "ap": 101, "bs": 1, "as": 1, "bx": "V", "ax": "V"}
    snapshot_row = {**book, "ap": 102, "t": (mark - pd.Timedelta(seconds=1)).isoformat()}
    snapshot_body = json.dumps({"quotes": {"SPY": snapshot_row, "XLF": snapshot_row}}).encode()
    receipt_dir = tmp_path / entry_quotes.ARCHIVE / str(session)
    receipt_dir.mkdir(parents=True)
    (receipt_dir / "capture.json").write_text(
        json.dumps(
            {
                "endpoint": entry_quotes.URL,
                "parameters": entry_quotes.PARAMETERS,
                "session_date_et": str(session),
                "request_started_at_utc": (mark - pd.Timedelta(seconds=2)).isoformat(),
                "response_received_at_utc": mark.isoformat(),
                "http_status": 200,
                "transport_error": None,
                "body_sha256": sha256(snapshot_body).hexdigest(),
                "body": base64.b64encode(snapshot_body).decode(),
            }
        )
    )
    request = quote_request("SPY", mark - minute, mark + minute)
    last_receipt = mark + 3 * minute
    pages = []
    for event, asked, token, received in (
        (mark - minute, request, "next", mark + 2 * minute),
        (mark, {**request, "page_token": "next"}, None, last_receipt),
    ):
        payload = {"quotes": {"SPY": [{**book, "t": event.isoformat()}]}, "next_page_token": token}
        body = json.dumps(payload).encode()
        pages.append(
            {
                "body": base64.b64encode(body).decode(),
                "sha256": sha256(body).hexdigest(),
                "request": asked,
                "retrieved_at_utc": received.isoformat(),
            }
        )
    history = tmp_path / entry_context.ARCHIVE / str(session) / "SPY.json"
    history.parent.mkdir(parents=True)
    history.write_text(json.dumps({"kind": "quotes", "request": request, "pages": pages}))

    at_snapshot = entry_context.audit(tmp_path, mark)["sessions"][str(session)]
    assert at_snapshot["original_snapshot"]["status"] == "verified"
    assert at_snapshot["historical_event_time"]["SPY"]["status"] == "pending"
    after_first = entry_context.audit(
        tmp_path, last_receipt - pd.Timedelta(microseconds=1), reconcile_rest_history=True
    )
    assert after_first["sessions"][str(session)]["historical_event_time"]["SPY"]["status"] == (
        "not_observed"
    )
    assert after_first["sessions"][str(comparison)]["original_snapshot"]["status"] == "pending"
    first_page_only = after_first["sessions"][str(session)]["historical_event_time"]["SPY"]
    assert "rest_record_match" not in first_page_only
    verified = entry_context.audit(tmp_path, last_receipt)["sessions"][str(session)]
    spy = verified["historical_event_time"]["SPY"]
    assert spy["archive"]["page_receipts_utc"][-1] == last_receipt.isoformat()
    assert spy["before"]["spread_sampling"]["sampled_seconds"] == 1
    assert spy["after"]["spread_sampling"]["sampled_seconds"] == 1
    assert verified["historical_event_time"]["XLF"]["status"] == "not_observed"
    assert verified["snapshot_minus_preceding_minute_median_spread_bps"] == {"SPY": 98.517314}
    assert "rest_record_match" not in spy
    compared = entry_context.audit(tmp_path, last_receipt, reconcile_rest_history=True)["sessions"]
    spy_match = compared[str(session)]["historical_event_time"]["SPY"]["rest_record_match"]
    assert spy_match == {
        "status": "compared",
        "exact_records_at_snapshot_event": 0,
        "other_records_at_snapshot_event": 0,
        "newer_event_timestamps_by_rest_response": 0,
        "newer_event_timestamps_after_response_before_cutoff": 0,
    }


def test_entry_quote_record_identity_and_later_event_counts_use_distinct_boundaries():
    mark = pd.Timestamp("2026-12-04T15:00:00Z")
    response = mark - pd.Timedelta(milliseconds=500)
    event = mark - pd.Timedelta(seconds=1)
    later = response + pd.Timedelta(nanoseconds=1)
    snapshot_row = {
        "t": event.isoformat(),
        "bp": 100,
        "ap": 101,
        "bs": 1,
        "as": 2,
        "bx": "V",
        "ax": "V",
        "z": "B",
        "c": ["R"],
    }
    rows = [
        (event, snapshot_row),
        (event, {**snapshot_row, "bs": 3}),
        (response, {**snapshot_row, "t": response.isoformat()}),
        (later, {**snapshot_row, "t": later.isoformat()}),
        (later, {**snapshot_row, "t": later.isoformat(), "bs": 3}),
        (mark, {**snapshot_row, "t": mark.isoformat()}),
    ]
    assert entry_context.compare_historical_rest(rows, snapshot_row, response, mark) == {
        "status": "compared",
        "exact_records_at_snapshot_event": 1,
        "other_records_at_snapshot_event": 1,
        "newer_event_timestamps_by_rest_response": 1,
        "newer_event_timestamps_after_response_before_cutoff": 1,
    }


def test_exact_release_quote_counts_after_and_excludes_the_final_boundary():
    mark = quotes.anchor(quotes.RELEASE)
    start, end = mark - quotes.WINDOW, mark + quotes.WINDOW
    unlocked = {"bp": 100, "ap": 101, "as": 2, "bs": 3}
    locked = {**unlocked, "ap": 100}
    one_sided = {**unlocked, "bs": 0}
    rows = [(start, unlocked), (mark, locked), (mark, one_sided), (end, unlocked)]

    result = quotes.summarize(rows, start, mark, end)
    assert result["before"] == {
        "quote_updates": 1,
        "two_sided_updates": 1,
        "median_spread_bps": 99.502488,
    }
    assert result["after"] == {
        "quote_updates": 2,
        "two_sided_updates": 1,
        "median_spread_bps": 0,
    }
    assert result["at_end_excluded"] == 1
    assert quotes.summarize([], start, mark, end)["before"]["median_spread_bps"] is None


def test_delayed_sip_cadence_uses_nanosecond_exchange_event_boundaries(tmp_path, monkeypatch):
    day = quotes.reference_session()
    mark = quotes.anchor(day)
    end = mark + quotes.WINDOW
    quote = {"bp": 100, "ap": 101, "as": 2, "bs": 3}
    xlf = [
        {**quote, "t": stamp.isoformat()}
        for stamp in (pd.Timestamp(mark) - pd.Timedelta(nanoseconds=1), mark, end)
    ]
    monkeypatch.setattr(
        quotes,
        "archived_pages",
        lambda *args, **kwargs: [{"quotes": {"XLF": xlf}, "next_page_token": None}],
    )
    (tmp_path / f"{day}.json").write_text(
        json.dumps({"pages": [{"retrieved_at_utc": (end + quotes.HISTORICAL_DELAY).isoformat()}]})
    )
    standard = quotes.audit(tmp_path, end, reference_only=True)
    cadence = quotes.audit(tmp_path, end, reference_only=True, include_event_cadence=True)
    event = cadence["reference"].pop("event_cadence")
    assert cadence == standard
    assert cadence["original_quote_receipt_times"] == "unobserved"
    assert event["XLF"]["before"]["longest_gap_milliseconds"] == 59999.999999
    assert event["XLF"]["after"]["quote_updates"] == 1
    assert event["XLF"]["after"]["longest_gap_milliseconds"] == 60000.0
    assert event["SPY"]["before"]["seconds_with_two_sided_update"] == 0


def test_stream_replay_keeps_late_quotes_out_of_each_original_receipt_window(tmp_path):
    mark = quotes.anchor(quotes.RELEASE)
    start, end = mark - quotes.WINDOW, mark + quotes.WINDOW
    started, finished = start - timedelta(seconds=5), end + stream.GRACE
    hello = [
        (started, {"T": "success", "msg": "connected"}),
        (started, {"T": "success", "msg": "authenticated"}),
        (started, {"T": "subscription", "quotes": list(quotes.SYMBOLS)}),
    ]
    example = {"T": "q", "S": "XLF", "bp": 100, "ap": 101, "bs": 3, "as": 2}
    late = timedelta(microseconds=1)
    events = [
        (mark, {**example, "t": start.isoformat()}),
        (mark + late, {**example, "t": (mark - late).isoformat()}),
        (end, {**example, "t": mark.isoformat()}),
        (end + late, {**example, "t": (end - late).isoformat()}),
    ]

    def archive(rows, failure=None, *, directory=tmp_path, mode="capture"):
        directory.mkdir(parents=True, exist_ok=True)
        raw = "".join(
            json.dumps({"received_at": receipt.isoformat(), "raw": json.dumps([message])}) + "\n"
            for receipt, message in rows
        ).encode()
        (directory / "frames.jsonl").write_bytes(raw)
        (directory / "manifest.json").write_text(
            json.dumps(
                {
                    "endpoint": stream.URL,
                    "feed": "iex",
                    "requested_quotes": quotes.SYMBOLS,
                    "session_date_et": quotes.RELEASE.isoformat(),
                    "mode": mode,
                    "started_at": started.isoformat(),
                    "finished_at": finished.isoformat(),
                    "interruption": failure,
                    "frames_sha256": sha256(raw).hexdigest(),
                }
            )
        )

    archive([*hello, *events])
    report = stream.verify(tmp_path)
    assert report["transport_complete"]
    assert report["symbols"]["SPY"]["received_by_window_end"]["before"]["quote_updates"] == 0
    xlf = report["symbols"]["XLF"]
    assert xlf["event_window"]["before"]["quote_updates"] == 2
    assert xlf["event_window"]["after"]["quote_updates"] == 2
    assert xlf["received_by_window_end"]["before"]["quote_updates"] == 1
    assert xlf["received_by_window_end"]["after"]["quote_updates"] == 1
    assert "receipt_cadence" not in report

    cadence = stream.verify(tmp_path, include_receipt_cadence=True)["receipt_cadence"]
    assert cadence["status"] == "verified"
    assert cadence["symbols"]["XLF"]["before"]["two_sided_updates"] == 0
    assert cadence["symbols"]["XLF"]["after"] == {
        "quote_updates": 2,
        "two_sided_updates": 2,
        "quote_events_before_window": 2,
        "seconds_with_two_sided_update": 1,
        "seconds_in_window": 60,
        "longest_gap_milliseconds": 59999.999,
    }

    parent = tmp_path / stream.ARCHIVE / quotes.RELEASE.isoformat()
    archive(hello, directory=parent / f"iex-{'a' * 32}", mode="preflight")
    before = cutoffs.audit(tmp_path, finished - late)
    assert before["premarket_live_iex"]["status"] == "pending"
    with_preflight = cutoffs.audit(tmp_path, finished)
    assert with_preflight["premarket_live_iex"]["status"] == "not_observed"
    assert with_preflight["premarket_historical_sip"]["release_date"]["status"] == "pending"
    archive([*hello, *events], directory=parent / f"iex-{'b' * 32}")
    observed = cutoffs.audit(tmp_path, finished)["premarket_live_iex"]
    assert observed["status"] == "verified"
    assert observed["report"] == report

    def stage_start(suffix, mode, at):
        directory = parent / f"iex-{suffix * 32}"
        directory.mkdir()
        (directory / stream.CAPTURE_START_FILE).write_text(
            json.dumps(
                {
                    "feed": "iex",
                    "session_date_et": quotes.RELEASE.isoformat(),
                    "mode": mode,
                    "started_at": at.isoformat(),
                }
            )
        )
        return directory

    stage_start("d", "preflight", finished - late)
    future = stage_start("e", "capture", finished + late)
    assert cutoffs.audit(tmp_path, finished)["premarket_live_iex"] == observed
    (future / "manifest.json").write_text("unreadable future manifest")
    assert cutoffs.audit(tmp_path, finished)["premarket_live_iex"] == observed
    assert cutoffs.audit(tmp_path, finished + late)["premarket_live_iex"]["status"] == "unverified"

    archive([*hello, *events], directory=parent / f"iex-{'c' * 32}")
    ambiguous = cutoffs.audit(tmp_path, finished)["premarket_live_iex"]
    assert ambiguous["status"] == "unverified"
    assert "Multiple IEX market captures" in ambiguous["detail"]

    archive([*hello, *events, (finished, {"T": "error", "code": 407})], "Alpaca stream error 407")
    lost = stream.verify(tmp_path)
    assert not lost["transport_complete"]
    assert lost["symbols"] == report["symbols"]
    assert stream.verify(tmp_path, include_receipt_cadence=True)["receipt_cadence"] == {
        "status": "transport_incomplete",
    }
    (tmp_path / "frames.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="provenance disagrees"):
        stream.verify(tmp_path)


def test_receipt_cadence_counts_bursts_and_skips_unusable_quotes():
    start = quotes.anchor(quotes.RELEASE)
    end = start + timedelta(seconds=3)
    quote = {"bp": 100, "ap": 101, "bs": 2, "as": 1}
    result = stream.receipt_cadence(
        [
            (start, start, quote),
            (start + timedelta(milliseconds=240), start, quote),
            (start + timedelta(seconds=1), start, {**quote, "as": 0}),
            (start + timedelta(seconds=2), start, quote),
            (end, end, quote),
        ],
        start,
        end,
    )
    assert result == {
        "quote_updates": 4,
        "two_sided_updates": 3,
        "quote_events_before_window": 0,
        "seconds_with_two_sided_update": 2,
        "seconds_in_window": 3,
        "longest_gap_milliseconds": 1760.0,
    }


def test_mixed_iex_frames_keep_status_receipt_clocks_separate_from_quote_coverage(tmp_path):
    mark = quotes.anchor(quotes.RELEASE)
    start, end = mark - quotes.WINDOW, mark + quotes.WINDOW
    subscribed = start - timedelta(seconds=5)
    late = timedelta(microseconds=1)
    ack = {
        "T": "subscription",
        "quotes": list(quotes.SYMBOLS),
        "statuses": list(quotes.SYMBOLS),
    }
    quote = {"T": "q", "S": "XLF", "bp": 100, "ap": 101, "bs": 3, "as": 2}
    status = {"T": "s", "S": "XLF", "z": "B", "sc": "2", "t": start.isoformat()}
    frames = [
        (subscribed, [{"T": "success", "msg": "connected"}]),
        (subscribed, [{"T": "success", "msg": "authenticated"}]),
        (subscribed, [ack]),
        (mark, [status, {**quote, "t": start.isoformat()}]),
        (mark + late, [{**status, "sc": "3", "t": (mark - late).isoformat()}]),
        (end + late, [{**status, "t": (end - late).isoformat()}]),
    ]
    wire = "".join(
        json.dumps({"received_at": received.isoformat(), "raw": json.dumps(rows)}) + "\n"
        for received, rows in frames
    ).encode()
    (tmp_path / "frames.jsonl").write_bytes(wire)
    (tmp_path / "manifest.json").write_text(
        json.dumps(
            {
                "endpoint": stream.URL,
                "feed": "iex",
                "requested_quotes": quotes.SYMBOLS,
                "requested_statuses": quotes.SYMBOLS,
                "session_date_et": quotes.RELEASE.isoformat(),
                "mode": "capture",
                "started_at": subscribed.isoformat(),
                "finished_at": (end + stream.GRACE).isoformat(),
                "interruption": None,
                "frames_sha256": sha256(wire).hexdigest(),
            }
        )
    )
    report = stream.verify(tmp_path)
    assert report["transport_complete"]
    assert report["status_subscription"]["acknowledged_symbols"] == list(quotes.SYMBOLS)
    xlf_quotes = report["symbols"]["XLF"]["received_by_window_end"]
    assert xlf_quotes["before"]["quote_updates"] == 1
    assert xlf_quotes["after"]["quote_updates"] == 0
    statuses = report["status_observations"]["symbols"]
    assert statuses["XLF"]["messages_through_capture"] == 3
    assert statuses["XLF"]["at_scheduled_release"]["state"] == "exchange_halt"
    assert statuses["XLF"]["at_window_end"]["state"] == "resumed"
    assert statuses["XLF"]["at_window_end"]["received_at_utc"] == (mark + late).isoformat()
    assert statuses["SPY"]["at_window_end"]["state"] == "exchange_status_unverified"


def test_status_replay_distinguishes_a_missing_ack_and_a_late_subscription():
    mark = quotes.anchor(quotes.RELEASE)
    subscribed = mark + timedelta(seconds=1)
    end = mark + quotes.WINDOW
    results = stream.status_checkpoints([], ("SPY",), subscribed, mark, end)["symbols"]
    assert results["XLF"]["status"] == "subscription_unverified"
    assert results["SPY"]["at_scheduled_release"]["state"] == "subscription_after_cutoff"
    assert results["SPY"]["at_window_end"]["state"] == "exchange_status_unverified"


def test_payroll_receipts_keep_source_arrivals_and_revisions_visible_on_their_own_clocks(tmp_path):
    mark = quotes.anchor(quotes.RELEASE)
    one_second = timedelta(seconds=1)
    directory = tmp_path / payroll.ARCHIVE / quotes.RELEASE.isoformat()
    directory.mkdir(parents=True)

    def bls_payload(november=None):
        series = [{"year": "2026", "period": "M10", "value": "100"}]
        if november is not None:
            series.append({"year": "2026", "period": "M11", "value": november})
        return json.dumps(
            {
                "status": "REQUEST_SUCCEEDED",
                "Results": {"series": [{"seriesID": payroll.BLS_SERIES, "data": series}]},
            }
        ).encode()

    def save(source, received, body, *, status=200):
        endpoint, params = payroll.SOURCES[source]
        path = directory / f"{received:%Y%m%dT%H%M%S%fZ}-{source}.json"
        path.write_text(
            json.dumps(
                {
                    "source": source,
                    "endpoint": endpoint,
                    "request": params,
                    "requested_at_utc": (received - one_second).isoformat(),
                    "received_at_utc": received.isoformat(),
                    "http_status": status,
                    "error": None,
                    "sha256": sha256(body).hexdigest(),
                    "body": base64.b64encode(body).decode("ascii"),
                }
            )
        )
        return path

    fred_october = b"observation_date,PAYEMS\n2026-10-01,100.0\n2026-11-01,.\n"
    save("bls", mark - one_second, bls_payload())
    save("fred", mark - one_second, fred_october)
    save("bls", mark + one_second, bls_payload("101"))
    save("fred", mark + one_second, fred_october)
    save("bls", mark + 2 * one_second, bls_payload("999"), status=500)
    save("bls", mark + 3 * one_second, bls_payload("102"))
    save("fred", mark + 4 * one_second, fred_october.replace(b"2026-11-01,.", b"2026-11-01,102"))

    initial = payroll.audit(directory, mark)["sources"]
    assert all(source["first_response_with_target"] is None for source in initial.values())
    at_boundary = payroll.audit(directory, mark + one_second)["sources"]
    assert at_boundary["bls"]["first_response_with_target"]["target_value"] == "101"
    assert at_boundary["fred"]["first_response_with_target"] is None

    result = payroll.audit(directory, mark + 4 * one_second)
    assert result["actual_bls_news_release_receipt"] == "unverified"
    bls, fred = (result["sources"][name] for name in ("bls", "fred"))
    assert [row["target_value"] for row in bls["target_value_changes"]] == ["101", "102"]
    assert (
        bls["last_response_without_target_before_first"]["received_at_utc"]
        == (mark - one_second).isoformat()
    )
    assert bls["errors"][0]["reason"] == "Payroll request returned 500"
    assert (
        fred["first_response_with_target"]["received_at_utc"] == (mark + 4 * one_second).isoformat()
    )
    audit = cutoffs.audit(tmp_path, mark + 3 * one_second)
    boundaries = audit["payroll_local_receipts"]
    assert audit["actual_bls_news_release_receipt"] == "unverified"
    scheduled = boundaries["at_scheduled_release"]["sources"]
    assert all(source["first_response_with_target"] is None for source in scheduled.values())
    assert boundaries["at_end_of_release_window"]["status"] == "pending"
    current = boundaries["at_audit"]["sources"]
    assert current["bls"]["first_response_with_target"]["target_value"] == "101"
    assert current["bls"]["latest_response"]["target_value"] == "102"
    assert current["fred"]["first_response_with_target"] is None


def test_payroll_csv_refuses_wrong_identity_and_duplicate_months():
    with pytest.raises(ValueError, match="series header"):
        payroll.read_fred(b"observation_date,PAYNSA\n2026-11-01,1\n")
    with pytest.raises(ValueError, match="distinct month-start"):
        payroll.read_fred(b"observation_date,PAYEMS\n2026-11-01,1\n2026-11-01,2\n")


def test_regular_entry_quote_observer_requires_the_response_by_the_cutoff(tmp_path):
    session = quotes.RELEASE
    cutoff = entry_quotes.cutoff_for(session)
    row = {"t": "2026-12-04T14:59:59.999999500Z", "bp": 99, "ap": 101, "bs": 1, "as": 2}
    body = json.dumps({"quotes": {"SPY": row, "XLF": {**row, "ap": 98}}}).encode()
    source = {
        "endpoint": entry_quotes.URL,
        "parameters": entry_quotes.PARAMETERS,
        "session_date_et": session.isoformat(),
        "request_started_at_utc": (cutoff - timedelta(seconds=2)).isoformat(),
        "response_received_at_utc": cutoff.isoformat(),
        "http_status": 200,
        "transport_error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }
    path = tmp_path / entry_quotes.ARCHIVE / session.isoformat() / "capture.json"
    path.parent.mkdir(parents=True)
    path.write_text(json.dumps(source))
    report = entry_quotes.replay(path, session)
    assert report["response_received_by_cutoff"]
    assert report["symbols"]["XLF"]["status"] == "unusable"
    assert report["symbols"]["SPY"] == {
        "status": "two_sided",
        "event_at_utc": "2026-12-04T14:59:59.999999500+00:00",
        "age_ms_at_cutoff": 0.0005,
        "quoted_spread_bps": 200.0,
    }
    combined = cutoffs.audit(tmp_path, cutoff)["regular_entry_iex"][session.isoformat()]
    assert combined["status"] == "incomplete_quotes"
    assert combined["quote_blockers"] == {"XLF": "unusable"}

    source["response_received_at_utc"] = (cutoff + timedelta(microseconds=1)).isoformat()
    path.write_text(json.dumps(source))
    report = entry_quotes.replay(path, session)
    assert not report["response_received_by_cutoff"]
    assert report["symbols"] == {
        symbol: {"status": "response_after_cutoff"} for symbol in quotes.SYMBOLS
    }
    before_receipt = cutoffs.audit(tmp_path, cutoff)
    assert before_receipt["regular_entry_iex"][session.isoformat()]["status"] == "not_observed"
    assert before_receipt["premarket_historical_sip"]["release_date"]["status"] == "not_observed"
    at_receipt = cutoffs.audit(tmp_path, cutoff + timedelta(microseconds=1))
    assert at_receipt["regular_entry_iex"][session.isoformat()]["status"] == "late"
    assert (
        at_receipt["regular_entry_iex"][entry_quotes.COMPARISON.isoformat()]["status"] == "pending"
    )

    source["body"] = base64.b64encode(body + b" ").decode()
    path.write_text(json.dumps(source))
    with pytest.raises(ValueError, match="provenance disagrees"):
        entry_quotes.replay(path, session)


def test_regular_entry_quote_reports_data_age_without_a_strategy_threshold():
    cutoff = entry_quotes.cutoff_for(entry_quotes.COMPARISON)
    session_open = cutoff - entry_quotes.OPENING_WINDOW
    row = {"bp": 99, "ap": 101, "bs": 1, "as": 2}
    old = entry_quotes.quote_observation(
        {**row, "t": "2026-12-11T14:31:00Z"}, cutoff, cutoff, session_open=session_open
    )
    assert old["status"] == "two_sided"
    assert old["age_ms_at_cutoff"] == 1_740_000
    prior = entry_quotes.quote_observation(
        {**row, "t": "2026-12-11T14:29:59Z"}, cutoff, cutoff, session_open=session_open
    )
    assert prior["status"] == "before_regular_open"
    future = entry_quotes.quote_observation(
        {**row, "t": "2026-12-11T15:00:00.000000001Z"}, cutoff, cutoff, session_open=session_open
    )
    assert future == {"status": "event_after_receipt"}


def test_regular_entry_audit_distinguishes_receipt_integrity_from_quote_coverage(tmp_path):
    session = quotes.RELEASE
    cutoff = entry_quotes.cutoff_for(session)
    path = tmp_path / entry_quotes.ARCHIVE / session.isoformat() / "capture.json"
    path.parent.mkdir(parents=True)

    def save(rows, *, received=cutoff, status=200, corrupt=False):
        body = json.dumps({"quotes": rows}).encode()
        path.write_text(
            json.dumps(
                {
                    "endpoint": entry_quotes.URL,
                    "parameters": entry_quotes.PARAMETERS,
                    "session_date_et": session.isoformat(),
                    "request_started_at_utc": (cutoff - timedelta(seconds=2)).isoformat(),
                    "response_received_at_utc": received.isoformat(),
                    "http_status": status,
                    "transport_error": None,
                    "body_sha256": sha256(body).hexdigest() if not corrupt else "wrong",
                    "body": base64.b64encode(body).decode(),
                }
            )
        )

    def audit(at=cutoff):
        return cutoffs.audit(tmp_path, at)["regular_entry_iex"][session.isoformat()]

    save({})
    empty = audit()
    assert empty["status"] == "incomplete_quotes"
    assert empty["quote_blockers"] == {"SPY": "missing", "XLF": "missing"}

    good = {"t": "2026-12-04T14:59:59Z", "bp": 99, "ap": 101, "bs": 1, "as": 2}
    save({"SPY": good, "XLF": {**good, "t": "2026-12-04T14:29:59Z"}})
    assert audit()["quote_blockers"] == {"XLF": "before_regular_open"}
    save({"SPY": good, "XLF": {**good, "t": "2026-12-04T14:31:00Z"}})
    observed = audit()
    assert observed["status"] == "verified"
    assert observed["report"]["symbols"]["XLF"]["age_ms_at_cutoff"] == 1_740_000

    save({}, status=503)
    assert audit()["status"] == "request_failed"

    later = cutoff + timedelta(microseconds=1)
    save({}, received=later, corrupt=True)
    assert audit()["status"] == "not_observed"
    assert audit(later)["status"] == "unverified"


def test_entry_comparison_needs_both_scheduled_receipts_and_preserves_their_clocks(tmp_path):
    release, control = quotes.RELEASE, entry_quotes.COMPARISON
    control_cutoff = entry_quotes.cutoff_for(control)

    def record(day, spread_and_age, *, late=False):
        cutoff = entry_quotes.cutoff_for(day)
        received = cutoff + timedelta(microseconds=1) if late else cutoff
        rows = {
            symbol: {
                "t": (cutoff - timedelta(milliseconds=age)).isoformat(),
                "bp": 100 - half_spread,
                "ap": 100 + half_spread,
                "bs": 1,
                "as": 1,
            }
            for symbol, (half_spread, age) in spread_and_age.items()
        }
        body = json.dumps({"quotes": rows}).encode()
        path = tmp_path / entry_quotes.ARCHIVE / day.isoformat() / "capture.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "endpoint": entry_quotes.URL,
                    "parameters": entry_quotes.PARAMETERS,
                    "session_date_et": day.isoformat(),
                    "request_started_at_utc": (cutoff - timedelta(seconds=2)).isoformat(),
                    "response_received_at_utc": received.isoformat(),
                    "http_status": 200,
                    "transport_error": None,
                    "body_sha256": sha256(body).hexdigest(),
                    "body": base64.b64encode(body).decode(),
                }
            )
        )
        return sha256(path.read_bytes()).hexdigest()

    def compare(at):
        return cutoffs.audit(tmp_path, at, compare_entry_quotes=True)["regular_entry_comparison"]

    release_receipt = record(release, {"SPY": (1, 500), "XLF": (0, 2000)})
    early = compare(control_cutoff - timedelta(microseconds=1))
    assert early["status"] == "pending"
    assert early["status_by_session"] == {str(release): "verified", str(control): "pending"}
    assert "release_minus_comparison" not in early

    control_quotes = {"SPY": (0.5, 250), "XLF": (0.25, 1000)}
    record(control, control_quotes, late=True)
    late = compare(control_cutoff + timedelta(microseconds=1))
    assert late["status"] == "incomplete"
    assert late["status_by_session"][str(control)] == "late"
    assert "release_minus_comparison" not in late

    control_receipt = record(control, control_quotes)
    paired = compare(control_cutoff)
    assert paired["status"] == "paired"
    assert paired["receipt_sha256_by_session"] == {
        str(release): release_receipt,
        str(control): control_receipt,
    }
    assert paired["release_minus_comparison"] == {
        "SPY": {"age_ms_at_cutoff": 250, "quoted_spread_bps": 100},
        "XLF": {"age_ms_at_cutoff": 1000, "quoted_spread_bps": -50},
    }
    assert compare(control_cutoff - timedelta(microseconds=1)) == early
    assert "regular_entry_comparison" not in cutoffs.audit(tmp_path, control_cutoff)


def test_market_context_links_the_completed_opening_capture_to_earlier_evidence(
    tmp_path, monkeypatch
):
    session = quotes.RELEASE
    opening, deadline = cutoffs.opening_stream.opening_bounds(
        session, minutes=cutoffs.opening_stream.MODEL_MINUTES
    )
    cutoff = entry_quotes.cutoff_for(session)
    finished = deadline + timedelta(seconds=1)
    parent = cutoffs.opening_stream.opening_archive(
        tmp_path, session, cutoffs.opening_stream.MODEL_MINUTES
    )
    attempt = parent / "iex-fixture"
    attempt.mkdir(parents=True)
    manifest = json.dumps(
        {"started_at": opening.isoformat(), "finished_at": finished.isoformat()}
    ).encode()
    (attempt / "manifest.json").write_bytes(manifest)
    early_status = {"as_of_utc": cutoff.isoformat(), "symbols": {"XLF": {"state": "exchange_halt"}}}
    late_status = {"as_of_utc": deadline.isoformat(), "symbols": {"XLF": {"state": "resumed"}}}
    calls = []

    def verify(path, day, start, stop, *, minutes):
        calls.append((path, day, start, stop, minutes))
        return {
            "status": "verified",
            "manifest_sha256": sha256(manifest).hexdigest(),
            "frames_sha256": "fixture-frames",
            "model_input_cutoff": {
                "cutoff_at_utc": cutoff.isoformat(),
                "complete_minute_grid_at_cutoff": False,
            },
            "live_cutoff_observation": {
                "status": "verified",
                "trading_status_at_cutoff": early_status,
            },
            "trading_status_observations": {
                "continuous_subscription": True,
                "cutoffs": [early_status, late_status],
            },
        }

    monkeypatch.setattr(cutoffs.opening_verifier, "verify_attempt", verify)

    def board_audit(path, as_of):
        assert path == tmp_path / cutoffs.halt_board.ARCHIVE
        return {"board_as_of_utc": as_of.isoformat()}

    monkeypatch.setattr(cutoffs.halt_board, "audit", board_audit)

    def observe(at):
        return cutoffs.audit(tmp_path, at, include_market_context=True)["market_context"]

    assert observe(cutoff)["opening_iex_at_regular_entry"]["status"] == "pending"
    assert observe(deadline)["opening_iex_at_regular_entry"]["status"] == "not_observed"
    assert calls == []
    actual = observe(finished)
    assert calls == [(attempt, session, opening, deadline, cutoffs.opening_stream.MODEL_MINUTES)]
    assert (
        actual["public_halt_notices"]["at_regular_entry"]["board_as_of_utc"] == cutoff.isoformat()
    )
    assert actual["public_halt_notices"]["at_audit"]["board_as_of_utc"] == finished.isoformat()
    context = actual["opening_iex_at_regular_entry"]
    assert context["status"] == "verified"
    assert context["opening_bar_cutoff_reason"] == "opening_bars_unavailable_at_cutoff"
    assert context["trading_status_received_by_cutoff"] == early_status
    assert context["live_cutoff_observation"]["trading_status_at_cutoff"] == early_status
    assert "resumed" not in json.dumps(context)
    assert "market_context" not in cutoffs.audit(tmp_path, finished)

    other = parent / "iex-second"
    other.mkdir()
    (other / "manifest.json").write_bytes(manifest)
    assert observe(finished)["opening_iex_at_regular_entry"]["status"] == "unverified"
