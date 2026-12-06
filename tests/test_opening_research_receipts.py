import json
import sys
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_opening_research_receipts as receipts  # noqa: E402
import opening_context_receipts as context_receipts  # noqa: E402
import opening_operator_delivery as delivery  # noqa: E402
import opening_receipt_publication as publication  # noqa: E402
import probe_alpaca_stream as probe  # noqa: E402
import watch_opening_research_receipts as operator  # noqa: E402

from tradingbuddy.data.alpaca_receipts import ReceiptPage  # noqa: E402


def test_operator_export_binds_first_saved_report_and_omits_detail(tmp_path, monkeypatch):
    session = receipts.EXTENDED_SESSION
    checked = delivery.operator_time(session)
    published = checked + timedelta(seconds=1)
    monkeypatch.setattr(publication, "now_utc", lambda: published)
    report = {
        "session_date_et": session.isoformat(),
        "checked_at_utc": checked.isoformat(),
        "status": "attention_required",
        "reasons": ["publisher_evidence_unverified"],
        "detail": "a private archive path",
    }
    path = tmp_path / "operator.json"
    publication.publish_timed_report(path, report)
    operator.export_operator_result(tmp_path, session, report, path, published)
    export = tmp_path / delivery.EXPORT_ARCHIVE / f"{session.isoformat()}.json"
    first = export.read_bytes()
    observed = delivery.verified_export(first, session, published)
    assert observed["operator_report_sha256"] == sha256(path.read_bytes()).hexdigest()
    assert b"private archive path" not in first
    with pytest.raises(ValueError, match="failed verification"):
        delivery.verified_export(first, session, checked)

    retry = tmp_path / "operator-retry.json"
    revised = {**report, "status": "verified", "reasons": []}
    publication.publish_timed_report(retry, revised)
    operator.export_operator_result(tmp_path, session, revised, retry, published)
    assert export.read_bytes() == first


@pytest.mark.parametrize(
    "case",
    [
        "verified",
        "section_failed",
        "section_late",
        "late_start",
        "completion_at_deadline",
        "late_completion",
        "tampered_report",
        "integrated_readout",
        "scheduled_readout_omitted",
    ],
)
def test_operator_replays_a_linked_opening_attempt_at_its_own_clock(
    tmp_path, monkeypatch, capsys, case
):
    session = receipts.EXTENDED_SESSION
    scheduled = operator.scheduled_start(session)
    started = scheduled + timedelta(minutes=1 if case == "late_start" else 0, seconds=3)
    tick = timedelta(microseconds=1)
    deadline = delivery.operator_time(session)
    available = {
        "completion_at_deadline": deadline - tick,
        "late_completion": deadline,
    }.get(case, started + timedelta(seconds=7))
    checked = deadline + (timedelta(seconds=3) if case == "late_completion" else timedelta())
    clock = started
    report_clocks = iter((started, available))

    class ReportClock(datetime):
        @classmethod
        def now(cls, _):
            return next(report_clocks)

    def session_status(root, requested, at, **scopes):
        assert (root, requested, at) == (tmp_path, session, started)
        assert all(scopes.values())
        sections = {key: {"status": "verified"} for key in (*operator.REQUIRED, *operator.EXTENDED)}
        sections[receipts.H1_SECTION]["status"] = (
            "requires_review" if case == "section_failed" else "reproduced"
        )
        sections[receipts.H1_VISIBILITY_SECTION]["status"] = "verified_on_time"
        if case == "section_late":
            sections["c1_delayed_sip_candles"]["status"] = "late"
            sections[receipts.H1_VISIBILITY_SECTION]["status"] = "verified_published_late"
        if case == "integrated_readout":
            assert scopes["include_h1_readout"]
            sections[receipts.H1_READOUT_SECTION] = {"status": "requires_review"}
        return {"session_date_et": session.isoformat(), **sections}

    receipts_args = [
        "publisher",
        "--session",
        session.isoformat(),
        "--root",
        str(tmp_path),
        "--retain",
        "--record-attempt",
        "--include-quote-connections",
        "--include-wick-inputs",
        "--include-h1-reconciliation",
        "--include-h1-inputs",
        "--include-h1-quote-handoff",
        "--include-h1-quote-visibility",
    ]
    if case == "integrated_readout":
        receipts_args += ["--include-h1-paper-account", "--include-h1-readout"]
    monkeypatch.setattr(sys, "argv", receipts_args)
    monkeypatch.setattr(receipts, "datetime", ReportClock)
    monkeypatch.setattr(receipts, "session_status", session_status)
    monkeypatch.setattr(publication, "now_utc", lambda: clock)
    publisher = publication.publish_timed_report

    def publish_at_own_clock(path, value):
        nonlocal clock
        clock = (started if path.name == "started.json" else available) + tick
        publisher(path, value)

    monkeypatch.setattr(receipts, "publish_timed_report", publish_at_own_clock)
    assert receipts.main() == (3 if case in {"section_failed", "integrated_readout"} else 0)
    capsys.readouterr()
    assert operator.operator_check(tmp_path, session, scheduled)["status"] == "pending"
    # The status report exists at this clock, but its attempt completion is still unavailable.
    if case == "late_start":
        unavailable = operator.operator_check(tmp_path, session, available)
        assert unavailable["reasons"] == [
            "publisher_started_late",
            "publisher_completion_not_observed",
        ]
    if case == "tampered_report":
        path = tmp_path / receipts.STATUS_ARCHIVE / f"{available:{receipts.STAMP}}.json"
        data = json.loads(path.read_bytes())
        data["sessions"][0][receipts.H1_SECTION]["status"] = "requires_review"
        path.write_text(json.dumps(data))
    reasons = {
        "verified": [],
        "section_failed": ["required_sections_need_review"],
        "section_late": ["required_sections_late"],
        "late_start": ["publisher_started_late"],
        "completion_at_deadline": [],
        "late_completion": ["publisher_completed_late"],
        "tampered_report": ["publisher_evidence_unverified"],
        "integrated_readout": ["required_sections_need_review"],
        "scheduled_readout_omitted": ["publisher_evidence_unverified"],
    }[case]

    class WatchClock(datetime):
        @classmethod
        def now(cls, _):
            return checked

    clock = checked + tick
    monkeypatch.setattr(operator, "datetime", WatchClock)
    watch_args = ["watch", "--session", session.isoformat(), "--root", str(tmp_path), "--retain"]
    if case in {"integrated_readout", "scheduled_readout_omitted"}:
        watch_args.append("--require-h1-readout")
    monkeypatch.setattr(
        sys,
        "argv",
        watch_args,
    )
    assert operator.main() == (3 if reasons else 0)
    report = json.loads(capsys.readouterr().out)
    if case == "integrated_readout":
        assert report["h1_cutoff_readout"] == {"status": "requires_review"}
    assert report["reasons"] == reasons
    path = tmp_path / operator.ARCHIVE / session.isoformat() / f"{checked:{receipts.STAMP}}.json"
    assert publication.read_timed_report(path, checked) is None
    raw, _ = publication.read_timed_report(path, clock)
    assert json.loads(raw) == report
    if case == "late_completion":
        on_schedule = operator.operator_check(tmp_path, session, deadline)
        assert on_schedule["reasons"] == ["publisher_completion_not_observed"]


