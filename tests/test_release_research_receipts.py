import base64
import importlib
import json
import sys
from collections import Counter
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest


@pytest.fixture
def monitor(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("check_release_research_receipts")


def test_release_registry_matches_declared_seasons_and_starts_pending(monitor, tmp_path):
    checks = monitor.scheduled_checks()
    keys = {(entry.case, entry.day, entry.name) for entry in checks}
    assert len(keys) == len(checks)
    assert {entry.case for entry in checks} == {
        "C20",
        "C21",
        "C22",
        "C23",
        "C24",
        "C25",
        "C26",
        "C28",
        "C29",
    }
    assert Counter(entry.name for entry in checks if entry.case == "C20") == {
        "eia_crude": 6,
        "matched_inputs": 6,
        "iex_release": 6,
        "iex_comparison": 6,
    }
    assert ("C21", date(2026, 12, 8), "seasonal_primary") in keys
    assert ("C21", date(2026, 12, 9), "seasonal_backup") in keys
    assert ("C22", date(2026, 12, 16), "iex_release") in keys
    assert ("C24", date(2026, 12, 9), "iex_release_samples") in keys
    assert ("C25", date(2026, 12, 8), "nfib") in keys
    assert ("C25", date(2026, 12, 8), "iex_opening_history") in keys
    claims_publishers = {(date(2026, 12, day), "dol_claims") for day in (10, 17, 24, 31)}
    claims_pilots = {
        (date(2026, 12, day), name)
        for day in (24, 31)
        for name in ("iex_opening_samples", "matched_claims_editions")
    }
    assert {(entry.day, entry.name) for entry in checks if entry.case == "C26"} == (
        claims_publishers | claims_pilots
    )
    assert {(entry.day, entry.name) for entry in checks if entry.case == "C28"} == {
        (date(2026, 12, 11), "census_business_formation"),
        (date(2026, 12, 11), "iex_release_samples"),
    }
    assert {(entry.day, entry.name) for entry in checks if entry.case == "C29"} == {
        (date(2026, 12, 10), "bls_cpi_api"),
    }
    assert all(entry.deadline < monitor.audit_clock(entry.day) for entry in checks)

    cutoff = datetime(2026, 12, 6, 1, tzinfo=UTC)
    values = monitor.audit(tmp_path.resolve(), checks, cutoff)["checks"]
    assert {item["status"] for item in values} == {"pending"}
    assert not list(tmp_path.iterdir())


def test_c28_coverage_keeps_quote_receipts_when_the_publisher_archive_is_invalid(
    monitor, tmp_path, monkeypatch
):
    publication = importlib.import_module("opening_receipt_publication")
    day, release = monitor.C28_DAY, monitor.C28_RELEASE
    checks = [check for check in monitor.scheduled_checks() if check.case == "C28"]
    assert {row["status"] for row in monitor.audit(tmp_path, checks, release)["checks"]} == {
        "schedule_unverified"
    }
    source = {
        "status": "verified",
        "scope": "c28_bfs_release_source_feasibility",
        "archive": monitor.C28_CENSUS_ARCHIVE,
        "report_sha256": monitor.C28_CENSUS_SHA256,
        "available_at_utc": (release - timedelta(days=1)).isoformat(),
        "next_scheduled": {
            "reference_month": "2026-11",
            "release_date_et": str(day),
            "scheduled_at_utc": release.isoformat(),
        },
    }
    monkeypatch.setattr(monitor.bfs, "verify", lambda *_: source)
    market = monitor.bfs_market
    binding = market.plan(monitor.bfs_publisher.plan(source)[0])
    requested = release + timedelta(seconds=5)
    received = requested + timedelta(milliseconds=2)
    available = release + timedelta(seconds=11)
    monkeypatch.setattr(market, "now_utc", lambda: available)
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    census_slot = tmp_path / monitor.bfs_publisher.ARCHIVE / "scheduled" / str(day)
    publication.publish_timed_report(census_slot / "scheduled-release" / "observation.json", {})

    quote = {"t": requested.isoformat(), "bp": 10, "ap": 11, "bs": 1, "as": 1, "bx": "V", "ax": "V"}
    raw = json.dumps({"quotes": {"IWM": quote}}).encode()
    sample = tmp_path / market.ARCHIVE / "scheduled" / str(day) / "+5s"
    market.publish(sample / "plan.json", binding)
    market.publish(
        sample / "receipt.json",
        {
            "url": market.URL,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": received.isoformat(),
            "http_status": 200,
            "error": None,
            "body_sha256": sha256(raw).hexdigest(),
            "body": base64.b64encode(raw).decode(),
        },
    )
    market.complete(sample, binding, binding["slots"]["+5s"])
    _, early = monitor.audit(tmp_path, checks, available - timedelta(microseconds=1))["checks"]
    assert early["samples"]["+5s"] == {"status": "not_observed"}

    census, quotes = monitor.audit(tmp_path, checks, monitor.audit_clock(day))["checks"]
    assert census["status"] == "invalid_archive"
    assert quotes["status"] == "partial" and quotes["feed"] == "iex"
    assert quotes["planned_samples"] == 7
    assert quotes["quote_statuses"] == {"IWM": {"two_sided": 1}, "SPY": {"missing": 1}}
    assert quotes["samples"]["+5s"]["received_at_utc"] == received.isoformat()
    assert quotes["samples"]["+5s"]["available_at_utc"] == available.isoformat()
    assert not quotes["samples"]["+5s"]["published_by_deadline"]


def test_audit_keeps_a_verified_edition_distinct_from_a_verified_pair(monitor, tmp_path):
    day = date(2026, 12, 8)
    cutoff = monitor.audit_clock(day)
    deadline = cutoff - timedelta(hours=1)
    observation = {
        "status": "verified",
        "available_at_utc": deadline.isoformat(),
        "published_by_deadline": False,
        "macro_value": "not in the coverage receipt",
    }
    report = {"attempts": {"plus-1m": {"status": "source_unavailable"}, "plus-6m": observation}}

    def failed(*_):
        raise ValueError("test archive checksum differed")

    checks = [
        monitor.Check("C25", day, "nfib", deadline, failed),
        monitor.Check(
            "C25",
            day,
            "bls_productivity",
            deadline,
            lambda _, clock: monitor.published_attempts(
                report, clock, deadline, match="revision_percentage_points"
            ),
        ),
    ]
    error, unpaired = monitor.audit(tmp_path.resolve(), checks, cutoff)["checks"]
    assert error["status"] == "invalid_archive"
    assert unpaired["status"] == "pair_unverified"
    assert unpaired["verified_editions"] == 1 and unpaired["verified_pairs"] == 0
    assert unpaired["first_verified_at_utc"] is None
    assert not unpaired["attempts"]["plus-6m"]["published_by_deadline"]
    assert "macro_value" not in unpaired["attempts"]["plus-6m"]
    observation["revision_percentage_points"] = {"test": "1.0"}
    paired = monitor.audit(tmp_path.resolve(), checks, cutoff)["checks"][1]
    assert paired["status"] == "pair_verified" and paired["verified_pairs"] == 1


def test_c29_coverage_preserves_both_publication_clocks_and_isolates_a_bad_sample(
    monitor, tmp_path, monkeypatch, capsys
):
    publication = importlib.import_module("opening_receipt_publication")
    observer = monitor.cpi
    release = observer.RELEASE
    tick = timedelta(microseconds=1)
    baseline_time = release - timedelta(days=4)
    checks = [check for check in monitor.scheduled_checks() if check.case == "C29"]
    (check,) = checks
    assert check.deadline == release + timedelta(minutes=57)
    folder = tmp_path / observer.ARCHIVE / "scheduled" / str(check.day)
    baseline = {"sha256": "baseline-proof", "available_at_utc": baseline_time.isoformat()}
    reports = {}

    def read_baseline(_, cutoff):
        return baseline if baseline_time <= cutoff else None

    def reconstruct(path, start, bound):
        assert bound is baseline and start == observer.SLOTS[path.name]
        return reports[path.name]

    def publish_slot(name, available, status="verified"):
        clock = observer.SLOTS[name] + timedelta(seconds=2)
        report = {
            "status": status,
            "last_source_received_at_utc": clock.isoformat(),
            "receipt_sha256": {"core": f"{name}-receipt"},
            "levels": {"core": "left in the source observation"},
        }
        reports[name] = report
        path = folder / name / "observation.json"
        monkeypatch.setattr(publication, "now_utc", lambda: available)
        publication.publish_timed_report(path, report)
        return path

    def read(cutoff):
        (row,) = monitor.audit(tmp_path, checks, cutoff)["checks"]
        return row

    monkeypatch.setattr(observer, "load_baseline", read_baseline)
    monkeypatch.setattr(observer, "reconstruct", reconstruct)
    assert read(baseline_time - tick)["status"] == "pending"
    assert read(check.deadline)["status"] == "edition_unverified"

    pre_release = release - timedelta(seconds=45)
    publish_slot("minus-1m", pre_release, "baseline_observed")
    assert read(pre_release)["verified_editions"] == 0
    late, timely = release + timedelta(minutes=4), release + timedelta(minutes=7)
    publish_slot("plus-1m", late)
    row = read(late - tick)
    assert row["status"] == "pending" and row["first_verified_at_utc"] is None
    row = read(late)
    assert row["status"] == "edition_verified_late"
    assert row["first_verified_at_utc"] == late.isoformat() and row["first_on_time_at_utc"] is None

    publish_slot("plus-6m", timely)
    broken = publish_slot("plus-15m", release + timedelta(minutes=16))
    broken.write_text("{}")
    audit_time = monitor.audit_clock(check.day)
    row = read(audit_time)
    assert row["status"] == "edition_verified"
    assert row["verified_editions"] == 2 and row["verified_on_time_editions"] == 1
    assert row["first_verified_at_utc"] == late.isoformat()
    assert row["first_on_time_at_utc"] == timely.isoformat()
    assert row["attempts"]["plus-15m"]["status"] == "invalid_archive"
    assert row["attempts"]["minus-1m"]["status"] == "baseline_observed"
    assert "levels" not in row["attempts"]["plus-6m"]

    monkeypatch.setattr(monitor, "now_utc", lambda: audit_time)
    monkeypatch.setattr(publication, "now_utc", lambda: audit_time + tick)
    monkeypatch.setattr(
        sys, "argv", ["check_release_research_receipts.py", "run-due", "--root", str(tmp_path)]
    )
    assert monitor.main() == 0
    reply = json.loads(capsys.readouterr().out)
    path = tmp_path / reply["archive"]
    assert publication.read_timed_report(path, audit_time) is None
    payload, _ = publication.read_timed_report(path, audit_time + tick)
    recorded = json.loads(payload)["checks"]
    components = {(entry["case"], entry["component"]): entry for entry in recorded}
    expected = {
        (item.case, item.name) for item in monitor.scheduled_checks() if item.day == check.day
    }
    assert set(components) == expected
    assert components[(check.case, check.name)] == row


def test_scheduled_audit_retains_a_time_bound_receipt_for_the_selected_day(
    monitor, tmp_path, monkeypatch, capsys
):
    root = tmp_path.resolve()
    day = date(2026, 12, 8)
    at = monitor.audit_clock(day)
    tick = timedelta(microseconds=1)
    publication = importlib.import_module("opening_receipt_publication")
    actual = at - tick

    def read(_root, when):
        assert when == at
        return {"status": "unverified"}

    checks = [
        monitor.Check("C24", date(2026, 12, 9), "publisher", at + timedelta(days=1), read),
        monitor.Check("C25", day, "bls_productivity", at, read),
    ]
    monkeypatch.setattr(monitor, "scheduled_checks", lambda: checks)
    monkeypatch.setattr(monitor, "now_utc", lambda: actual)
    monkeypatch.setattr(publication, "now_utc", lambda: actual + tick)
    monkeypatch.setattr(
        sys, "argv", ["check_release_research_receipts.py", "run-due", "--root", str(root)]
    )
    assert monitor.main() == 0
    assert json.loads(capsys.readouterr().out) == {"status": "outside_audit_window"}
    assert not (root / monitor.ARCHIVE).exists()

    actual = at
    assert monitor.main() == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply["check_statuses"] == {"unverified": 1}
    archive = root / reply["archive"]
    assert publication.read_timed_report(archive, at) is None
    raw, available = publication.read_timed_report(archive, at + tick)
    assert available == at + tick
    recorded = json.loads(raw)
    assert [row["session_date_et"] for row in recorded["checks"]] == [day.isoformat()]
    assert recorded["as_of_utc"] == at.isoformat()

    actual = available
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "check_release_research_receipts.py",
            "publications",
            "--root",
            str(root),
            "--session",
            str(day),
        ],
    )
    assert monitor.main() == 0
    (session,) = json.loads(capsys.readouterr().out)["sessions"]
    assert session["status"] == "published_on_time"
    assert session["attempts"][archive.name]["check_statuses"] == {"unverified": 1}


