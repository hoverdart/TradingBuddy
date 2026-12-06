import json
import subprocess
import sys
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256 as hash_bytes
from pathlib import Path

import pandas as pd
import pytest

from tradingbuddy.data.alpaca import Page
from tradingbuddy.data.calendar import schedule
from tradingbuddy.data.collect import bar_parameters
from tradingbuddy.data.snapshots import fetch_snapshot, sha256, verify_snapshot, write_json

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_forward_retrieval_cutoffs as retrieval  # noqa: E402
import audit_huber_active_quote_clock as active_clock  # noqa: E402
import audit_huber_exit_quote_context as exit_quotes  # noqa: E402
import audit_huber_input_coverage as huber_inputs  # noqa: E402
import check_forward_health as health  # noqa: E402
import collect_forward_quotes as quotes  # noqa: E402
import collect_huber_active as active  # noqa: E402


@pytest.mark.parametrize("recovered", [True, False])
def test_recovery_receipt_preserves_initial_and_final_archive_checks(
    tmp_path, monkeypatch, capsys, recovered
):
    now = datetime(2026, 12, 1, 21, 20, tzinfo=UTC)
    initial = dict.fromkeys(health.COLLECTORS, True)
    initial["opening-structure-observer"] = False
    final = {**initial, "opening-structure-observer": recovered}

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return now

    def archive_status(root, cutoff):
        assert root == tmp_path and cutoff == now
        print("XLF missing snapshot marker")
        return initial

    def retry(root, cutoff, checks):
        assert root == tmp_path and cutoff == now and checks == initial
        print("requested one collection retry")
        return final

    monkeypatch.setattr(health, "datetime", Clock)
    monkeypatch.setattr(health, "archive_status", archive_status)
    monkeypatch.setattr(health, "retry_collection", retry)
    monkeypatch.setattr(health.sys, "platform", "darwin")
    monkeypatch.setattr(
        sys, "argv", ["check", "--root", str(tmp_path), "--retry-collection", "--write-receipt"]
    )
    assert health.main() == int(not recovered)
    location = tmp_path / health.RECEIPTS / "2026-12-01"
    (path,) = location.glob("*.json")
    receipt = json.loads(path.read_bytes())
    assert receipt["initial_archive_checks"] == initial and receipt["final_archive_checks"] == final
    assert receipt["session_date_et"] == "2026-12-01" and receipt["due_sessions"] == 2
    assert receipt["coverage_cutoff_at_utc"] == now.isoformat()
    assert receipt["status"] == ("verified" if recovered else "failed")
    assert receipt["scheduler_checks_passed"] is None
    assert receipt["diagnostics"] == [
        "XLF missing snapshot marker",
        "requested one collection retry",
    ]
    assert receipt["checker_sha256"] == sha256(Path(health.__file__))
    assert str(path) in capsys.readouterr().out


def test_terminal_receipt_uses_the_inclusive_scheduled_check_and_hides_future_clock(tmp_path):
    scheduled = datetime(2026, 12, 4, 23, 30, tzinfo=UTC)
    just_after = scheduled + timedelta(microseconds=1)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"pages": [{"retrieval_time_utc": scheduled.isoformat()}]}))

    exact = retrieval.snapshot_evidence(tmp_path, lambda: scheduled, scheduled, just_after)
    assert exact["status"] == "by_scheduled_check"
    assert exact["terminal_page_received_at_utc"] == scheduled.isoformat()
    assert exact["manifest_sha256"] == hash_bytes(manifest.read_bytes()).hexdigest()

    manifest.write_text(json.dumps({"pages": [{"retrieval_time_utc": just_after.isoformat()}]}))
    late = retrieval.snapshot_evidence(tmp_path, lambda: just_after, scheduled, just_after)
    assert late["status"] == "after_scheduled_check"
    assert late["terminal_page_received_at_utc"] == just_after.isoformat()

    def unexpected():
        pytest.fail("future snapshot pages were opened")

    hidden = retrieval.snapshot_evidence(tmp_path, unexpected, scheduled, scheduled)
    assert hidden == {"status": "after_audit_clock", "terminal_page_received_at_utc": None}