def test_operator_distinguishes_no_start_from_an_interrupted_start(tmp_path, monkeypatch):
    session = receipts.SESSIONS[0]
    scheduled = operator.scheduled_start(session)
    checked = scheduled + timedelta(minutes=7)
    assert operator.operator_check(tmp_path, session, checked)["reasons"] == [
        "publisher_start_not_observed"
    ]

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return scheduled

    def interrupted(*_, **__):
        raise KeyboardInterrupt

    monkeypatch.setattr(receipts, "datetime", Clock)
    monkeypatch.setattr(publication, "now_utc", lambda: scheduled)
    monkeypatch.setattr(receipts, "session_status", interrupted)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "publisher",
            "--session",
            session.isoformat(),
            "--root",
            str(tmp_path),
            "--retain",
            "--record-attempt",
        ],
    )
    with pytest.raises(KeyboardInterrupt):
        receipts.main()
    assert operator.operator_check(tmp_path, session, checked)["reasons"] == [
        "publisher_completion_not_observed"
    ]


def test_check_keeps_each_schedule_and_unfinished_capture_separate(tmp_path):
    session = receipts.SESSIONS[0]
    opened, deadline = receipts.opening_bounds(session, minutes=receipts.MODEL_MINUTES)
    parent = receipts.opening_archive(tmp_path, session, receipts.MODEL_MINUTES)
    attempt = parent / "iex-test"
    attempt.mkdir(parents=True)
    (attempt / "manifest.json").write_text("invalid")

    def check(minutes):
        report = receipts.session_status(tmp_path, session, opened + timedelta(minutes=minutes))
        return {key: value["status"] for key, value in report.items() if key.startswith("c")}

    opening = "c2_iex_opening_quotes"
    history = "c2_iex_historical_quotes"
    reference = "c1_delayed_sip_reference"
    assert check(32) == {opening: "pending", reference: "pending", history: "pending"}
    assert check(33) == {opening: "unverified", reference: "pending", history: "pending"}
    manifest = {"started_at": opened.isoformat(), "finished_at": deadline.isoformat()}
    (attempt / "manifest.json").write_text(json.dumps(manifest))
    assert check(35) == {opening: "not_observed", reference: "not_observed", history: "pending"}
    (attempt / "manifest.json").unlink()
    assert check(59) == {opening: "not_observed", reference: "not_observed", history: "incomplete"}
    start = {
        "session_date_et": session.isoformat(),
        "feed": "iex",
        "started_at": opened.isoformat(),
    }
    (attempt / probe.CAPTURE_START_FILE).write_text(json.dumps(start))
    assert check(59) == {opening: "incomplete", reference: "not_observed", history: "incomplete"}


def test_full_report_replays_the_original_visibility_of_iex_verification(tmp_path, monkeypatch):
    session = receipts.SESSIONS[0]
    opened, finished = receipts.opening_bounds(session, minutes=receipts.MODEL_MINUTES)
    checked = opened + timedelta(minutes=35)
    available = checked + timedelta(microseconds=2)
    attempt = receipts.opening_archive(tmp_path, session, receipts.MODEL_MINUTES) / "iex-test"
    attempt.mkdir(parents=True)
    manifest = json.dumps({"started_at": opened.isoformat(), "finished_at": finished.isoformat()})
    (attempt / "manifest.json").write_text(manifest)
    result = {
        "manifest_sha256": sha256(manifest.encode()).hexdigest(),
        "quote_observations": {"status": "not_observed"},
    }
    saved = {
        "scope": "scheduled_opening_research_input_receipts",
        "checked_at_utc": checked.isoformat(),
        "available_at_utc": (checked + timedelta(microseconds=1)).isoformat(),
        "sessions": [receipts.session_status(tmp_path, session, checked)],
    }
    path = tmp_path / "saved.json"
    path.write_text(json.dumps(saved))
    (attempt.parent / "iex-orphan").mkdir()
    verification = attempt / "verification.json"
    # A legacy result without recorded publication cannot enter a saved view.
    verification.write_text(json.dumps(result))
    name = "c2_iex_opening_quotes"
    assert receipts.session_status(tmp_path, session, available)[name] == saved["sessions"][0][name]
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(verification, result)
    monkeypatch.setattr(receipts.opening_stream, "read_attempt", lambda *_a, **_k: (result, []))
    monkeypatch.setattr(receipts.opening_stream, "cutoff_outcome", lambda *_: ("blocked", 3))
    current = receipts.session_status(tmp_path, session, available)
    assert current[name]["verification_available_at_utc"] == available.isoformat()
    verified = receipts.verify_saved_report(path, tmp_path, available)
    assert verified["receipt_sha256"] == sha256(path.read_bytes()).hexdigest()
    assert name in verified["verified_sections"][session.isoformat()]
    saved["sessions"][0][name] = current[name]
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="does not reproduce.*c2_iex_opening_quotes"):
        receipts.verify_saved_report(path, tmp_path, available)


def test_history_cli_uses_the_clocked_capture_and_refuses_a_different_manifest(
    tmp_path, monkeypatch, capsys
):
    session = receipts.SESSIONS[0]
    opened, finished = receipts.opening_bounds(session, minutes=receipts.MODEL_MINUTES)
    checked = opened + timedelta(minutes=59)
    attempt = receipts.opening_archive(tmp_path, session, receipts.MODEL_MINUTES) / "iex-test"
    attempt.mkdir(parents=True)
    (attempt.parent / "iex-orphan").mkdir()
    manifest = json.dumps({"started_at": opened.isoformat(), "finished_at": finished.isoformat()})
    (attempt / "manifest.json").write_text(manifest)
    report = {"stream_manifest_sha256": "0" * 64, "quote_record_comparison": {}, "cutoffs": []}

    def compare(archive, actual_session, opening, deadline, minutes, client, **options):
        assert (archive, actual_session, opening, deadline) == (attempt, session, opened, finished)
        assert minutes == receipts.MODEL_MINUTES and client is None
        assert options == {"preflight": False, "verification_as_of": checked}
        return report

    monkeypatch.setattr(receipts.quote_history, "now_utc", lambda: checked)
    monkeypatch.setattr(receipts.quote_history, "compare", compare)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "compare",
            "--root",
            str(tmp_path),
            "--session",
            str(session),
            "--require-published-verification",
        ],
    )
    destination = attempt / "quote-history-reconciliation.json"
    with pytest.raises(SystemExit) as failure:
        receipts.quote_history.main()
    assert failure.value.code == 2
    assert (
        "Opening capture changed during historical quote reconciliation" in capsys.readouterr().err
    )
    assert not destination.exists()

    report["stream_manifest_sha256"] = sha256(manifest.encode()).hexdigest()
    receipts.quote_history.main()
    assert json.loads(destination.read_bytes()) == report
    assert publication.marker_for(destination).is_file()