def test_claims_report_publishes_matching_evidence_even_when_market_samples_are_missing(
    monitor, tmp_path, monkeypatch, capsys
):
    day = date(2026, 12, 24)
    prior_day = date(2026, 12, 17)
    claims_at = monitor.claims.scheduled_at(day) + timedelta(minutes=1)
    started = monitor.audit_clock(day)
    publication = importlib.import_module("opening_receipt_publication")
    tick = timedelta(microseconds=1)
    _, release_slots = monitor.productivity_market.calendar_windows(
        day, monitor.claims.scheduled_at(day)
    )["release"]
    claim_start = release_slots["before_release"].start
    attempt = (
        tmp_path
        / monitor.claims.ARCHIVE
        / "iex-opening-snapshots"
        / "scheduled"
        / str(day)
        / "before_release"
    )
    publication.publish(attempt / "started.json", {"started_at_utc": claim_start.isoformat()})
    prior = {
        "status": "verified",
        "available_at_utc": (claims_at - timedelta(days=7)).isoformat(),
        "receipt_sha256": {"dated-pdf": "prior-edition"},
        "initial_claims": {"week_ending": "2026-12-12", "advance": 190000},
        "continuing_claims": {"week_ending": "2026-12-05", "advance": 1740000},
    }
    current = {
        "status": "verified",
        "release_date_et": str(day),
        "available_at_utc": claims_at.isoformat(),
        "receipt_sha256": {"dated-pdf": "current-edition"},
        "initial_claims": {
            "week_ending": "2026-12-19",
            "advance": 192000,
            "previous_advance": 190000,
            "previous_revised": 191000,
            "published_weekly_change": 1000,
        },
        "continuing_claims": {
            "week_ending": "2026-12-12",
            "advance": 1742000,
            "previous_advance": 1740000,
            "previous_revised": 1741000,
            "published_weekly_change": 1000,
        },
    }

    def source(_archive, session, cutoff):
        assert session in (prior_day, day)
        edition = prior if session == prior_day else current
        return {"plus-1m": edition} if monitor.stamp(edition["available_at_utc"]) <= cutoff else {}

    monkeypatch.setattr(monitor.claims, "scheduled_attempts", source)
    monkeypatch.setattr(monitor, "now_utc", lambda: started)
    monkeypatch.setattr(publication, "now_utc", lambda: started + tick)
    monkeypatch.setattr(
        sys, "argv", ["check_release_research_receipts.py", "run-due", "--root", str(tmp_path)]
    )
    assert monitor.main() == 0
    reply = json.loads(capsys.readouterr().out)
    assert reply["check_statuses"] == {
        "edition_verified": 1,
        "unverified": 1,
        "pair_verified": 1,
    }
    path = tmp_path / reply["archive"]
    assert publication.read_timed_report(path, started) is None
    payload, _ = publication.read_timed_report(path, started + tick)
    checks = {row["component"]: row for row in json.loads(payload)["checks"]}
    pairs = checks["matched_claims_editions"]
    assert pairs["first_verified_at_utc"] == claims_at.isoformat()
    assert pairs["pairs"]["plus-1m"]["prior_receipt_sha256"] == {"dated-pdf": "prior-edition"}
    assert pairs["pairs"]["plus-1m"]["current_receipt_sha256"] == {"dated-pdf": "current-edition"}
    assert "initial_claims" not in pairs["pairs"]["plus-1m"]
    market = checks["iex_opening_samples"]
    assert market["sample_statuses"] == {"capture_unpublished": 1, "unobserved": 65}
    assert market["samples"]["before_release"] == {
        "status": "capture_unpublished",
        "started_at_utc": claim_start.isoformat(),
    }
    assert market["opening_inputs_at_cutoff"]["verified_claims_pairs"] == ["plus-1m"]
    assert (
        market["opening_inputs_at_cutoff"]["claims_evidence"]["plus-1m"]["initial_claims"][
            "published_weekly_change"
        ]
        == 1000
    )
    assert market["opening_inputs_at_cutoff"]["paired_minute_bars"]["paired_minutes"] == 0