def test_first_retained_coverage_uses_completion_clock_and_keeps_the_retry(tmp_path):
    due_at = datetime(2026, 12, 4, 21, 20, tzinfo=UTC)
    started = due_at + timedelta(hours=2)
    finished = started + timedelta(minutes=1)
    ready = dict.fromkeys(health.COLLECTORS, True)
    initial = dict.fromkeys(health.COLLECTORS, False)
    receipt = {
        "scope": "forward_collection_coverage",
        "session_date_et": "2026-12-04",
        "coverage_cutoff_at_utc": started.isoformat(),
        "completed_at_utc": finished.isoformat(),
        "due_sessions": 5,
        "initial_archive_checks": initial,
        "final_archive_checks": ready,
    }
    earlier = started + timedelta(seconds=30)
    path = tmp_path / "all_verified.json"
    path.write_text(json.dumps(receipt))
    partial = tmp_path / "only_quotes.json"
    partial.write_text(
        json.dumps(
            {
                **receipt,
                "completed_at_utc": earlier.isoformat(),
                "final_archive_checks": {**initial, "forward-calendar-quotes": True},
            }
        )
    )
    (tmp_path / "damaged.json").write_text("{")
    before = retrieval.archive_health_evidence(tmp_path, "2026-12-04", 5, due_at, started)
    assert before["first_retained_all_archives_verified"] is None
    assert before["first_retained_check_by_collector"] == dict.fromkeys(health.COLLECTORS)

    report = retrieval.archive_health_evidence(tmp_path, "2026-12-04", 5, due_at, finished)
    result = report["first_retained_all_archives_verified"]
    assert result["completed_at_utc"] == finished.isoformat()
    assert result["initial_archive_checks"] == initial
    assert result["receipt_sha256"] == sha256(path)
    by_collector = report["first_retained_check_by_collector"]
    assert by_collector["opening-structure-observer"] == result
    assert by_collector["forward-calendar-quotes"]["receipt_sha256"] == sha256(partial)
    assert "damaged.json" in report["unverified_health_receipts"]


def test_partial_cutoff_audit_retains_healthy_and_missing_inputs(tmp_path, monkeypatch, capsys):
    day = date(2026, 11, 30)
    as_of = "2026-12-01T00:00:00Z"
    marker = tmp_path / health.BAR_ARCHIVE / day.isoformat() / "XLF" / "snapshot.json"
    marker.parent.mkdir(parents=True)
    marker.symlink_to(tmp_path / "holdout" / "snapshot.json")
    original_bar_evidence = retrieval.bar_evidence

    def bar_evidence(root, day, symbol, timing, scheduled, as_of):
        if symbol == "XLF":
            return original_bar_evidence(root, day, symbol, timing, scheduled, as_of)
        return {
            "status": "by_scheduled_check",
            "terminal_page_received_at_utc": scheduled.isoformat(),
        }

    monkeypatch.setattr(retrieval, "bar_evidence", bar_evidence)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "audit",
            "--root",
            str(tmp_path),
            "--through",
            day.isoformat(),
            "--as-of",
            as_of,
            "--retain",
        ],
    )
    assert retrieval.main() == 3
    shown = json.loads(capsys.readouterr().out)
    (saved,) = (tmp_path / retrieval.ARCHIVE).glob("*.json")
    assert shown == json.loads(saved.read_bytes())
    assert shown["all_snapshot_clocks_verified"] is False
    assert shown["summary"]["bars"] == {"by_scheduled_check": 1, "unverified": 1}
    assert shown["summary"]["calendar_quotes"] == {"missing": 3}


@pytest.fixture
def sessions():
    return schedule("2026-11-30", "2026-12-02")


def test_close_buffer_and_missed_sessions(tmp_path, sessions, capsys):
    first_due = sessions.close.iloc[0] + timedelta(minutes=20)
    assert health.check_archive(tmp_path, first_due - timedelta(microseconds=1)) == 0
    assert "Latest due exchange session: none" in capsys.readouterr().out

    second_due = sessions.close.iloc[1] + timedelta(minutes=20)
    assert health.check_archive(tmp_path, second_due) == 1
    output = capsys.readouterr().out
    assert "Latest due exchange session: 2026-12-01 (2/126 due)" in output
    assert "2026-11-30 XLF missing snapshot marker" in output
    assert "0/4 due symbol snapshots" in output
    assert "0/6 due quote windows" in output
    assert "2026-11-30 active interval missing" not in output
    assert "2026-12-01 active interval missing manifest" in output
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize(
    ("problem", "diagnostic"),
    [
        ("gap", "389/390 regular minutes recorded"),
        ("duplicate", "1 missing, 0 extra, 1 duplicates"),
        (None, "2/2 due symbol snapshots verified"),
    ],
)
def test_bar_coverage_validates_minutes(tmp_path, sessions, capsys, problem, diagnostic):
    day = "2026-11-30"
    timing = sessions.iloc[0]
    minutes = list(pd.date_range(timing.open, timing.close, freq="min", inclusive="left"))

    class Client:
        def pages(self, kind, params):
            symbol = params["symbols"]
            stamps = minutes.copy()
            if symbol == "XLF" and problem:
                stamps.pop()
                if problem == "duplicate":
                    stamps.append(stamps[-1])
            bars = [
                {"t": t.isoformat(), "o": 50, "h": 50, "l": 50, "c": 50, "v": 1} for t in stamps
            ]
            payload = {kind: {symbol: bars}}
            yield Page(json.dumps(payload).encode(), payload, params, timing.close.isoformat())

    for symbol in ("XLF", "SPY"):
        folder = tmp_path / health.BAR_ARCHIVE / day / symbol
        snapshot = fetch_snapshot(Client(), folder, "bars", bar_parameters(symbol, "sip", day, day))
        write_json(
            folder / "snapshot.json",
            {
                "path": str(snapshot.relative_to(tmp_path)),
                "checksum": verify_snapshot(snapshot)["checksum"],
            },
        )
    now = timing.close + timedelta(minutes=20)
    assert health.check(tmp_path, now) == int(problem is not None)
    assert diagnostic in capsys.readouterr().out