@pytest.mark.parametrize(
    ("session", "checked", "extra_sections"),
    [
        (receipts.SESSIONS[0], "2026-12-04T17:03:14Z", set()),
        (receipts.EXTENDED_SESSION, "2026-12-04T17:39:35Z", {"c1_delayed_sip_candles"}),
        (
            receipts.EXTENDED_SESSION,
            receipts.HISTORICAL_SIP_BARS_START.isoformat(),
            {"c1_delayed_sip_candles", "c1_delayed_sip_historical_bars"},
        ),
        (
            receipts.EXTENDED_SESSION,
            receipts.OPENING_CONTEXT_START.isoformat(),
            {"c1_delayed_sip_candles", "c1_delayed_sip_historical_bars", "opening_context"},
        ),
    ],
)
def test_preflight_replay_recovers_the_sections_active_at_its_check_time(
    tmp_path, session, checked, extra_sections
):
    check = datetime.fromisoformat(checked)
    published = check + timedelta(microseconds=1)
    row = receipts.session_status(tmp_path, session, check)
    expected = {"c1_delayed_sip_reference", "c2_iex_opening_quotes", "c2_iex_historical_quotes"}
    assert row.keys() == {"session_date_et"} | expected | extra_sections
    data = {
        "scope": "scheduled_opening_research_input_receipts",
        "checked_at_utc": check.isoformat(),
        "available_at_utc": published.isoformat(),
        "sessions": [row],
    }
    saved = tmp_path / "preflight.json"
    saved.write_text(json.dumps(data))
    verified = receipts.verify_saved_report(saved, tmp_path, published)
    assert set(verified["verified_sections"][session.isoformat()]) == expected | extra_sections

    if "opening_context" in extra_sections:
        del row["opening_context"]
        saved.write_text(json.dumps(data))
        with pytest.raises(ValueError, match="does not reproduce.*opening_context"):
            receipts.verify_saved_report(saved, tmp_path, published)


def test_combined_report_replays_quote_connection_publication_and_original_scope(
    tmp_path, monkeypatch
):
    session = receipts.SESSIONS[0]
    minutes = receipts.MODEL_MINUTES
    opened, finished = receipts.opening_bounds(session, minutes=minutes)
    due = opened + timedelta(minutes=minutes) + receipts.QUOTE_CONNECTION_DELAY
    available = due + timedelta(seconds=1)
    attempt = receipts.opening_archive(tmp_path, session, minutes) / "iex-test"
    attempt.mkdir(parents=True)
    manifest = json.dumps({"started_at": opened.isoformat(), "finished_at": finished.isoformat()})
    (attempt / "manifest.json").write_text(manifest)
    data = {
        "scope": "opening_quote_connection_audit",
        "session_date_et": session.isoformat(),
        "manifest_sha256": sha256(manifest.encode()).hexdigest(),
        "quote_observations": {
            "status": "unverified",
            "continuous_subscription_from_open": False,
            "both_symbols_two_sided": 1,
            "cutoffs": [
                {"connection_state": "subscribed"},
                {"connection_state": "no_active_subscription"},
            ],
        },
    }
    name = "c2_iex_quote_connections"

    def session_at(clock):
        return receipts.session_status(tmp_path, session, clock, include_quote_connections=True)

    def write_report(path, row, clock, **scope):
        path.write_text(
            json.dumps(
                {
                    "scope": "scheduled_opening_research_input_receipts",
                    "checked_at_utc": clock.isoformat(),
                    "available_at_utc": clock.isoformat(),
                    "sessions": [row],
                    **scope,
                }
            )
        )

    assert session_at(due - timedelta(microseconds=1))[name]["status"] == "pending"
    previous = tmp_path / "previous.json"
    write_report(previous, receipts.session_status(tmp_path, session, due), due)
    source = attempt / "quote-connection-audit.json"
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(source, data)
    before = available - timedelta(microseconds=1)
    assert session_at(before)[name]["status"] == "not_observed"
    monkeypatch.setattr(receipts.opening_stream, "quote_connection_audit", lambda *_a, **_k: data)
    current = session_at(available)
    assert current[name] == {
        "scheduled_at_utc": due.isoformat(),
        "status": "unverified",
        "manifest_sha256": data["manifest_sha256"],
        "audit_available_at_utc": available.isoformat(),
        "audit_sha256": sha256(source.read_bytes()).hexdigest(),
        "continuous_subscription_from_open": False,
        "both_symbols_two_sided": 1,
        "boundary_connection_states": {"subscribed": 1, "no_active_subscription": 1},
    }
    latest = tmp_path / "latest.json"
    write_report(latest, current, available, include_quote_connections=True)
    assert (
        name
        not in receipts.verify_saved_report(previous, tmp_path, available)["verified_sections"][
            session.isoformat()
        ]
    )
    assert (
        name
        in receipts.verify_saved_report(latest, tmp_path, available)["verified_sections"][
            session.isoformat()
        ]
    )

    wrong = {**data, "manifest_sha256": "a" * 64}
    source.write_text(json.dumps(wrong))
    with pytest.raises(ValueError, match="does not reproduce.*c2_iex_quote_connections"):
        receipts.verify_saved_report(latest, tmp_path, available)


def test_opening_context_distinguishes_pending_missing_and_unscheduled(tmp_path):
    session = receipts.SESSIONS[0]
    cutoff = datetime(2026, 12, 7, 15, tzinfo=UTC)
    pending = receipts.session_status(tmp_path, session, cutoff - timedelta(microseconds=1))
    at_cutoff = receipts.session_status(tmp_path, session, cutoff)
    sources = ("cboe_vix9d_vix", "treasury_curve", "nyfed_sofr_effr")
    assert pending["opening_context"]["cutoff_at_utc"] == cutoff.isoformat()
    assert [pending["opening_context"][name]["status"] for name in sources] == ["pending"] * 3
    assert [at_cutoff["opening_context"][name]["status"] for name in sources] == [
        "missing_at_cutoff"
    ] * 3

    extended = receipts.session_status(tmp_path, receipts.EXTENDED_SESSION, cutoff)[
        "opening_context"
    ]
    assert extended["cutoff_at_utc"] == "2026-12-11T15:00:00+00:00"
    assert extended["nyfed_sofr_effr"] == {"status": "not_scheduled"}


