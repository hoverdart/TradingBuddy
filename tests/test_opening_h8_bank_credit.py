import base64
import json
import sys
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from hashlib import sha256
from pathlib import Path

import pytest

from tradingbuddy.data.calendar import schedule

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import audit_opening_h8_alfred as alfred  # noqa: E402
import audit_opening_h8_bank_credit as audit  # noqa: E402
import check_opening_h8_bank_credit as prospective  # noqa: E402
import opening_context_receipts as context  # noqa: E402


def release_html():
    weeks = ("Dec 11", "Dec 18", "Dec 25", "Jan 01")
    headings = "".join(
        f'<th headers="h8t2a10" id="week{number}">{week}</th>' for number, week in enumerate(weeks)
    )

    def row(number, label, values):
        cells = "".join(
            f'<td headers="h8t2a10 week{index}">{value}</td>' for index, value in enumerate(values)
        )
        return f'<tr><th id="h8t2r{number}b">{label}</th><td>100.0</td>{cells}</tr>'

    loans = row(10, "Commercial and industrial loans", ("2,790.1", "2,791.2", "2,792.3", "2,793.4"))
    deposits = row(34, "Deposits", ("17,790.1", "17,791.2", "17,792.3", "17,793.4"))
    title = "Table 2. Assets and Liabilities of Commercial Banks in the United States"
    return f"""
    <div class="dates">Release Date: January 10, 2025</div>
    <div class="data-table">
      <span class="tableunit">Seasonally adjusted, billions of dollars.</span>
      <table id="h8t2" title="{title}">
        <thead><tr>{headings}</tr></thead>
        <tbody>{loans}{deposits}</tbody>
      </table>
    </div>
    """


def test_table_binds_weekly_rows_across_new_year_without_using_monthly_values():
    weeks = audit.board_weeks(release_html(), date(2025, 1, 10))
    assert tuple(weeks) == (
        date(2024, 12, 11),
        date(2024, 12, 18),
        date(2024, 12, 25),
        date(2025, 1, 1),
    )
    assert weeks[date(2025, 1, 1)] == {
        "commercial_and_industrial_loans": Decimal("2793.4"),
        "deposits": Decimal("17793.4"),
    }
    with pytest.raises(ValueError, match="units"):
        audit.board_weeks(release_html().replace("billions", "millions"), date(2025, 1, 10))
    with pytest.raises(ValueError, match="Wednesday columns"):
        audit.board_weeks(release_html().replace("Dec 25", "Dec 24"), date(2025, 1, 10))


def test_openings_exclude_same_day_editions_and_revisions_use_the_prior_first_print():
    first, next_release = date(2025, 1, 3), date(2025, 1, 10)
    earlier_week = date(2024, 12, 25)
    original = {
        "commercial_and_industrial_loans": Decimal("2792.3"),
        "deposits": Decimal("17792.1"),
    }
    editions = {
        first: ({earlier_week: original}, "first-edition"),
        next_release: (audit.board_weeks(release_html(), next_release), "next-edition"),
    }
    evidence = audit.release_evidence(editions)
    assert evidence[next_release]["previous_week_first_release_et"] == first.isoformat()
    assert evidence[next_release]["revised_legs_since_previous_week_first_release"] == ["deposits"]
    coverage = audit.opening_coverage(
        schedule("2025-01-10", "2025-01-13"),
        {"start": "2025-01-10", "end": "2025-01-13"},
        tuple(editions),
        evidence,
    )
    assert coverage["openings"]["2025-01-10"]["board_release_date_et"] == first.isoformat()
    assert coverage["openings"]["2025-01-13"]["board_release_date_et"] == next_release.isoformat()
    assert coverage["summary"]["same_day_releases_excluded_at_full_sessions"] == 1