@pytest.mark.parametrize(
    ("problem", "diagnostic"),
    [
        (None, "2/2 due bar snapshots verified against provider responses (780 rows)"),
        ("volume_drift", "normalized bar fields disagree with the provider response"),
        ("raw_ohlc", "bar data failed the regular-session quality check"),
        ("early_receipt", "bar page receipts are outside collection order or range"),
        ("bad_token", "bar page provenance disagrees"),
    ],
)
def test_forward_bar_health_uses_original_response_fields(
    tmp_path, sessions, capsys, problem, diagnostic
):
    day = "2026-11-30"
    timing = sessions.iloc[0]
    minutes = pd.date_range(timing.open, timing.close, freq="min", inclusive="left")

    class Client:
        def pages(self, kind, params):
            selected = params["symbols"] == "XLF"
            rows = [
                {"t": t.isoformat(), "o": 50, "h": 50, "l": 50, "c": 50, "v": 1} for t in minutes
            ]
            if selected and problem == "raw_ohlc":
                rows[0]["h"] = 49
            first = {"bars": {params["symbols"]: rows[:200]}, "next_page_token": "page2"}
            yield Page(json.dumps(first).encode(), first, params, datetime.now(UTC).isoformat())
            final = {"bars": {params["symbols"]: rows[200:]}, "next_page_token": None}
            body = json.dumps(final).encode()
            if selected and problem == "volume_drift":
                rows[200]["v"] = 2
            received = (
                timing.close if selected and problem == "early_receipt" else datetime.now(UTC)
            )
            token = "wrong" if selected and problem == "bad_token" else "page2"
            yield Page(body, final, {**params, "page_token": token}, received.isoformat())

    for symbol in ("XLF", "SPY"):
        folder = tmp_path / health.BAR_ARCHIVE / day / symbol
        snapshot = fetch_snapshot(Client(), folder, "bars", bar_parameters(symbol, "sip", day, day))
        write_json(
            folder / "snapshot.json",
            {
                "path": str(snapshot.relative_to(tmp_path)),
                "checksum": verify_snapshot(snapshot)["checksum"],
            },
        )
    now = timing.close + timedelta(minutes=20)
    assert health.check(tmp_path, now) == 0
    capsys.readouterr()
    status = health.archive_status(tmp_path, now)
    assert status["opening-structure-observer"] is (problem is None)
    assert diagnostic in capsys.readouterr().out


def test_huber_input_coverage_follows_the_immediately_previous_close(tmp_path, monkeypatch):
    calendar = schedule("2024-11-27", "2024-12-04")
    monkeypatch.setattr(huber_inputs, "registered_calendar", lambda _: calendar)

    class Client:
        def pages(self, kind, params):
            payload = {kind: {params["symbols"]: rows}}
            yield Page(json.dumps(payload).encode(), payload, params, datetime.now(UTC).isoformat())

    for day, timing in calendar.iterrows():
        label = day.date().isoformat()
        starts = pd.date_range(timing.open, timing.close, freq="min", inclusive="left")
        for symbol in ("XLF", "SPY"):
            rows = [
                {"t": minute.isoformat(), "o": 50, "h": 50, "l": 50, "c": 50, "v": 1}
                for minute in starts
            ]
            if label == "2024-12-02" and symbol == "XLF":
                rows[0]["v"] = 0
            if label == "2024-12-03" and symbol == "SPY":
                rows[-1]["v"] = 0
            folder = tmp_path / health.BAR_ARCHIVE / label / symbol
            snapshot = fetch_snapshot(
                Client(), folder, "bars", bar_parameters(symbol, "sip", label, label)
            )
            marker = {
                "path": str(snapshot.relative_to(tmp_path)),
                "checksum": verify_snapshot(snapshot)["checksum"],
            }
            write_json(folder / "snapshot.json", marker)

    early_cutoff = calendar.close.iloc[-1] + timedelta(minutes=20)
    read_bytes = Path.read_bytes

    def guard_later_pages(path):
        assert path.parent.name not in {"raw", "normalized"}
        return read_bytes(path)

    with monkeypatch.context() as early:
        early.setattr(Path, "read_bytes", guard_later_pages)
        records = huber_inputs.audit(tmp_path, Path("."), early_cutoff)["sessions"]
        assert records["2024-12-04"]["symbols"]["XLF"] == {"status": "not_yet_retrieved"}

    report = huber_inputs.audit(tmp_path, Path("."), datetime.now(UTC))
    records = report["sessions"]
    assert report["original_market_receipts"] == "unobserved"
    assert records["2024-11-27"]["role"] == "warmup"
    assert records["2024-11-29"]["role"] == "short_session_context"
    assert records["2024-12-02"]["previous_session_et"] == "2024-11-29"
    assert all(records["2024-12-02"]["prior_close_ready"].values())
    assert records["2024-12-02"]["symbols"]["XLF"]["status"] == "verified"
    assert records["2024-12-02"]["symbols"]["XLF"]["opening_minutes_ready"] == 29
    assert not records["2024-12-02"]["decision_inputs_ready_under_bar_clock"]
    assert records["2024-12-03"]["decision_inputs_ready_under_bar_clock"]
    assert not records["2024-12-03"]["symbols"]["SPY"]["all_minutes_ready"]
    assert records["2024-12-04"]["prior_close_ready"] == {"XLF": True, "SPY": False}
    assert not records["2024-12-04"]["decision_inputs_ready_under_bar_clock"]