def test_joint_opening_keeps_older_report_scope_and_requires_all_four_cutoff_clocks(
    tmp_path, monkeypatch
):
    context = context_receipts
    session = context.funding.JOINT.session
    cutoff = context.funding.JOINT.cutoff
    original_check = context.JOINT_SCHEDULE_START - timedelta(microseconds=1)
    original = context.opening_context_status(tmp_path, session, original_check)
    assert original["nyfed_sofr_effr"] == {"status": "not_scheduled"}
    assert "joint_cutoff_coverage" not in original
    pending = context.opening_context_status(tmp_path, session, context.JOINT_SCHEDULE_START)
    assert pending["nyfed_sofr_effr"]["status"] == "pending"
    assert pending["joint_cutoff_coverage"]["status"] == "pending"

    evidence = {"opening_session_et": session.isoformat(), "opening_cutoff_utc": cutoff.isoformat()}
    earlier = (cutoff - timedelta(minutes=8)).isoformat()
    monkeypatch.setattr(
        context.cboe,
        "audit",
        lambda *_: {**evidence, "pair_available_by_cutoff": True, "pair_available_at_utc": earlier},
    )
    monkeypatch.setattr(
        context.treasury,
        "audit",
        lambda *_: {
            **evidence,
            "expected_pair_visible_by_cutoff": True,
            "first_verified_pair_at_utc": earlier,
        },
    )
    monkeypatch.setattr(
        context.nfci,
        "audit",
        lambda *_: {
            **evidence,
            "sources": {
                "chicago_fed": {
                    "expected_week_visible_by_cutoff": True,
                    "first_expected_week_at_utc": earlier,
                },
                "alfred": {
                    "expected_week_visible_by_cutoff": False,
                    "first_expected_week_at_utc": None,
                },
            },
        },
    )
    funding_clock = cutoff

    def funding_audit(folder, checked_at, pilot):
        assert folder == tmp_path / pilot.archive
        assert pilot == context.funding.JOINT
        assert checked_at >= funding_clock
        return {
            **evidence,
            "expected_pair_visible_by_cutoff": funding_clock <= cutoff,
            "expected_pair_available_at_utc": funding_clock.isoformat(),
            "first_late_pair_at_utc": funding_clock.isoformat(),
        }

    monkeypatch.setattr(context.funding, "audit", funding_audit)
    current = context.opening_context_status(tmp_path, session, cutoff)
    assert current["joint_cutoff_coverage"] == {
        "status": "verified_by_cutoff",
        "available_at_utc": cutoff.isoformat(),
        "sources_without_verified_cutoff_receipts": [],
    }
    funding_clock += timedelta(microseconds=1)
    late = context.opening_context_status(tmp_path, session, funding_clock)
    assert late["joint_cutoff_coverage"] == {
        "status": "incomplete_at_cutoff",
        "available_at_utc": None,
        "sources_without_verified_cutoff_receipts": ["nyfed_sofr_effr"],
    }


def test_opening_context_keeps_verified_late_and_corrupt_sources_separate(tmp_path, monkeypatch):
    session = receipts.SESSIONS[0]
    cutoff = datetime(2026, 12, 7, 15, tzinfo=UTC)
    checked_at = cutoff + timedelta(minutes=45)
    evidence = {"opening_session_et": session.isoformat(), "opening_cutoff_utc": cutoff.isoformat()}
    late = cutoff + timedelta(minutes=8)

    monkeypatch.setattr(
        context_receipts.cboe,
        "audit",
        lambda *_: {
            **evidence,
            "pair_available_by_cutoff": True,
            "pair_available_at_utc": cutoff.isoformat(),
        },
    )
    monkeypatch.setattr(
        context_receipts.funding,
        "audit",
        lambda *_: {
            **evidence,
            "expected_pair_visible_by_cutoff": False,
            "first_late_pair_at_utc": late.isoformat(),
        },
    )
    folder = tmp_path / context_receipts.treasury.ARCHIVE / session.isoformat()
    folder.mkdir(parents=True)
    (folder / "manual.committed.json").write_text(
        json.dumps({"available_at_utc": cutoff.isoformat(), "responses_sha256": "invalid"})
    )
    (folder / "manual.responses.json").write_text("not the committed bytes")
    context = receipts.session_status(tmp_path, session, checked_at)["opening_context"]
    assert context["cboe_vix9d_vix"]["status"] == "verified_by_cutoff"
    assert context["cboe_vix9d_vix"]["pair_available_at_utc"] == cutoff.isoformat()
    assert context["nyfed_sofr_effr"]["status"] == "observed_late"
    assert context["nyfed_sofr_effr"]["pair_available_at_utc"] == late.isoformat()
    assert not context["nyfed_sofr_effr"]["evidence"]["expected_pair_visible_by_cutoff"]
    assert context["treasury_curve"]["status"] == "unverified"
    assert "archive checksum mismatch" in context["treasury_curve"]["reason"]


def test_opening_context_rejects_a_source_that_uses_the_wrong_cutoff_or_future_clock():
    session = receipts.SESSIONS[0]
    cutoff = datetime(2026, 12, 7, 15, tzinfo=UTC)
    expected = {"opening_session_et": session.isoformat(), "opening_cutoff_utc": cutoff.isoformat()}
    result = context_receipts.source_status(
        lambda: {**expected, "opening_cutoff_utc": (cutoff + timedelta(minutes=15)).isoformat()},
        session,
        cutoff,
        cutoff,
        ready_field="ready",
        timely_clock="time",
        late_clock="time",
    )
    assert result["status"] == "unverified"
    assert "different opening or cutoff" in result["reason"]

    result = context_receipts.source_status(
        lambda: {**expected, "ready": True, "time": cutoff.isoformat()},
        session,
        cutoff,
        cutoff - timedelta(microseconds=1),
        ready_field="ready",
        timely_clock="time",
        late_clock="time",
    )
    assert result["status"] == "unverified"
    assert "availability clock" in result["reason"]


def test_nfci_context_keeps_the_publisher_and_archive_status_separate(tmp_path, monkeypatch):
    pilot = context_receipts.nfci
    cutoff = pilot.CUTOFF
    checked = cutoff + timedelta(minutes=45)
    evidence = {
        "opening_session_et": pilot.OPENING.isoformat(),
        "opening_cutoff_utc": cutoff.isoformat(),
        "sources": {
            "chicago_fed": {
                "expected_week_visible_by_cutoff": False,
                "first_expected_week_at_utc": (cutoff + timedelta(minutes=14)).isoformat(),
            },
            "alfred": {
                "expected_week_visible_by_cutoff": True,
                "first_expected_week_at_utc": cutoff.isoformat(),
            },
        },
    }
    monkeypatch.setattr(pilot, "audit", lambda *_: evidence)
    result = receipts.session_status(tmp_path, pilot.OPENING, checked)["opening_context"]
    assert result["nfci_risk"]["status"] == "observed_late"
    assert result["nfci_risk"]["source_statuses"] == {
        "chicago_fed": "observed_late",
        "alfred": "verified_by_cutoff",
    }
    assert result["nfci_risk"]["evidence"] == evidence
    assert (
        "nfci_risk"
        not in receipts.session_status(tmp_path, receipts.SESSIONS[0], checked)["opening_context"]
    )