def save_receipt(root, available):
    session = prospective.SESSIONS[0]
    folder = root / prospective.PROSPECTIVE
    folder.mkdir(parents=True)
    requested = datetime(2026, 12, 5, 12, 35, tzinfo=UTC)
    received = requested + timedelta(seconds=1)
    body = (
        release_html()
        .replace("January 10, 2025", "December 4, 2026")
        .replace("Dec 11", "Nov 04")
        .replace("Dec 18", "Nov 11")
        .replace("Dec 25", "Nov 18")
        .replace("Jan 01", "Nov 25")
        .encode()
    )
    response = {
        "url": prospective.release_url(prospective.RELEASE),
        "requested_at_utc": requested.isoformat(),
        "received_at_utc": received.isoformat(),
        "http_status": 200,
        "error": None,
        "body_sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }
    transport = folder / f"board-{received:{prospective.STAMP}}.json"
    payload = json.dumps(response).encode()
    marker = folder / f"check-{available:{prospective.STAMP}}.json"
    marker.write_text(
        json.dumps(
            {
                "scope": "h8_weekly_loan_and_deposit_input_coverage",
                "session_date_et": session.isoformat(),
                "cutoff_utc": prospective.cutoff_for(session).isoformat(),
                "board_release_date_et": prospective.RELEASE.isoformat(),
                "download_received_at_utc": received.isoformat(),
                "parsed_available_at_utc": available.isoformat(),
                "reference_wednesday": "2026-11-25",
                "previous_wednesday": "2026-11-18",
                "verified_legs": ["commercial_and_industrial_loans", "deposits"],
                "response_sha256": sha256(payload).hexdigest(),
            }
        )
    )
    return transport, payload


def test_h8_receipt_becomes_visible_only_after_its_own_verification(tmp_path):
    first, *_, last = prospective.SESSIONS
    exact = prospective.cutoff_for(first)
    transport, payload = save_receipt(tmp_path, exact)
    earlier = exact - timedelta(microseconds=1)
    original = context.opening_context_status(tmp_path, first, context.H8_SCHEDULE_START)
    assert original["h8_bank_credit"]["status"] == "pending"
    assert prospective.audit(tmp_path, first, earlier)["first_verified_receipt"] is None

    transport.write_bytes(payload)
    before_scope = context.H8_SCHEDULE_START - timedelta(microseconds=1)
    assert "h8_bank_credit" not in context.opening_context_status(tmp_path, first, before_scope)
    assert context.opening_context_status(tmp_path, first, context.H8_SCHEDULE_START) == original
    first_view = context.opening_context_status(tmp_path, first, exact)["h8_bank_credit"]
    last_view = context.opening_context_status(tmp_path, last, exact)["h8_bank_credit"]
    assert first_view["status"] == last_view["status"] == "verified_by_cutoff"
    assert first_view["pair_available_at_utc"] == exact.isoformat()
    first_evidence, last_evidence = first_view["evidence"], last_view["evidence"]
    assert first_evidence["opening_cutoff_utc"] != last_evidence["opening_cutoff_utc"]
    assert first_evidence["first_verified_receipt"] == last_evidence["first_verified_receipt"]

    transport.write_bytes(payload + b" ")
    corrupted = context.opening_context_status(tmp_path, first, exact)["h8_bank_credit"]
    assert corrupted["status"] == "unverified"


def test_one_microsecond_late_is_excluded_from_only_the_elapsed_opening(tmp_path):
    first, second, *_ = prospective.SESSIONS
    cutoff = prospective.cutoff_for(first)
    available = cutoff + timedelta(microseconds=1)
    transport, payload = save_receipt(tmp_path, available)
    transport.write_bytes(payload)

    def status(session, checked_at):
        return context.opening_context_status(tmp_path, session, checked_at)["h8_bank_credit"][
            "status"
        ]

    assert status(first, cutoff) == "missing_at_cutoff"
    assert status(first, available) == "observed_late"
    assert status(second, available) == "verified_by_cutoff"


def test_alfred_vintage_requires_all_four_levels_at_board_precision():
    vintage = date(2025, 1, 10)
    weeks = audit.board_weeks(release_html(), vintage)
    latest, previous = date(2025, 1, 1), date(2024, 12, 25)
    histories = {
        "TOTCI": {vintage: {latest: Decimal("2793350"), previous: Decimal("2792331")}},
        "DPSACBW027SBOG": {
            vintage: {latest: Decimal("17793.4001"), previous: Decimal("17792.2853")},
        },
    }
    units = {
        "TOTCI": [(vintage, vintage, "Millions of U.S. Dollars")],
        "DPSACBW027SBOG": [(vintage, vintage, "Billions of U.S. Dollars")],
    }
    assert alfred.compare_vintage(weeks, vintage, histories, units)["status"] == "matches"

    del histories["TOTCI"][vintage][previous]
    assert alfred.compare_vintage(weeks, vintage, histories, units)["status"] == "missing"

    histories["DPSACBW027SBOG"][vintage][previous] = Decimal("17792.34999")
    assert alfred.compare_vintage(weeks, vintage, histories, units)["status"] == "missing"
    histories["DPSACBW027SBOG"][vintage][previous] = Decimal("17792.3500")
    difference = alfred.compare_vintage(weeks, vintage, histories, units)
    assert difference["status"] == "differs"
    assert difference["levels"]["commercial_and_industrial_loans"]["previous"] == "missing"
    assert difference["levels"]["deposits"]["previous"] == "differs"