def test_quote_collector_recovers_interrupt_and_empty_window(
    tmp_path, sessions, monkeypatch, capsys
):
    now = sessions.close.iloc[0] + timedelta(minutes=20)
    archive = tmp_path / quotes.ARCHIVE
    attempts = []

    class Client:
        interrupt = True
        empty_decision = True

        def pages(self, kind, params):
            attempts.append(params["start"])
            rows = [{"t": params["start"], "bp": 49, "ap": 50, "bs": 1, "as": 1}]
            if self.empty_decision and params["start"].endswith("14:59:00+00:00"):
                rows = []
            payload = {kind: {"XLF": rows}}
            yield Page(json.dumps(payload).encode(), payload, params, now.isoformat())
            if self.interrupt:
                raise OSError("interrupted provider response")

    client = Client()
    monkeypatch.setattr(quotes.Credentials, "from_environment", lambda: object())
    monkeypatch.setattr(quotes, "HistoricalClient", lambda _: client)
    with pytest.raises(OSError, match="interrupted"):
        quotes.collect(archive, now)
    (partial,) = archive.rglob("manifest.json")
    assert json.loads(partial.read_bytes())["status"] == "incomplete"

    client.interrupt = False
    with pytest.raises(ValueError, match="Empty provider quote windows: 2026-11-30 decision"):
        quotes.collect(archive, now)
    assert len(attempts) == 4
    with pytest.raises(ValueError, match="Missing usable quote windows: 2026-11-30 decision"):
        quotes.collect(archive, now, check_only=True)
    assert len(attempts) == 4

    client.empty_decision = False
    quotes.collect(archive, now)
    assert len(attempts) == 5 and attempts[-1] == attempts[0]
    published = {p: p.read_bytes() for p in archive.rglob("manifest.json")}
    capsys.readouterr()
    quotes.collect(archive, now)
    quotes.collect(archive, now, check_only=True)
    assert capsys.readouterr().out.count("3/3 due quote windows verified (0 new)") == 2
    assert len(attempts) == 5
    assert {p: p.read_bytes() for p in archive.rglob("manifest.json")} == published