def test_retained_context_replays_its_saved_clock_and_rejects_changed_evidence(
    tmp_path, monkeypatch
):
    pilot = context_receipts.nfci
    cutoff = pilot.CUTOFF
    checked = cutoff - timedelta(minutes=8)
    available = checked + timedelta(microseconds=1)
    later = cutoff + timedelta(minutes=1)

    def replay(folder, as_of):
        assert folder == tmp_path / pilot.ARCHIVE
        at = cutoff.isoformat() if as_of >= cutoff else None
        return {
            "opening_session_et": pilot.OPENING.isoformat(),
            "opening_cutoff_utc": cutoff.isoformat(),
            "sources": {
                source: {
                    "expected_week_visible_by_cutoff": at is not None,
                    "first_expected_week_at_utc": at,
                }
                for source in pilot.SOURCES
            },
        }

    monkeypatch.setattr(pilot, "audit", replay)
    session = receipts.session_status(tmp_path, pilot.OPENING, checked)
    saved = {
        "scope": "scheduled_opening_research_input_receipts",
        "checked_at_utc": checked.isoformat(),
        "available_at_utc": available.isoformat(),
        "sessions": [session],
    }
    path = tmp_path / "receipt.json"
    path.write_text(json.dumps(saved))
    current = context_receipts.opening_context_status(tmp_path, pilot.OPENING, later)
    assert current["nfci_risk"]["status"] == "verified_by_cutoff"
    verified = context_receipts.verify_saved_context(path, tmp_path, later, receipts.SESSIONS)
    assert verified["receipt_sha256"] == sha256(path.read_bytes()).hexdigest()
    assert verified["verified_context_status"][pilot.OPENING.isoformat()]["nfci_risk"] == "pending"

    session["opening_context"]["nfci_risk"] = current["nfci_risk"]
    path.write_text(json.dumps(saved))
    with pytest.raises(ValueError, match="does not reproduce.*nfci_risk"):
        context_receipts.verify_saved_context(path, tmp_path, later, receipts.SESSIONS)


def test_retained_context_rejects_future_or_missing_publication_clock(tmp_path):
    now = datetime(2026, 12, 5, 12, tzinfo=UTC)
    path = tmp_path / "receipt.json"
    report = {
        "scope": "scheduled_opening_research_input_receipts",
        "checked_at_utc": now.isoformat(),
        "available_at_utc": (now + timedelta(microseconds=1)).isoformat(),
        "sessions": [],
    }
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="inconsistent local clocks"):
        context_receipts.verify_saved_context(path, tmp_path, now, receipts.SESSIONS)

    report.pop("available_at_utc")
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="with a publication clock"):
        context_receipts.verify_saved_context(path, tmp_path, now, receipts.SESSIONS)

    report["available_at_utc"] = now.isoformat()
    report["sessions"] = [{"session_date_et": receipts.SESSIONS[0].isoformat()}]
    path.write_text(json.dumps(report))
    with pytest.raises(ValueError, match="no candidate context"):
        context_receipts.verify_saved_context(path, tmp_path, now, receipts.SESSIONS)


def test_delayed_reference_replays_latest_visible_audit_and_reports_coverage(tmp_path, monkeypatch):
    session = receipts.SESSIONS[0]
    opened, _ = receipts.opening_bounds(session, minutes=receipts.MODEL_MINUTES)
    audited = opened + timedelta(minutes=35)
    available = audited + timedelta(seconds=2)
    later = available + timedelta(minutes=1)
    report = {
        "as_of_utc": audited.isoformat(),
        "stream_capture": {"status": "verified_capture"},
        "checkpoints": {
            str(minutes): {
                "status": "compared",
                "symbols": {
                    symbol: {
                        "trade_receipt_coverage": {"missing_minute_starts_utc": []},
                        "auction_trade_identity": {"status": "matched"},
                    }
                    for symbol in receipts.SYMBOLS
                },
            }
            for minutes in (5, 10)
        },
    }

    def replay(root, day, cutoff, *, with_closes):
        assert (root, day, cutoff) == (tmp_path, session, audited)
        assert not with_closes
        return report

    monkeypatch.setattr(receipts.auction, "audit_reference_clocks", replay)
    parent = tmp_path / receipts.auction.ARCHIVE / "reference-10m" / session.isoformat()
    parent.mkdir(parents=True)
    (parent / f"{later:{receipts.STAMP}}.json").write_text("invalid")
    retained = parent / f"{available:{receipts.STAMP}}.json"

    def save_report():
        retained.write_text(json.dumps({**report, "audit_available_at_utc": available.isoformat()}))

    save_report()
    assert receipts.delayed_reference(tmp_path, session, audited)["status"] == "not_observed"
    assert receipts.delayed_reference(tmp_path, session, available)["status"] == "verified"
    xlf = report["checkpoints"]["10"]["symbols"]["XLF"]["trade_receipt_coverage"]
    xlf["missing_minute_starts_utc"].append(opened.isoformat())
    save_report()
    result = receipts.delayed_reference(tmp_path, session, available)
    assert result["status"] == "incomplete"
    assert result["checkpoints"]["10"]["symbols"]["XLF"]["missing_minute_starts_utc"] == [
        opened.isoformat()
    ]
    row = receipts.session_status(tmp_path, session, later)
    assert row["c1_delayed_sip_reference"]["status"] == "unverified"


def test_history_waits_for_pages_and_retains_verified_differences(tmp_path, monkeypatch):
    session = receipts.EXTENDED_SESSION
    minutes = receipts.RESEARCH_MINUTES
    opened, deadline = receipts.opening_bounds(session, minutes=minutes)
    combined_check = opened + timedelta(minutes=83)
    last_page = combined_check + timedelta(seconds=1)
    available = last_page + timedelta(microseconds=1)
    attempt = tmp_path / "iex-test"
    attempt.mkdir()
    monkeypatch.setattr(receipts, "opening_capture", lambda *_: (attempt, b"manifest", None))
    original = {
        "status": "verified",
        "verification_sha256": "verified-digest",
        "verification_available_at_utc": (opened + timedelta(minutes=48)).isoformat(),
    }
    monkeypatch.setattr(receipts, "iex_opening", lambda *_, **__: original)
    body_time = last_page - timedelta(milliseconds=15)
    report = {
        "stream_verification_sha256": original["verification_sha256"],
        "historical_receipts": {
            symbol: {
                "page_receipts_utc": [last_page.isoformat()],
                "http_body_receipts_utc": [body_time.isoformat()],
            }
            for symbol in receipts.SYMBOLS
        },
        "cutoffs": [
            {
                "symbols": {
                    "XLF": {"status": "same_event_and_book"},
                    "SPY": {"status": "historical_newer_received_after_boundary"},
                }
            }
        ],
    }
    retained = attempt / "quote-history-reconciliation.json"
    scheduled = receipts.session_status(tmp_path, session, combined_check)
    saved = tmp_path / "scheduled.json"
    saved.write_text(
        json.dumps(
            {
                "scope": "scheduled_opening_research_input_receipts",
                "checked_at_utc": combined_check.isoformat(),
                "available_at_utc": (combined_check + timedelta(microseconds=1)).isoformat(),
                "sessions": [scheduled],
            }
        )
    )
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(retained, report)

    def replay(*args, preflight):
        assert args == (attempt, session, opened, deadline, minutes, None)
        assert not preflight
        return report

    def check(cutoff):
        return receipts.iex_history(tmp_path, session, cutoff, opened, deadline, original, minutes)

    monkeypatch.setattr(
        receipts.quote_history, "compare", lambda *_a, **_k: pytest.fail("Future history was read")
    )
    assert check(last_page)["status"] == "not_observed"
    monkeypatch.setattr(receipts.quote_history, "compare", replay)
    completed = check(available)
    assert completed["last_historical_http_body_received_at_utc"] == body_time.isoformat()
    assert completed["boundary_status_counts"] == {
        "same_event_and_book": 1,
        "historical_newer_received_after_boundary": 1,
    }
    assert scheduled["c2_iex_historical_quotes"]["status"] == "not_observed"
    assert receipts.verify_saved_report(saved, tmp_path, available)["verified_sections"]

    original["verification_available_at_utc"] = (available + timedelta(microseconds=1)).isoformat()
    with pytest.raises(ValueError, match="precedes.*verification"):
        check(available + timedelta(microseconds=1))