def test_c26_conflicting_current_counts_withhold_otherwise_matched_pairs(
    monitor, tmp_path, monkeypatch
):
    day = date(2026, 12, 24)
    prior_day = day - timedelta(days=7)
    first = monitor.claims.scheduled_at(day) + timedelta(minutes=1)
    second = first + timedelta(minutes=5)
    prior = {
        "status": "verified",
        "release_date_et": str(prior_day),
        "available_at_utc": (first - timedelta(days=7)).isoformat(),
        "receipt_sha256": {"dated-pdf": "prior"},
        "initial_claims": {"week_ending": "2026-12-12", "advance": 190000},
        "continuing_claims": {"week_ending": "2026-12-05", "advance": 1740000},
    }
    current = {
        "status": "verified",
        "release_date_et": str(day),
        "available_at_utc": first.isoformat(),
        "receipt_sha256": {"dated-pdf": "first"},
        "initial_claims": {
            "week_ending": "2026-12-19",
            "advance": 192000,
            "previous_advance": 190000,
            "previous_revised": 191000,
            "published_weekly_change": 1000,
        },
        "continuing_claims": {
            "week_ending": "2026-12-12",
            "advance": 1742000,
            "previous_advance": 1740000,
            "previous_revised": 1741000,
            "published_weekly_change": 1000,
        },
    }
    conflicting = {
        **current,
        "available_at_utc": second.isoformat(),
        "receipt_sha256": {"dated-pdf": "second"},
        "initial_claims": {
            **current["initial_claims"],
            "advance": 190000,
            "published_weekly_change": -1000,
        },
    }
    monkeypatch.setattr(
        monitor.claims,
        "scheduled_attempts",
        lambda _, session, _cutoff: (
            {"plus-1m": prior}
            if session == prior_day
            else {
                "plus-1m": current,
                "plus-6m": conflicting,
            }
        ),
    )
    before = second - timedelta(microseconds=1)
    assert (
        monitor.claims_pair_status(tmp_path, before, day=day, deadline=second)["status"]
        == "pair_verified"
    )
    after = monitor.claims_pair_status(tmp_path, second, day=day, deadline=second)
    assert after["status"] == "pair_unverified" and after["verified_pairs"] == 0
    assert [row["status"] for row in after["pairs"].values()] == ["verified_pair", "verified_pair"]
    assert {row["field"] for row in after["conflicts"]} == {"advance", "published_weekly_change"}
    assert {row["series"] for row in after["conflicts"]} == {"initial_claims"}


