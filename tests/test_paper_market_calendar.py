import base64
import json
import sys
from datetime import UTC, date, datetime
from hashlib import sha256
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_paper_market_calendar as market_calendar  # noqa: E402

MARKET = {"mic": "XNYS"}
REQUESTED = datetime(2026, 12, 4, 11, 15, 15, tzinfo=UTC)
RECEIVED = REQUESTED.replace(microsecond=200_000)
AFTER_HOLIDAY_OPEN = "2026-12-28T14:30:00+00:00"
AFTER_HOLIDAY_CLOSE = "2026-12-28T21:00:00+00:00"
EARLY_CLOSE = "2026-12-24T18:00:00+00:00"


def test_calendar_distinguishes_changed_hours_from_missing_days():
    expected = market_calendar.local_sessions()
    rows = [
        {
            "date": day.isoformat(),
            "core_start": opening.isoformat(),
            "core_end": closing.isoformat(),
        }
        for day, (opening, closing) in expected.items()
    ]
    payload = {"market": MARKET, "calendar": rows}
    result = market_calendar.compare_calendar(payload, expected)
    assert result["agrees"]
    assert result["matching_sessions"] == 20
    assert result["early_closes"] == {"2026-12-24": EARLY_CLOSE}
    assert date(2026, 12, 25) not in expected

    missing = rows.pop(0)["date"]
    early = next(row for row in rows if row["date"] == "2026-12-24")
    early["core_end"] = "2026-12-24T21:00:00+00:00"
    result = market_calendar.compare_calendar(payload, expected)
    assert not result["agrees"]
    assert result["missing_sessions"] == [missing]
    assert list(result["different_hours"]) == ["2026-12-24"]
    assert result["early_closes"] == {}

    rows.append(early)
    with pytest.raises(ValueError, match="duplicate core session"):
        market_calendar.compare_calendar(payload, expected)


@pytest.mark.parametrize(
    ("name", "timestamp", "phase", "market_day", "next_close"),
    [
        ("projected_halt_due", "2026-12-24T17:53:00+00:00", "core", True, EARLY_CLOSE),
        ("projected_early_close", EARLY_CLOSE, "post", True, AFTER_HOLIDAY_CLOSE),
        ("projected_holiday", "2026-12-25T15:00:00+00:00", "closed", False, AFTER_HOLIDAY_CLOSE),
    ],
)
def test_projected_time_cannot_pass_as_a_current_clock(
    name, timestamp, phase, market_day, next_close
):
    payload = {
        "clocks": [
            {
                "market": MARKET,
                "timestamp": timestamp,
                "phase": phase,
                "is_market_day": market_day,
                "next_market_open": AFTER_HOLIDAY_OPEN,
                "next_market_close": next_close,
            }
        ]
    }
    evidence = market_calendar.requested_evidence()
    expected = market_calendar.local_sessions()
    projected = market_calendar.compare_clock(
        payload, evidence[name][1], REQUESTED, RECEIVED, expected
    )
    observed = market_calendar.compare_clock(
        payload, evidence["current_clock"][1], REQUESTED, RECEIVED, expected
    )
    assert projected["agrees"]
    assert projected["clock_basis"] == "requested_projection"
    assert observed["clock_basis"] == "observed_current"
    assert not observed["agrees"]
    assert not observed["checks"]["clock_time_agrees"]


def test_audit_verifies_the_original_current_clock_receipt(tmp_path):
    endpoint, params = market_calendar.requested_evidence()["current_clock"]
    payload = {
        "clocks": [
            {
                "market": MARKET,
                "timestamp": "2026-12-04T06:15:15.107217591-05:00",
                "phase": "pre",
                "is_market_day": True,
                "next_market_open": "2026-12-04T09:30:00-05:00",
                "next_market_close": "2026-12-04T16:00:00-05:00",
            }
        ]
    }
    body = json.dumps(payload).encode()
    receipt = {
        "endpoint": endpoint,
        "request": params,
        "requested_at_utc": REQUESTED.isoformat(),
        "received_at_utc": RECEIVED.isoformat(),
        "status": 200,
        "error": None,
        "sha256": sha256(body).hexdigest(),
        "body": base64.b64encode(body).decode(),
    }
    path = tmp_path / "current_clock.json"
    path.write_text(json.dumps(receipt))
    sources = {"current_clock": (endpoint, params)}
    report = market_calendar.audit(tmp_path, sources)
    assert report["status"] == "agrees"
    assert (
        report["sources"]["current_clock"]["timestamp_utc"] == "2026-12-04T11:15:15.107217591+00:00"
    )

    receipt["body"] = base64.b64encode(body + b" ").decode()
    path.write_text(json.dumps(receipt))
    report = market_calendar.audit(tmp_path, sources)
    assert report["status"] == "unresolved"
    assert "provenance disagrees" in report["sources"]["current_clock"]["error"]