def test_scheduled_history_requires_a_visible_verification_before_reading_history(
    tmp_path, monkeypatch
):
    session = receipts.EXTENDED_SESSION
    minutes = receipts.RESEARCH_MINUTES
    opened, deadline = receipts.opening_bounds(session, minutes=minutes)
    checked = opened + timedelta(minutes=76)
    verification = tmp_path / "verification.json"
    verification.write_text("{}")
    compare = receipts.quote_history
    monkeypatch.setattr(
        compare,
        "verified_quote_capture",
        lambda *_a, **_k: pytest.fail("Unpublished input was read"),
    )
    with pytest.raises(ValueError, match="verification publication is unavailable"):
        compare.compare(
            tmp_path,
            session,
            opened,
            deadline,
            minutes,
            None,
            preflight=False,
            verification_as_of=checked,
        )


def test_http_body_receipt_does_not_expose_history_before_page_handoff(tmp_path):
    history = receipts.quote_history
    session = datetime(2026, 12, 4, tzinfo=UTC).date()
    opened, finished = receipts.opening_bounds(session, minutes=receipts.MODEL_MINUTES)
    start = history.pd.Timestamp(opened)
    end = start + timedelta(minutes=receipts.MODEL_MINUTES)
    landed = history.pd.Timestamp(finished + timedelta(seconds=1))
    handoff = landed + timedelta(seconds=60)
    source = tmp_path / "XLF.json"

    class FixtureHistory:
        def pages(self, kind, request):
            assert kind == "quotes" and request == history.quote_request("XLF", start, end)
            payload = {"quotes": {"XLF": []}, "next_page_token": None}
            yield ReceiptPage(
                json.dumps(payload).encode(),
                payload,
                request,
                handoff.isoformat(),
                landed.isoformat(),
            )

    assert (
        history.history_rows(
            source, "XLF", start, end, finished, FixtureHistory(), available_by=landed
        )
        is None
    )
    rows, evidence = history.history_rows(
        source, "XLF", start, end, finished, None, available_by=handoff
    )
    assert rows == []
    assert evidence["page_receipts_utc"] == [handoff.isoformat()]
    assert evidence["http_body_receipts_utc"] == [landed.isoformat()]

    archive = json.loads(source.read_bytes())
    archive["pages"][0]["response_received_at_utc"] = (
        handoff + timedelta(microseconds=1)
    ).isoformat()
    source.write_text(json.dumps(archive))
    with pytest.raises(ValueError, match="disagrees with its page handoff"):
        history.history_rows(source, "XLF", start, end, finished, None)


def test_december_11_uses_extended_archives_and_actual_job_clocks(tmp_path):
    session = receipts.EXTENDED_SESSION
    opened, _ = receipts.opening_bounds(session, minutes=receipts.RESEARCH_MINUTES)
    result = receipts.session_status(tmp_path, session, opened + timedelta(minutes=36))
    expected = {
        "c1_delayed_sip_reference": (35, "not_observed"),
        "c1_delayed_sip_candles": (37, "pending"),
        "c1_delayed_sip_historical_bars": (39, "pending"),
        "c2_iex_opening_quotes": (48, "pending"),
        "c2_iex_historical_quotes": (76, "pending"),
    }
    for name, (offset, status) in expected.items():
        row = result[name]
        assert row["scheduled_at_utc"] == (opened + timedelta(minutes=offset)).isoformat()
        assert row["status"] == status

    old_iex = receipts.opening_archive(tmp_path, session, receipts.MODEL_MINUTES) / "iex-legacy"
    old_iex.mkdir(parents=True)
    (old_iex / "manifest.json").write_text("invalid")
    status = receipts.session_status(tmp_path, session, opened + timedelta(minutes=76))
    assert status["c2_iex_opening_quotes"]["status"] == "not_observed"
    assert status["c1_delayed_sip_candles"]["status"] == "not_observed"
    assert status["c1_delayed_sip_historical_bars"]["status"] == "not_observed"


@pytest.mark.parametrize(
    ("case", "legacy"),
    [("on_time", True), ("on_time", False), ("late_decision", False), ("late_audit", False)],
)
def test_h1_rollup_replays_only_visible_reconciliation_and_preserves_deadline_failure(
    tmp_path, monkeypatch, capsys, case, legacy
):
    session = receipts.EXTENDED_SESSION
    opened, _ = receipts.opening_bounds(session, minutes=receipts.RESEARCH_MINUTES)
    due = opened + receipts.H1_RECONCILIATION_OFFSET
    final_check = opened + timedelta(minutes=83)
    audit_at = due + (timedelta(minutes=1) if case == "late_audit" else timedelta(seconds=2))
    available = audit_at + timedelta(seconds=3)
    tick = timedelta(microseconds=1)
    late = case == "late_decision"
    stored = {
        "scope": (
            receipts.h1_shadow.H1_LEGACY_AUDIT_SCOPE
            if legacy
            else receipts.h1_shadow.H1_AUDIT_SCOPE
        ),
        "session_date_et": session.isoformat(),
        "as_of_utc": audit_at.isoformat(),
        "status": "requires_review" if late else "reproduced",
        "capture": {"status": "verified", "archive_verification": "verified"},
        "decision": {
            "status": "reproduced",
            "deadline_status": "publication_confirmed_late" if late else "on_time",
            "no_trade_reason": "opening_bars_unavailable",
        },
    }
    if not legacy:
        stored["handoff"] = {"status": "checkpoint_available"}
    root = tmp_path.resolve()
    directory = root / receipts.h1_shadow.H1_ENTRY.archive / session.isoformat() / "reconciliation"
    audit = directory / f"{audit_at:{receipts.STAMP}}.json"
    monkeypatch.setattr(publication, "now_utc", lambda: available)
    publication.publish_timed_report(audit, stored)

    def read(check):
        return receipts.session_status(root, session, check, include_h1_reconciliation=True)[
            receipts.H1_SECTION
        ]

    monkeypatch.setattr(
        receipts.h1_shadow,
        "reconcile_h1",
        lambda *_, **__: pytest.fail("Future audit was replayed"),
    )
    assert read(due - tick) == {"scheduled_at_utc": due.isoformat(), "status": "pending"}
    assert read(available - tick)["status"] == "not_observed"

    def replay(replay_root, replay_session, as_of, *, legacy):
        assert (replay_root, replay_session, as_of) == (root, session, audit_at)
        assert legacy == (stored["scope"] == receipts.h1_shadow.H1_LEGACY_AUDIT_SCOPE)
        return stored

    monkeypatch.setattr(receipts.h1_shadow, "reconcile_h1", replay)
    result = read(available)
    assert result["status"] == ("reproduced" if case == "on_time" else "requires_review")
    assert (
        result["archive_verification"] == "verified" and result["decision_status"] == "reproduced"
    )
    assert result["deadline_status"] == stored["decision"]["deadline_status"]
    assert result["source_audit_sha256"] == sha256(audit.read_bytes()).hexdigest()
    if legacy:
        assert "handoff" not in result
    else:
        assert result["handoff"] == stored["handoff"]
    if case == "late_audit":
        assert result["reason"] == "reconciliation_started_after_scheduled_minute"

    class Clock(datetime):
        @classmethod
        def now(cls, _):
            return final_check

    monkeypatch.setattr(receipts, "datetime", Clock)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "status",
            "--session",
            str(session),
            "--root",
            str(root),
            "--retain",
            "--include-h1-reconciliation",
        ],
    )
    assert receipts.main() == (0 if case == "on_time" else 3)
    saved = json.loads(capsys.readouterr().out)
    path = root / receipts.STATUS_ARCHIVE / f"{final_check:{receipts.STAMP}}.json"
    assert json.loads(path.read_bytes()) == saved
    assert receipts.verify_saved_report(path, root, final_check)["include_h1_reconciliation"]

    # A new checksum alone cannot make edited reconciliation status authoritative.
    audit.write_text(json.dumps({**stored, "status": "reproduced" if late else "requires_review"}))
    marker = publication.marker_for(audit)
    data = json.loads(marker.read_bytes())
    marker.write_text(json.dumps({**data, "report_sha256": sha256(audit.read_bytes()).hexdigest()}))
    invalid = read(final_check)
    assert invalid["status"] == "unverified"
    assert "disagrees with its archived evidence" in invalid["reason"]


