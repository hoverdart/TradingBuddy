import base64
import json
import sys
from datetime import date, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_employment_quote_window as quotes  # noqa: E402
import observe_employment_entry_quotes as entry_quotes  # noqa: E402
import observe_employment_iex_quotes as stream  # noqa: E402
import observe_employment_release as payroll  # noqa: E402


def test_employment_reference_skips_the_thanksgiving_early_close(tmp_path):
    assert quotes.reference_session() == date(2026, 11, 20)
    mark = quotes.anchor(quotes.RELEASE)
    assert mark.isoformat() == "2026-12-04T13:30:00+00:00"
    before_historical_receipt = mark + quotes.WINDOW + quotes.HISTORICAL_DELAY
    with pytest.raises(ValueError, match="still pending"):
        quotes.audit(tmp_path, before_historical_receipt - timedelta(microseconds=1), fetch=True)
    assert not list(tmp_path.iterdir())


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

    def archive(rows, failure=None):
        raw = "".join(
            json.dumps({"received_at": receipt.isoformat(), "raw": json.dumps([message])}) + "\n"
            for receipt, message in rows
        ).encode()
        (tmp_path / "frames.jsonl").write_bytes(raw)
        (tmp_path / "manifest.json").write_text(
            json.dumps(
                {
                    "endpoint": stream.URL,
                    "feed": "iex",
                    "requested_quotes": quotes.SYMBOLS,
                    "session_date_et": quotes.RELEASE.isoformat(),
                    "mode": "capture",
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

    archive([*hello, *events, (finished, {"T": "error", "code": 407})], "Alpaca stream error 407")
    lost = stream.verify(tmp_path)
    assert not lost["transport_complete"]
    assert lost["symbols"] == report["symbols"]
    (tmp_path / "frames.jsonl").write_text("{}\n")
    with pytest.raises(ValueError, match="provenance disagrees"):
        stream.verify(tmp_path)


def test_payroll_receipts_keep_source_arrivals_and_revisions_visible_on_their_own_clocks(tmp_path):
    mark = quotes.anchor(quotes.RELEASE)
    one_second = timedelta(seconds=1)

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
        path = tmp_path / f"{received:%Y%m%dT%H%M%S%fZ}-{source}.json"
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

    initial = payroll.audit(tmp_path, mark)["sources"]
    assert all(source["first_response_with_target"] is None for source in initial.values())
    at_boundary = payroll.audit(tmp_path, mark + one_second)["sources"]
    assert at_boundary["bls"]["first_response_with_target"]["target_value"] == "101"
    assert at_boundary["fred"]["first_response_with_target"] is None

    result = payroll.audit(tmp_path, mark + 4 * one_second)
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
    path = tmp_path / "capture.json"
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

    source["response_received_at_utc"] = (cutoff + timedelta(microseconds=1)).isoformat()
    path.write_text(json.dumps(source))
    report = entry_quotes.replay(path, session)
    assert not report["response_received_by_cutoff"]
    assert report["symbols"] == {
        symbol: {"status": "response_after_cutoff"} for symbol in quotes.SYMBOLS
    }

    source["body"] = base64.b64encode(body + b" ").decode()
    path.write_text(json.dumps(source))
    with pytest.raises(ValueError, match="provenance disagrees"):
        entry_quotes.replay(path, session)


def test_regular_entry_quote_reports_data_age_without_a_strategy_threshold():
    cutoff = entry_quotes.cutoff_for(entry_quotes.COMPARISON)
    row = {"bp": 99, "ap": 101, "bs": 1, "as": 2}
    old = entry_quotes.quote_observation({**row, "t": "2026-12-11T14:31:00Z"}, cutoff, cutoff)
    assert old["status"] == "two_sided"
    assert old["age_ms_at_cutoff"] == 1_740_000
    prior = entry_quotes.quote_observation({**row, "t": "2026-12-11T14:29:59Z"}, cutoff, cutoff)
    assert prior["status"] == "before_regular_open"
    future = entry_quotes.quote_observation(
        {**row, "t": "2026-12-11T15:00:00.000000001Z"}, cutoff, cutoff
    )
    assert future == {"status": "event_after_receipt"}