@pytest.mark.parametrize(
    ("problem", "diagnostic"),
    [
        (None, "3/3 due quote windows verified"),
        ("empty_terminal", "3/3 due quote windows verified"),
        ("outside", "timestamps out of request order or range"),
        ("truncated", "incomplete quote pagination"),
        ("wrong_token", "quote page provenance disagrees"),
        ("normalized_drift", "normalized quote timestamps disagree"),
        ("normalized_price", "normalized quote fields disagree with the provider response"),
        ("normalized_conditions", "normalized quote fields disagree with the provider response"),
        ("backward_receipt", "page receipts out of collection order or range"),
        ("missing_timezone", "archive timestamp must be UTC"),
        ("replay_timestamp", "cannot establish replay availability"),
        ("normalized_retrieval", "retrieval clock disagrees with the page receipt"),
    ],
)
def test_calendar_quote_health_verifies_archived_pages(
    tmp_path, sessions, capsys, problem, diagnostic
):
    timing = sessions.iloc[0]
    now = timing.close + timedelta(minutes=20)
    archive = tmp_path / quotes.ARCHIVE
    day = "2026-11-30"

    class Client:
        def pages(self, kind, params):
            selected = params["start"].endswith("14:59:00+00:00")
            start = pd.Timestamp(params["start"])
            end = pd.Timestamp(params["end"])
            quote = {
                "bp": 49,
                "ap": 50,
                "bs": 1,
                "as": 1,
                "bx": "P",
                "ax": "V",
                "c": ["R"],
                "z": "B",
            }
            at = start - timedelta(seconds=1) if selected and problem == "outside" else start
            raw = {"quotes": {"XLF": [{"t": at.isoformat(), **quote}]}, "next_page_token": "page2"}
            first_receipt = datetime.now(UTC)
            yield Page(json.dumps(raw).encode(), raw, params, first_receipt.isoformat())
            if selected and problem == "truncated":
                return
            raw = {"quotes": {"XLF": [{"t": end.isoformat(), **quote}]}, "next_page_token": None}
            if selected and problem == "empty_terminal":
                raw["quotes"] = {"XLF": None}
            normalized_source = raw
            changes = {
                "normalized_drift": {"t": start.isoformat()},
                "normalized_price": {"ap": 50.00000001},
                "normalized_conditions": {"c": ["A"]},
            }.get(problem)
            if selected and changes is not None:
                normalized_source = {"quotes": {"XLF": [{**raw["quotes"]["XLF"][0], **changes}]}}
            token = "wrong" if selected and problem == "wrong_token" else "page2"
            second_receipt = datetime.now(UTC)
            if selected and problem == "backward_receipt":
                second_receipt = pd.Timestamp(first_receipt) - pd.Timedelta(nanoseconds=1)
            if selected and problem == "missing_timezone":
                second_receipt = second_receipt.replace(tzinfo=None)
            yield Page(
                json.dumps(raw).encode(),
                normalized_source,
                {**params, "page_token": token},
                second_receipt.isoformat(),
            )

    for role, (offset, duration) in quotes.WINDOWS.items():
        start = timing.open + offset
        params = {
            "symbols": "XLF",
            "feed": "sip",
            "start": start.isoformat(),
            "end": (start + duration).isoformat(),
            "sort": "asc",
            "limit": 10000,
        }
        snapshot = fetch_snapshot(Client(), archive / day / role, "quotes", params, roles=[role])
        if role == "decision" and problem in {"replay_timestamp", "normalized_retrieval"}:
            page = "normalized/000000.parquet"
            frame = pd.read_parquet(snapshot / page)
            if problem == "replay_timestamp":
                frame["available_at"] = frame.event_time
            else:
                frame["retrieval_time"] = frame.event_time.map(lambda stamp: stamp.isoformat())
            frame.to_parquet(snapshot / page, index=False)
            manifest_path = snapshot / "manifest.json"
            manifest = json.loads(manifest_path.read_bytes())
            manifest["checksums"][page] = sha256(snapshot / page)
            manifest["checksum"] = hash_bytes(
                json.dumps(manifest["checksums"], sort_keys=True).encode()
            ).hexdigest()
            manifest_path.write_text(json.dumps(manifest))

    quotes.collect(archive, now, check_only=True)
    assert "3/3 due quote windows verified" in capsys.readouterr().out
    before = {path: sha256(path) for path in archive.rglob("*") if path.is_file()}
    status = health.archive_status(tmp_path, now)
    assert status["forward-calendar-quotes"] is (problem in (None, "empty_terminal"))
    assert diagnostic in capsys.readouterr().out
    assert {path: sha256(path) for path in before} == before


def test_active_quotes_preserve_capped_day_and_report_corruption(
    tmp_path, sessions, monkeypatch, capsys
):
    due = sessions.iloc[1:]
    now = due.close.iloc[-1] + timedelta(minutes=20)
    monkeypatch.setattr(active, "LIMIT", 100)

    class Client:
        def pages(self, kind, params):
            payload = {"quotes": {"XLF": [{"t": params["start"]}]}, "next_page_token": None}
            body = b"!" * 101 if "12-01" in params["start"] else json.dumps(payload).encode()
            yield Page(body, payload, params, now.isoformat())

    active.collect(tmp_path, now, Client)
    archive = tmp_path / active.ARCHIVE
    assert health.check_active(archive, due) == 0
    output = capsys.readouterr().out
    assert "2026-12-01 active interval exceeded the byte cap" in output
    assert "1/2 verified, 1 over byte cap" in output

    pages = archive / "2026-12-02" / "pages.gz"
    pages.write_bytes(b"corrupt")
    assert health.check_active(archive, due) == 1
    assert "2026-12-02 active interval invalid: page checksum mismatch" in capsys.readouterr().out

    (pages.parent / "manifest.json").unlink()
    assert health.check_active(archive, due) == 1
    assert "2026-12-02 active interval missing manifest (unpublished pages present)" in (
        capsys.readouterr().out
    )