def test_publications_distinguish_missing_late_corrupt_and_wrong_session(
    monitor, tmp_path, monkeypatch
):
    root = tmp_path.resolve()
    day = date(2026, 12, 8)
    started = monitor.audit_clock(day)
    deadline = monitor.audit_clock(day, at=monitor.AUDIT_END)
    tick = timedelta(microseconds=1)
    checks = [
        monitor.Check("C25", day, "nfib", started - tick, lambda *_: {"status": "unverified"})
    ]
    publication = importlib.import_module("opening_receipt_publication")

    def status(cutoff):
        (session,) = monitor.publication_status(root, checks, cutoff)["sessions"]
        return session

    folder = root / monitor.ARCHIVE / str(day)
    folder.mkdir(parents=True)
    report_path = folder / f"{started:{monitor.REPORT_STAMP}}.json"
    report = monitor.audit(root, checks, started)
    report_path.write_text(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    assert status(deadline - tick)["status"] == "pending"
    assert status(deadline)["status"] == "unpublished"
    assert status(deadline)["attempts"] == {}
    report_path.unlink()

    published = deadline + tick
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    publication.publish_timed_report(report_path, report)
    assert status(deadline)["status"] == "unpublished"
    late = status(published)
    assert late["status"] == "published_late"
    assert late["attempts"][report_path.name]["published_at_utc"] == published.isoformat()

    report_path.write_text("{}")
    contaminated = started + tick
    wrong_path = folder / f"{contaminated:{monitor.REPORT_STAMP}}.json"
    report["as_of_utc"] = contaminated.isoformat()
    report["checks"][0]["session_date_et"] = "2026-12-09"
    publication.publish_timed_report(wrong_path, report)
    invalid = status(published)
    assert invalid["status"] == "invalid_archive"
    assert "checksum mismatch" in invalid["attempts"][report_path.name]["reason"]
    assert "registered session checks" in invalid["attempts"][wrong_path.name]["reason"]