def test_opening_reference_coverage_uses_receive_and_committed_clocks_independently():
    session, minutes = receipts.EXTENDED_SESSION, receipts.RESEARCH_MINUTES
    opening, _ = receipts.opening_bounds(session, minutes=minutes)
    tick = timedelta(microseconds=1)
    observations, commits = [], []
    for offset in range(minutes):
        start = opening + offset * probe.MINUTE
        end = start + probe.MINUTE
        for symbol in receipts.SYMBOLS:
            row = {
                "T": "b",
                "S": symbol,
                "t": start.isoformat(),
                "o": 1,
                "h": 1,
                "l": 1,
                "c": 1,
                "v": 1,
            }
            received = end + tick if offset == 31 and symbol == "SPY" else end
            committed = received + tick if offset in (30, 34) and symbol == "XLF" else received
            ((_, observation),) = probe.opening_bar_events(
                json.dumps([row]), [row], received, opening, session, minutes=minutes
            )
            observations.append(observation)
            commits.append(
                {
                    "frame_sha256": observation.vendor_response_hash,
                    "received_at_utc": received.isoformat(),
                    "committed_at_utc": committed.isoformat(),
                }
            )

    verified = {"blockers": [], "frame_commit_receipts": commits}
    result = receipts.opening_reference_receipts(
        verified, observations, opening, minutes, missing_bars_only=False
    )
    assert result["frame_commit_evidence"] == "verified"
    assert (
        result["at_local_receipt"]["paired"]["31"]["max_complete_trailing_lookback_minutes"] == 29
    )
    assert not result["at_disk_commit"]["paired"]["31"]["opening_range_and_test_pair_complete"]
    assert result["at_disk_commit"]["paired"]["31"]["max_complete_trailing_lookback_minutes"] == 0
    assert result["at_disk_commit"]["XLF"]["32"]["max_complete_trailing_lookback_minutes"] == 30
    assert result["at_local_receipt"]["paired"]["32"]["max_complete_trailing_lookback_minutes"] == 0
    assert result["at_disk_commit"]["paired"]["33"]["max_complete_trailing_lookback_minutes"] == 31
    assert result["at_disk_commit"]["paired"]["45"]["opening_range_and_test_pair_complete"]
    assert "h2_xlf_inputs" not in result
    assert "h1_xlf_inputs" not in result

    _, h1_deadline = receipts.opening_bounds(session, minutes=probe.H1_ENTRY_MINUTES)
    with_wick = receipts.opening_reference_receipts(
        verified,
        observations,
        opening,
        minutes,
        missing_bars_only=False,
        include_wick_inputs=True,
        h1_observer_deadline=h1_deadline,
    )
    h1 = with_wick["h1_xlf_inputs"]
    first = opening + 31 * receipts.MINUTE
    assert list(h1["at_local_receipt"]) == [str(offset) for offset in range(31, 46)]
    assert h1["at_local_receipt"]["31"]["inputs_available_at_cutoff"]
    assert h1["at_disk_commit"]["31"] == {
        "cutoff_utc": first.isoformat(),
        "crossing_pair_minute_starts_utc": [
            (first - 2 * receipts.MINUTE).isoformat(),
            (first - receipts.MINUTE).isoformat(),
        ],
        "required_minutes": 31,
        "unrecorded_minutes": [],
        "minutes_available_after_cutoff": [(first - receipts.MINUTE).isoformat()],
        "inputs_available_at_cutoff": False,
        "first_complete_inputs_at_utc": (first + tick).isoformat(),
        "observer_deadline_utc": h1_deadline.isoformat(),
        "inputs_complete_by_observer_deadline": True,
    }
    assert h1["at_local_receipt"]["32"]["inputs_available_at_cutoff"]
    assert "observer_deadline_utc" not in h1["at_local_receipt"]["32"]
    assert h1["at_local_receipt"]["32"]["required_minutes"] == 32
    wick = with_wick["h2_xlf_inputs"]
    assert list(wick["at_local_receipt"]) == ["35", "40", "45"]
    assert wick["at_local_receipt"]["35"]["status"] == "inputs_available_at_cutoff"
    assert wick["at_disk_commit"]["35"] == {
        "cutoff_utc": (opening + 35 * receipts.MINUTE).isoformat(),
        "status": "history_incomplete_at_cutoff",
        "required_minutes": 35,
        "unrecorded_minutes": [],
        "minutes_available_after_cutoff": [(opening + 34 * receipts.MINUTE).isoformat()],
        "final_minute_positive_volume_at_cutoff": None,
        "first_complete_history_at_utc": (opening + 35 * receipts.MINUTE + tick).isoformat(),
    }
    assert wick["at_disk_commit"]["40"]["status"] == "inputs_available_at_cutoff"
    assert wick["at_disk_commit"]["45"]["status"] == "inputs_available_at_cutoff"

    missing_minute = opening + 41 * receipts.MINUTE
    trimmed = [
        item for item in observations if (item.symbol, item.event_time) != ("XLF", missing_minute)
    ]
    gap_report = receipts.opening_reference_receipts(
        verified,
        trimmed,
        opening,
        minutes,
        missing_bars_only=True,
        include_wick_inputs=True,
        h1_observer_deadline=h1_deadline,
    )
    with_gap = gap_report["h2_xlf_inputs"]["at_disk_commit"]["45"]
    assert with_gap["unrecorded_minutes"] == [missing_minute.isoformat()]
    assert not with_gap["minutes_available_after_cutoff"]
    assert with_gap["first_complete_history_at_utc"] is None
    h1_gap = gap_report["h1_xlf_inputs"]["at_disk_commit"]
    assert h1_gap["43"]["unrecorded_minutes"] == [missing_minute.isoformat()]
    assert h1_gap["43"]["first_complete_inputs_at_utc"] is None
    assert h1_gap["44"]["inputs_available_at_cutoff"]
    assert h1_gap["45"]["inputs_available_at_cutoff"]

    removed = receipts.opening_reference_receipts(
        {**verified, "frame_commit_receipts": commits[1:]},
        observations,
        opening,
        minutes,
        missing_bars_only=False,
    )
    assert removed == {"status": "unverified", "reason": "missing_initial_bar_commit"}
    interrupted = receipts.opening_reference_receipts(
        {**verified, "blockers": ["capture_incomplete_or_interrupted"]},
        observations,
        opening,
        minutes,
        missing_bars_only=False,
    )
    assert interrupted == {
        "status": "unverified",
        "capture_blockers": ["capture_incomplete_or_interrupted"],
    }