def test_active_quote_retry_reuses_prepublication_pages(tmp_path, sessions, monkeypatch, capsys):
    due = sessions.iloc[1:2]
    now = due.close.iloc[0] + timedelta(minutes=20)
    archive = tmp_path / active.ARCHIVE
    publish = active.publish

    class Client:
        def pages(self, kind, params):
            payload = {kind: {"XLF": []}, "next_page_token": None}
            yield Page(json.dumps(payload).encode(), payload, params, now.isoformat())

    def interrupted(*_):
        raise OSError("interrupted manifest write")

    monkeypatch.setattr(active, "publish", interrupted)
    with pytest.raises(OSError, match="interrupted manifest write"):
        active.collect(tmp_path, now, Client)
    (pages,) = archive.rglob("pages.gz")
    retained = pages.read_bytes()
    inode = pages.stat().st_ino
    assert health.check_active(archive, due) == 1
    assert "missing manifest (unpublished pages present)" in capsys.readouterr().out

    monkeypatch.setattr(active, "publish", publish)
    active.collect(tmp_path, now, Client)
    active.collect(tmp_path, now, lambda: pytest.fail("unexpected provider request"))
    assert pages.read_bytes() == retained and pages.stat().st_ino == inode
    assert len(list(archive.rglob("manifest.json"))) == 1
    assert health.check_active(archive, due) == 0
    output = capsys.readouterr().out
    assert "2026-12-01 active interval returned zero quotes" in output
    assert "0/1 verified, 0 over byte cap, 1 empty" in output


@pytest.mark.parametrize("terminal", [True, False])
def test_active_quote_coverage_verifies_terminal_page(tmp_path, sessions, capsys, terminal):
    due = sessions.iloc[1:2]
    now = due.close.iloc[0] + timedelta(minutes=20)

    class Client:
        def pages(self, kind, params):
            for stamp, token in (
                (params["start"], "next"),
                (params["end"], None if terminal else "uncollected"),
            ):
                payload = {kind: {"XLF": [{"t": stamp}]}, "next_page_token": token}
                yield Page(json.dumps(payload).encode(), payload, params, now.isoformat())

    active.collect(tmp_path, now, Client)
    assert health.check_active(tmp_path / active.ARCHIVE, due) == int(not terminal)
    output = capsys.readouterr().out
    if terminal:
        assert "1/1 verified, 0 over byte cap, 0 empty" in output
    else:
        assert "2026-12-01 active interval invalid: incomplete or repeated" in output


@pytest.mark.parametrize(
    ("middle", "diagnostic"),
    [
        ({"t": "2026-12-01T10:01:00.000000001-05:00"}, None),
        ({"t": "2026-12-01T15:01:00Z"}, "out of request order or range"),
        ({"t": "2026-12-01T15:30:00.000000001Z"}, "out of request order or range"),
        ({"t": "2026-12-01T15:02:00"}, "missing or without a timezone"),
        ({}, "missing or without a timezone"),
    ],
)
def test_active_quote_coverage_checks_interior_timestamps(
    tmp_path, sessions, capsys, middle, diagnostic
):
    due = sessions.iloc[1:2]
    now = due.close.iloc[0] + timedelta(minutes=20)

    class Client:
        def pages(self, kind, params):
            rows = [
                {"t": "2026-12-01T15:01:00.000000001Z"},
                middle,
                {"t": params["end"]},
            ]
            payload = {kind: {"XLF": rows}, "next_page_token": None}
            yield Page(json.dumps(payload).encode(), payload, params, now.isoformat())

    active.collect(tmp_path, now, Client)
    assert health.check_active(tmp_path / active.ARCHIVE, due) == int(diagnostic is not None)
    output = capsys.readouterr().out
    if diagnostic is None:
        assert "1/1 verified, 0 over byte cap, 0 empty" in output
    else:
        assert "2026-12-01 active interval invalid:" in output
        assert diagnostic in output


