import base64
import importlib
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.data.alpaca_receipts import ReceiptPage

TICK = timedelta(microseconds=1)
VALUES = {"o": 100, "h": 102, "l": 99, "c": 101, "v": 20}


@pytest.fixture
def history(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("audit_productivity_opening_history")


@pytest.mark.parametrize("symbol", ["XLF", "IWM"])
def test_release_window_preserves_gaps_and_checks_bound_requests(history, tmp_path, symbol):
    audit = importlib.import_module("audit_c27_historical_window")
    day = "2025-05-13"
    release = audit.stamp(f"{day}T15:00:00+00:00")
    started = release + timedelta(days=1)
    binding = audit.window_plan(
        [(day, release)],
        {
            "report_sha256": "fixture",
            "available_at_utc": (started - TICK).isoformat(),
        },
        feed="iex",
        symbols=(symbol, "SPY"),
        scope="fixture",
    )
    request = binding["dates"][day]["request"]
    assert request["start"] == f"{day}T14:59:00+00:00"
    assert request["end"] == f"{day}T15:59:00+00:00"
    assert request["feed"] == "iex"
    assert request["symbols"] == f"{symbol},SPY"

    def bar(minute):
        return {"t": (release + (minute - 1) * audit.MINUTE).isoformat(), **VALUES}

    payload = {
        "bars": {
            symbol: [bar(minute) for minute in range(61) if minute not in (0, 31)],
            "SPY": [bar(minute) for minute in range(61) if minute != 12],
        },
        "next_page_token": None,
    }

    class Client:
        def pages(self, kind, parameters):
            assert kind == "bars" and parameters == request
            yield ReceiptPage(
                json.dumps(payload).encode(),
                payload,
                parameters,
                (started + 2 * TICK).isoformat(),
                (started + TICK).isoformat(),
            )

    archive = tmp_path.resolve()
    archive_path = archive / day / "historical-bars.json"
    audit.archived_response_bytes(archive_path, "bars", request, Client())
    evidence = audit.reconstruct(archive, binding, started)
    row = evidence["coverage"][day]
    assert row["missing_minute_numbers_by_symbol"] == {symbol: [0, 31], "SPY": [12]}
    assert row["post_release_paired_minutes"] == {"5": 5, "15": 14, "30": 29, "60": 58}
    assert evidence["sessions_complete_including_preceding_minute"] == dict.fromkeys(
        ("5", "15", "30", "60"), 0
    )
    with pytest.raises(ValueError, match="Wrong request"):
        history.reconstruct_window(archive_path.parent, day, {**request, "feed": "sip"}, started)

    archive_path.unlink()
    payload["bars"][symbol].append(bar(61))
    audit.archived_response_bytes(archive_path, "bars", request, Client())
    with pytest.raises(ValueError, match="Unexpected or duplicate historical IEX minute bar"):
        audit.reconstruct(archive, binding, started)


def archive_vintage(history, archive, name, pages, *, handoff=None):
    start = history.SLOTS[name]
    folder = archive / history.RELATIVE / "scheduled" / name
    folder.mkdir(parents=True)
    path = folder / "historical-bars.json"
    params = history.request_parameters(history.market.SESSION)
    receipts, request = [], params
    for index, payload in enumerate(pages):
        body = json.dumps(payload).encode()
        received = start + (2 * index + 1) * TICK
        receipts.append(
            {
                "body": base64.b64encode(body).decode(),
                "sha256": sha256(body).hexdigest(),
                "request": request,
                "response_received_at_utc": received.isoformat(),
                "retrieved_at_utc": (handoff or received + TICK).isoformat(),
            }
        )
        request = {**params, "page_token": payload.get("next_page_token")}
    path.write_text(json.dumps({"kind": "bars", "request": params, "pages": receipts}))
    return folder


def test_history_gates_comparison_and_keeps_missing_opening_snapshots_missing(
    history, monkeypatch, tmp_path
):
    publication = importlib.import_module("opening_receipt_publication")
    archive = tmp_path.resolve()
    start = history.SLOTS["morning"]
    grid = history.minute_grid(history.market.SESSION)
    sample = {"t": grid[0].isoformat(), **VALUES}
    history_page = {"bars": {"IWM": [sample], "SPY": [sample]}, "next_page_token": None}
    folder = archive_vintage(history, archive, "morning", [history_page])
    available = start + 3 * TICK
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    reconstructed, _ = history.reconstruct(
        folder, history.market.SESSION, start, start + history.WINDOW
    )
    publication.publish_timed_report(
        folder / "history-receipt.json",
        {
            **reconstructed,
            "transport": {"client": "HistoricalReceiptClient", "requests_version": "test"},
        },
    )
    assert history.audit(archive, available - TICK)["historical_vintages"]["morning"] == {
        "status": "pending"
    }

    snapshots = {
        f"m{index:02d}_{poll}": {"status": "unobserved"}
        for index in range(1, 31)
        for poll in ("first", "second")
    }
    original_time = grid[0] + timedelta(seconds=65)
    snapshots["m01_first"] = {
        "status": "observed",
        "available_at_utc": original_time.isoformat(),
        "published_by_deadline": False,
        "symbols": {
            "IWM": {"minute_bar": history.market.bar_coverage(sample, original_time, grid[0])},
            "SPY": {"status": "missing"},
        },
    }
    snapshots["m01_second"] = {
        **snapshots["m01_first"],
        "symbols": {
            "IWM": {
                "minute_bar": history.market.bar_coverage(
                    {**sample, "v": 19}, original_time, grid[0]
                )
            }
        },
    }
    monkeypatch.setattr(history, "snapshot_rows", lambda *_: snapshots)
    readout = history.audit(archive, available)
    iwm = readout["snapshot_comparisons"]["morning"]["IWM"]
    assert iwm["snapshot_comparisons"]["first"] == {"same": 1, "both_missing": 29}
    assert iwm["snapshot_comparisons"]["second"]["changed"] == 1
    assert iwm["minutes"][0]["first"]["snapshot_available_at_utc"] == original_time.isoformat()
    assert not iwm["minutes"][0]["first"]["snapshot_published_by_deadline"]
    spy = readout["snapshot_comparisons"]["morning"]["SPY"]
    assert spy["minutes"][0]["first"]["status"] == "later_only"
    assert spy["minutes"][0]["first"]["snapshot_status"] == "observed"
    assert spy["minutes"][0]["first"]["bar_status"] == "missing"
    assert spy["minutes"][0]["first"]["bar_available_at_utc"] is None

    post = history.SLOTS["post-close"]
    new_page = {"bars": {"IWM": [{**sample, "v": 21}]}, "next_page_token": None}
    late_folder = archive_vintage(history, archive, "post-close", [new_page])
    monkeypatch.setattr(publication, "now_utc", lambda: post + 3 * TICK)
    history.collect(late_folder, history.market.SESSION, post, post + history.WINDOW, client=None)
    later = history.audit(archive, post + 3 * TICK)
    assert later["history_to_history"]["IWM"] == {"changed": 1, "both_missing": 29}
    assert later["history_to_history"]["SPY"] == {"earlier_only": 1, "both_missing": 29}


def test_history_retains_late_pages_and_rejects_incomplete_or_duplicate_pages(
    history, tmp_path, monkeypatch
):
    root = tmp_path.resolve()
    start = history.SLOTS["morning"]
    day = history.market.SESSION
    sample = {"t": history.minute_grid(day)[0].isoformat(), **VALUES}
    first = {"bars": {"IWM": [sample]}, "next_page_token": "next"}
    second = {"bars": {"IWM": [sample]}, "next_page_token": None}
    invalid = archive_vintage(history, root / "duplicate", "morning", [first, second])
    with pytest.raises(ValueError, match="duplicate"):
        history.reconstruct(invalid, day, start)
    invalid = archive_vintage(history, root / "incomplete", "morning", [first])
    with pytest.raises(ValueError, match="pagination"):
        history.reconstruct(invalid, day, start)

    after = start + history.WINDOW + TICK
    folder = archive_vintage(history, root / "late", "morning", [second], handoff=after)
    publication = importlib.import_module("opening_receipt_publication")
    monkeypatch.setattr(publication, "now_utc", lambda: after + TICK)
    report = history.collect(folder, day, start, start + history.WINDOW, client=None)
    assert report["status"] == "late_receipts"
    vintage, comparable = history.read_vintage(folder, start, after + TICK)
    assert comparable is None
    assert vintage["archive_sha256"] == report["archive_sha256"]
    assert vintage["status"] == "late_receipts"


@pytest.mark.parametrize("feed", ("iex", "sip"))
def test_c26_history_binds_exchange_dates_and_reports_the_actual_common_grid(
    history, tmp_path, monkeypatch, feed
):
    audit = importlib.import_module("audit_c26_historical_openings")
    publication = importlib.import_module("opening_receipt_publication")
    start = history.SLOTS["morning"]
    day = "2025-03-06"
    other_dates = ("2025-03-13", "2025-07-04", "2025-12-24")
    source = {
        "status": "verified_archive",
        "report_sha256": "fixture",
        "available_at_utc": (start - TICK).isoformat(),
        "editions": {day: {"status": "verified_edition"} for day in (day, *other_dates)},
        "pairs": {day: {"status": "verified_pair"}},
    }
    binding = audit.plan(source, feed=feed)
    assert set(binding["dates"]) == {day, *other_dates}
    scope = binding["dates"][day]
    assert scope["request"]["start"] == f"{day}T14:30:00+00:00"
    assert scope["request"]["end"] == f"{day}T14:59:00+00:00"
    assert binding["dates"]["2025-03-13"]["request"]["start"] == "2025-03-13T13:30:00+00:00"
    assert binding["dates"]["2025-07-04"]["request"] is None
    assert binding["dates"]["2025-12-24"]["calendar_status"] == "shortened_session"
    binding["dates"] = {day: scope, "2025-07-04": binding["dates"]["2025-07-04"]}

    opening = audit.stamp(scope["request"]["start"])
    records = [
        {"t": (opening + minute * audit.MINUTE).isoformat(), **VALUES}
        for minute in range(audit.OPENING_MINUTES)
    ]
    payload = {
        "bars": {
            "IWM": [*records[:3], *records[4:]],
            "SPY": [*records[:1], *records[2:]],
        },
        "next_page_token": None,
    }

    class FixtureClient:
        def pages(self, kind, parameters):
            assert kind == "bars" and parameters == scope["request"]
            assert parameters["feed"] == feed and parameters["adjustment"] == "raw"
            yield ReceiptPage(
                json.dumps(payload).encode(),
                payload,
                parameters,
                (start + 2 * TICK).isoformat(),
                (start + TICK).isoformat(),
            )

    monkeypatch.setattr(audit.Credentials, "from_environment", object)
    monkeypatch.setattr(audit, "HistoricalReceiptClient", lambda _credentials: FixtureClient())
    available = start + 3 * TICK
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    folder = tmp_path.resolve()
    audit.publish(folder / "plan.json", binding)
    audit.publish(
        folder / "started.json",
        {"started_at_utc": start.isoformat(), "requests_version": "fixture"},
    )
    audit.collect(folder, binding, start)
    marker = folder / "coverage.json"
    assert publication.read_timed_report(marker, available - TICK) is None
    report = audit.verify(folder, binding, publication.read_timed_report(marker, available))
    result = report["coverage"][day]
    assert result["record_counts"] == {"IWM": 29, "SPY": 29}
    assert result["paired_minutes"] == 28
    assert result["consecutive_paired_minutes_from_open"] == 1
    assert result["missing_minute_numbers_by_symbol"] == {"IWM": [4], "SPY": [2]}
    assert report["paired_minute_counts_with_verified_claims_pair"] == {"28": 1}
    assert report["coverage"]["2025-07-04"] == {"status": "no_opening_window"}

    path = folder / day / "historical-bars.json"
    capture = json.loads(path.read_bytes())
    capture["request"]["feed"] = "sip" if feed == "iex" else "iex"
    path.write_text(json.dumps(capture))
    with pytest.raises(ValueError, match="Wrong request"):
        audit.verify(folder, binding, publication.read_timed_report(marker, available))


def test_c26_feed_comparison_binds_the_calendar_and_keeps_every_kind_of_gap(history):
    audit = importlib.import_module("audit_c26_historical_openings")
    day = "2025-12-24"
    available = history.SLOTS["morning"].isoformat()
    source = {
        "status": "verified_archive",
        "report_sha256": "publisher-fixture",
        "available_at_utc": available,
        "editions": {day: {"status": "verified_edition"}},
        "pairs": {day: {"status": "verified_pair"}},
    }

    def verified(feed, missing):
        return {
            **audit.plan(source, feed=feed),
            "archive": f"{feed}-fixture",
            "report_sha256": f"{feed}-report",
            "available_at_utc": available,
            "paired_minute_counts": {"28": 1},
            "paired_minute_counts_with_verified_claims_pair": {"28": 1},
            "coverage": {day: {"missing_minute_numbers_by_symbol": {"IWM": missing, "SPY": []}}},
        }

    iex, sip = verified("iex", [1, 4]), verified("sip", [4, 10])
    comparison = audit.compare_coverage(iex, sip)
    assert comparison["release_dates"] == 1
    assert comparison["feeds"]["iex"]["report_sha256"] == "iex-report"
    assert comparison["feeds"]["sip"]["report_sha256"] == "sip-report"
    assert comparison["minutes_with_missing_bars"] == {
        day: {
            "IWM": {
                "missing_in_iex_only": [1],
                "missing_in_sip_only": [10],
                "missing_in_both_feeds": [4],
            }
        }
    }
    sip["dates"][day]["request"]["end"] = sip["dates"][day]["request"]["start"]
    with pytest.raises(ValueError, match="opening scope differs"):
        audit.compare_coverage(iex, sip)


def test_c26_cohort_uses_strict_revised_weekly_changes_and_separate_feeds(history):
    audit = importlib.import_module("audit_c26_historical_openings")
    first, zero, gap, holiday = "2025-03-06", "2025-04-03", "2025-11-20", "2025-12-24"
    dates = {
        label: {
            "calendar_status": "shortened_session" if label == holiday else "regular_session",
            "claims_pair_status": "reference_week_gap" if label == gap else "verified_pair",
        }
        for label in (first, zero, gap, holiday)
    }
    changes = {first: (15000, 2000), zero: (0, 100), gap: (50, 100), holiday: (5, 10)}
    source = {
        "report_sha256": "dol-fixture",
        "edition_facts": {
            label: {
                "initial_claims": {"published_weekly_change": pair[0]},
                "continuing_claims": {"published_weekly_change": pair[1]},
            }
            for label, pair in changes.items()
        },
    }

    def bars(feed, incomplete):
        return {
            "feed": feed,
            "dates": dates,
            "coverage": {
                label: {"paired_minutes": 29 if label == incomplete else 30} for label in dates
            },
        }

    iex, sip = bars("iex", first), bars("sip", zero)
    comparison = {"claims_archive_sha256": "dol-fixture", "feeds": {"iex": {}, "sip": {}}}
    report = audit.cohort_report(source, iex, sip, comparison)
    assert report["verified_pairs"]["totals"] == {"both_increased": 2, "other_verified_pair": 1}
    assert report["regular_session_verified_pairs"]["by_quarter"]["Q1"]["both_increased"] == 1
    assert report["regular_session_verified_pairs"]["by_quarter"]["Q2"]["other_verified_pair"] == 1
    assert report["full_regular_openings_by_feed"]["iex"]["totals"] == {
        "both_increased": 0,
        "other_verified_pair": 1,
    }
    assert report["full_regular_openings_by_feed"]["sip"]["totals"] == {
        "both_increased": 1,
        "other_verified_pair": 0,
    }
    assert report["full_regular_openings_in_both_feeds"]["totals"] == {
        "both_increased": 0,
        "other_verified_pair": 0,
    }
    assert report["dates"][gap]["claims_group"] is None
    assert report["dates"][gap]["published_weekly_changes"] == {}
    assert (
        report["original_opening_availability"]
        == report["simultaneous_release_screen"]
        == "unverified"
    )
    with pytest.raises(ValueError, match="different DOL edition archive"):
        audit.cohort_report(source, iex, sip, {**comparison, "claims_archive_sha256": "other"})


def test_c26_gap_recheck_requests_both_endpoints_for_every_frozen_gap(
    history, tmp_path, monkeypatch
):
    gaps = importlib.import_module("audit_c26_iex_gap_receipts")
    coverage_at = history.SLOTS["morning"]
    label = "2025-03-06"
    start = "2025-03-06T14:30:00+00:00"
    source = {
        "scope": "c26_2025_historical_iex_opening_coverage",
        "status": "verified_archive",
        "feed": "iex",
        "report_sha256": "source",
        "available_at_utc": coverage_at.isoformat(),
        "coverage": {
            label: {
                "status": "verified_history",
                "request": {"start": start, "end": "2025-03-06T14:59:00+00:00"},
                "missing_minute_numbers_by_symbol": {"IWM": [4, 5], "SPY": []},
            }
        },
    }
    queries = []

    def read_pages(path, kind, request, _client):
        minute = gaps.pd.Timestamp(request["start"])
        number = minute.minute - 29
        assert request["feed"] == "iex" and request["symbols"] == "IWM"
        assert path.parent.parent.name == f"{number:02d}"
        queries.append((number, kind))
        if kind == "trades":
            assert gaps.pd.Timestamp(request["end"]) == minute + gaps.MINUTE - gaps.pd.Timedelta(
                nanoseconds=1
            )
            rows = [(minute, {"c": ["I", "@"], "x": "V"})] if number == 4 else []
        else:
            assert request["start"] == request["end"]
            assert request["timeframe"] == "1Min" and request["adjustment"] == "raw"
            rows = [(minute, VALUES)] if number == 5 else []
        clock = coverage_at + timedelta(seconds=number * 2 + (kind == "bars"))
        return rows, {"historical_page_receipts_utc": [clock.isoformat()]}

    monkeypatch.setattr(gaps, "read_pages", read_pages)
    report = gaps.audit(tmp_path, source, {"bars": None, "trades": None}, "fixture")
    assert queries == [(4, "trades"), (4, "bars"), (5, "trades"), (5, "bars")]
    assert report["bar_status_counts"] == {"missing": 1, "positive_volume": 1}
    assert report["trade_status_counts"] == {"odd_lot_only": 1, "no_trades": 1}
    assert report["windows"][0]["trade_condition_sets"] == [{"codes": ["@", "I"], "records": 1}]
    assert report["opening_coverage_sha256"] == "source"


def test_c27_gap_minutes_use_the_preceding_bar_as_minute_zero(history):
    gaps = importlib.import_module("audit_c26_iex_gap_receipts")
    label = "2025-05-13"
    start = gaps.pd.Timestamp(f"{label}T14:59:00+00:00")
    end = start + 60 * gaps.MINUTE
    row = {
        "status": "verified_history",
        "request": {"start": start.isoformat(), "end": end.isoformat()},
        "missing_minute_numbers_by_symbol": {"SPY": [0, 12], "XLF": [60]},
    }
    source = {"coverage": {label: row}}
    assert list(gaps.gap_targets(source, 0)) == [
        (label, "SPY", 0, start),
        (label, "SPY", 12, start + 12 * gaps.MINUTE),
        (label, "XLF", 60, end),
    ]
    row["missing_minute_numbers_by_symbol"]["SPY"].append(-1)
    with pytest.raises(ValueError, match="outside the original request"):
        list(gaps.gap_targets(source, 0))