def test_wick_input_clock_requires_positive_volume_on_the_current_minute_only():
    opening, _ = receipts.opening_bounds(receipts.EXTENDED_SESSION, minutes=45)
    expected = [opening + offset * receipts.MINUTE for offset in range(45)]
    available = {minute: minute + receipts.MINUTE for minute in expected}
    positive = set(expected).difference((expected[5], expected[39]))
    windows = receipts.wick_input_windows(expected, available, positive)
    assert windows["35"]["status"] == "inputs_available_at_cutoff"
    assert windows["40"]["status"] == "final_minute_lacks_positive_volume"
    assert windows["40"]["final_minute_positive_volume_at_cutoff"] is False
    assert windows["45"]["status"] == "inputs_available_at_cutoff"


def test_h1_first_window_distinguishes_the_nominal_cutoff_and_observer_deadline():
    opening, deadline = receipts.opening_bounds(
        receipts.EXTENDED_SESSION, minutes=probe.H1_ENTRY_MINUTES
    )
    expected = [opening + offset * receipts.MINUTE for offset in range(probe.H1_ENTRY_MINUTES)]
    available = {minute: minute + receipts.MINUTE for minute in expected}
    available[expected[-1]] = deadline
    row = receipts.h1_input_windows(expected, available, deadline)["31"]
    assert not row["inputs_available_at_cutoff"]
    assert row["inputs_complete_by_observer_deadline"]
    available[expected[-1]] += timedelta(microseconds=1)
    row = receipts.h1_input_windows(expected, available, deadline)["31"]
    assert not row["inputs_complete_by_observer_deadline"]
    assert row["first_complete_inputs_at_utc"] == available[expected[-1]].isoformat()


def test_late_candles_bind_to_the_reference_capture_without_reclassifying_original_close(
    tmp_path, monkeypatch
):
    session = receipts.EXTENDED_SESSION
    opened, _ = receipts.opening_bounds(session, minutes=receipts.RESEARCH_MINUTES)
    checked_at = opened + timedelta(minutes=37)
    manifest_sha256 = "fixture-source"
    monkeypatch.setattr(
        receipts.auction, "visible_stream_attempt", lambda *_: (tmp_path, manifest_sha256)
    )
    result = {
        "manifest_sha256": manifest_sha256,
        "capture_finished_at_utc": (checked_at - timedelta(minutes=1)).isoformat(),
        "windows": [
            {
                "cutoffs": {
                    "scheduled_close": {
                        "symbols": {"SPY": {"status": "unavailable"}, "XLF": {"status": "ready"}}
                    },
                    "capture_deadline": {
                        "symbols": {symbol: {"status": "ready"} for symbol in receipts.SYMBOLS}
                    },
                }
            },
        ],
    }
    monkeypatch.setattr(publication, "now_utc", lambda: checked_at)
    publication.publish_timed_report(tmp_path / "candle-replay.json", result)
    monkeypatch.setattr(receipts.candle_replay, "replay_attempt", lambda *_a, **_k: result)
    reference = {"status": "incomplete", "capture_manifest_sha256": manifest_sha256}
    row = receipts.delayed_candles(tmp_path, session, checked_at, reference)
    assert row["status"] == "late"
    assert (
        row["windows"][0]["cutoffs"]["scheduled_close"]["symbols"]["SPY"]["status"] == "unavailable"
    )
    with pytest.raises(ValueError, match="identify different captures"):
        receipts.delayed_candles(
            tmp_path, session, checked_at, {"capture_manifest_sha256": "another"}
        )


def test_delayed_sip_history_stays_hidden_until_its_last_page_and_binds_capture(
    tmp_path, monkeypatch
):
    session = receipts.EXTENDED_SESSION
    opened, _ = receipts.opening_bounds(session, minutes=receipts.RESEARCH_MINUTES)
    arrived = opened + timedelta(minutes=39, seconds=1)
    body_received = arrived - timedelta(seconds=1)
    monkeypatch.setattr(receipts.auction, "visible_stream_attempt", lambda *_: (tmp_path, "one"))
    result = {
        "manifest_sha256": "one",
        "capture_finished_at_utc": (arrived - timedelta(minutes=2)).isoformat(),
        "archive": {
            "page_receipts_utc": [arrived.isoformat()],
            "http_body_receipts_utc": [body_received.isoformat()],
        },
        "symbols": {
            "SPY": {
                "expected_minutes": 10,
                "coverage": {"exact_pairs": 10, "unique_stream_after_cutoff": 10},
            }
        },
    }
    retained = tmp_path / "sip-bar-comparison.json"
    monkeypatch.setattr(publication, "now_utc", lambda: arrived)
    publication.publish_timed_report(retained, result)
    monkeypatch.setattr(
        receipts.bar_history,
        "audit",
        lambda *_a, **_k: pytest.fail("Future SIP history was replayed"),
    )
    reference = {"capture_manifest_sha256": "one"}
    candles = {"status": "late", "manifest_sha256": "one"}
    assert (
        receipts.delayed_history(
            tmp_path, session, arrived - timedelta(microseconds=1), reference, candles
        )["status"]
        == "not_observed"
    )

    def replay(attempt, client, *, preflight, session):
        assert attempt == tmp_path and client is None and not preflight
        assert session == receipts.EXTENDED_SESSION
        return result

    monkeypatch.setattr(receipts.bar_history, "audit", replay)
    row = receipts.delayed_history(tmp_path, session, arrived, reference, candles)
    assert row["status"] == "verified"
    assert row["last_historical_http_body_received_at_utc"] == body_received.isoformat()
    assert row["last_historical_page_received_at_utc"] == arrived.isoformat()
    assert row["symbols"]["SPY"]["coverage"]["unique_stream_after_cutoff"] == 10
    with pytest.raises(ValueError, match="different captures"):
        receipts.delayed_history(tmp_path, session, arrived, reference, {"manifest_sha256": "two"})
    retained.write_text(json.dumps({**result, "unexpected": True}))
    with pytest.raises(ValueError, match="publication report checksum mismatch"):
        receipts.delayed_history(tmp_path, session, arrived, reference, candles)