def test_active_clock_keeps_tied_updates_across_pages_and_leaves_empty_minutes(tmp_path, sessions):
    stamp, timing = next(sessions.iloc[1:2].iterrows())
    now = timing.close + timedelta(minutes=20)

    class Client:
        def pages(self, kind, params):
            row = {
                "t": "2026-12-01T15:01:59.999999999Z",
                "bx": "P",
                "ax": "P",
                "bp": 101.10,
                "ap": 101.20,
                "bs": 200,
                "as": 300,
            }
            pages = [
                ([row], "next"),
                (
                    [
                        {**row, "as": 500},
                        {**row, "t": "2026-12-01T15:03:00Z"},
                        {**row, "t": params["end"]},
                    ],
                    None,
                ),
            ]
            for batch, token in pages:
                payload = {kind: {"XLF": batch}, "next_page_token": token}
                yield Page(json.dumps(payload).encode(), payload, params, now.isoformat())

    active.collect(tmp_path, now, Client)
    folder = tmp_path / active.ARCHIVE / stamp.date().isoformat()
    report = active_clock.audit_session(folder, timing)
    assert report["active_records"] == 3
    assert report["records_at_exclusive_expiry"] == 1
    assert report["latest_full_book_status_counts"] == {
        "conflicting_quotes": 1,
        "no_visible_quote": 27,
        "two_sided_quote": 1,
    }
    assert report["latest_price_status_counts"] == {
        "two_sided_quote": 2,
        "no_visible_quote": 27,
    }
    first, second, third = report["minutes"][:3]
    assert first["latest_event"]["event_age_ns"] == 1
    assert second["records"] == 0
    assert third["latest_event"]["event_age_ns"] == 60_000_000_000
    assert report["minutes"][-1]["records"] == 0
    assert "displayed_liquidity" not in report
    liquidity = active_clock.audit_session(folder, timing, include_liquidity=True)[
        "displayed_liquidity"
    ]
    assert liquidity["size_units"] == "shares"
    first_minute = liquidity["first_minute"]
    assert first_minute["latest_status_counts"] == {"no_update": 59, "price_agreement_only": 1}
    assert first_minute["spread_sampled_seconds"] == 1
    assert first_minute["ask_displayed_shares"] is None
    whole = liquidity["whole_interval"]
    assert whole["spread_sampled_seconds"] == 2 and whole["seconds"] == 1_740
    assert whole["bid_displayed_shares"] == {"minimum": 200, "p10": 200, "median": 200}
    assert whole["ask_displayed_shares"] == {"minimum": 300, "p10": 300, "median": 300}
    with (folder / "pages.gz").open("ab") as output:
        output.write(b"tampered")
    with pytest.raises(ValueError, match="Changed archived active SIP tape"):
        active_clock.audit_session(folder, timing)


def test_displayed_liquidity_does_not_substitute_an_earlier_or_carried_book():
    start = pd.Timestamp("2026-12-01T15:01:00Z")
    sample = {"bp": 100, "ap": 101, "bs": 200, "as": 300, "bx": "P", "ax": "P"}
    rows = [
        (start, sample),
        (start + timedelta(milliseconds=1), {**sample, "bp": 102}),
        (start + timedelta(seconds=1), {**sample, "as": 1.5}),
        (start + timedelta(seconds=2), sample),
        (start + timedelta(seconds=2), {**sample, "ap": 102}),
    ]
    stats = active_clock.displayed_liquidity({start: rows}, start, timedelta(minutes=1))
    assert stats["latest_status_counts"] == {
        "no_update": 57,
        "unusable_quote": 1,
        "invalid_share_count": 1,
        "conflicting_quotes": 1,
    }
    assert stats["spread_sampled_seconds"] == 1
    assert stats["ask_displayed_shares"] is None


def test_exit_quote_pilot_preserves_plan_and_reuses_exact_windows(tmp_path, monkeypatch):
    day = "2026-12-04"
    monkeypatch.setattr(exit_quotes, "SESSIONS", (day,))
    due = datetime(2026, 12, 4, 21, 20, tzinfo=UTC)
    with pytest.raises(ValueError, match="pilot must be due"):
        exit_quotes.requests_for(due - timedelta(microseconds=1))
    requests = exit_quotes.requests_for(due)[day]
    assert [params["start"] for params in requests.values()] == [
        "2026-12-04T20:55:00+00:00",
        "2026-12-04T17:00:00+00:00",
        "2026-12-04T20:53:00+00:00",
    ]
    collected = []
    plan_path = tmp_path / exit_quotes.ARCHIVE / "calendar-plan.json"

    class Client:
        def pages(self, kind, params):
            if params != requests["scheduled_sale"]:
                assert json.loads(plan_path.read_bytes())["requests"][day] == requests
                collected.append(params)
            quote = {"bp": 100, "ap": 101, "bs": 200, "as": 300, "bx": "P", "ax": "P"}
            payload = {
                kind: {"XLF": [{**quote, "t": params[field]} for field in ("start", "end")]},
                "next_page_token": None,
            }
            yield Page(json.dumps(payload).encode(), payload, params, datetime.now(UTC).isoformat())

    fetch_snapshot(
        Client(),
        tmp_path / exit_quotes.CALENDAR_QUOTES / day / "exit",
        "quotes",
        requests["scheduled_sale"],
        roles=["exit"],
    )
    report = exit_quotes.audit(tmp_path, due, Client)
    assert collected == [requests["midday"], requests["scheduled_exit_decision"]]
    assert report["calendar_plan_sha256"] == sha256(plan_path)
    for row in report["sessions"][day].values():
        assert row["status"] == "verified"
        assert row["seconds"] == 5 and row["exclusive_end_quotes"] == 1
        assert row["latest_status_counts"] == {"no_update": 4, "unambiguous_depth": 1}
    assert exit_quotes.audit(tmp_path, due, lambda: pytest.fail("duplicated fetch")) == report


def test_archive_refuses_holdout_alias(tmp_path, sessions, capsys):
    holdout = tmp_path / "data" / "holdout"
    holdout.mkdir(parents=True)
    quotes_dir = tmp_path / health.QUOTE_ARCHIVE
    quotes_dir.mkdir(parents=True)
    (quotes_dir / "2026-11-30").symlink_to(holdout)
    assert health.check_archive(tmp_path, sessions.close.iloc[0] + timedelta(minutes=20)) == 1
    output = capsys.readouterr().out
    assert "Unexpected symlink in data/quarantine/forward-calendar-quotes" in output
    assert "Active intervals (optional): 0/0 verified" in output


def test_launchd_reports_failure_missing_job_and_pending(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(health.sys, "platform", "darwin")

    def run(command, **_):
        label = command[-1]
        if label.endswith("huber-account-active"):
            raise subprocess.CalledProcessError(113, command)
        output = f"\tstate = not running\n\tworking directory = {tmp_path.resolve()}\n"
        if label.endswith("forward-coverage"):
            output += "\truns = 0\n"
        else:
            exit_code = 1 if label.endswith("forward-calendar-quotes") else 0
            output += f"\truns = 2\n\tlast exit code = {exit_code}\n"
        return subprocess.CompletedProcess(command, 0, output)

    monkeypatch.setattr(health.subprocess, "run", run)
    assert health.check_launchd(tmp_path) == 1
    output = capsys.readouterr().out
    assert "opening-structure-observer: not running, last exit 0" in output
    assert "forward-calendar-quotes: not running, last exit 1" in output
    assert "huber-account-active: launchd status unavailable" in output
    assert "forward-coverage: not running, awaiting first exit" in output


def test_retry_starts_only_the_idle_affected_collector(tmp_path, sessions, monkeypatch, capsys):
    now = sessions.close.iloc[1] + timedelta(minutes=20)
    bars, calendar, active_quotes = health.COLLECTORS
    commands = []
    lookups = []
    initial = {bars: None, calendar: False, active_quotes: False}
    recovered = {bars: None, calendar: True, active_quotes: True}

    def fields(root, job):
        assert root == tmp_path
        first = job not in lookups
        state = "xpcproxy" if job == active_quotes and first else "not running"
        lookups.append(job)
        return f"test/{job}", {"state": state, "runs": "1" if first else "2"}

    monkeypatch.setattr(health, "launchd_fields", fields)
    monkeypatch.setattr(health.subprocess, "run", lambda command, **_: commands.append(command))
    monkeypatch.setattr(health.time, "sleep", lambda _: None)
    monkeypatch.setattr(health, "archive_status", lambda *_: recovered)
    assert health.retry_collection(tmp_path, now, initial) == recovered
    assert commands == [["launchctl", "kickstart", f"test/{calendar}"]]
    assert lookups == [calendar, active_quotes, calendar, active_quotes]
    assert "Rechecking forward archive" in capsys.readouterr().out


def test_retry_waits_for_the_new_run_through_transient_scheduler_results(
    tmp_path, sessions, monkeypatch
):
    now = sessions.close.iloc[1] + timedelta(minutes=20)
    bars, calendar, active_quotes = health.COLLECTORS
    initial = {bars: True, calendar: False, active_quotes: True}
    recovered = dict.fromkeys(health.COLLECTORS, True)
    observations = iter(
        [
            ("not running", "7"),
            None,
            ("not running", "7"),
            ("xpcproxy", "8"),
            ("not running", "8"),
        ]
    )
    commands, sleeps = [], []

    def fields(root, job):
        assert root == tmp_path and job == calendar
        observation = next(observations)
        if observation is not None:
            state, runs = observation
            return f"test/{job}", {"state": state, "runs": runs}
        return None

    monkeypatch.setattr(health, "launchd_fields", fields)
    monkeypatch.setattr(health.subprocess, "run", lambda command, **_: commands.append(command))
    monkeypatch.setattr(health.time, "sleep", lambda seconds: sleeps.append(seconds))
    monkeypatch.setattr(health, "archive_status", lambda *_: recovered)
    assert health.retry_collection(tmp_path, now, initial) == recovered
    assert commands == [["launchctl", "kickstart", f"test/{calendar}"]]
    assert len(sleeps) == 4


def test_retry_skips_final_bar_job_and_mismatched_workdir(tmp_path, monkeypatch, capsys):
    now = schedule("2027-06-01", "2027-06-01").open.iloc[0]
    bars, calendar, active_quotes = health.COLLECTORS
    status = {bars: False, calendar: False, active_quotes: True}

    def run(command, **_):
        assert command[:2] == ["launchctl", "print"]
        assert command[-1].endswith(calendar)
        return subprocess.CompletedProcess(
            command, 0, "\tstate = not running\n\tworking directory = /different/archive\n"
        )

    monkeypatch.setattr(health.subprocess, "run", run)
    assert health.retry_collection(tmp_path, now, status) == status
    output = capsys.readouterr().out
    assert "use the registered endpoint workflow" in output
    assert "working directory does not match selected archive" in output
