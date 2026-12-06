import base64
import importlib
import json
from datetime import timedelta
from hashlib import sha256
from pathlib import Path

import pytest

TICK = timedelta(microseconds=1)
PDF = "https://www.nfib.com/wp-content/uploads/2026/12/SBET-Report.pdf"


@pytest.fixture
def context(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_nfib_context")


def publisher_index(current, pdf=PDF):
    return json.dumps(
        {
            "record": [
                {
                    "currentYear": 2026,
                    "currentMonth": current,
                    "currentSurvey": 540,
                    "newYear": 2026,
                    "newMonth": 11,
                    "sbetReportURL": pdf,
                }
            ]
        }
    ).encode()


def test_index_and_cover_match_the_published_edition(context, monkeypatch):
    with pytest.raises(ValueError, match="currently published month"):
        context.index_edition(publisher_index(10), context.MONTH)
    with pytest.raises(ValueError, match="outside its public PDF archive"):
        context.index_edition(
            publisher_index(11, "https://elsewhere.example/report.pdf"), context.MONTH
        )
    assert context.index_edition(publisher_index(11), context.MONTH)["pdf_url"] == PDF

    lines = [
        "November 2026 NFIB SMALL BUSINESS ECONOMIC TRENDS",
        "SMALL BUSINESS OPTIMISM INDEX COMPONENTS",
        "Seasonally Change from Contribution to",
        "Index Component Adjusted Level Last Month Index Change",
        "Plans to Increase Employment (net) 15% -3 20%",
        "Expect Real Sales Higher (net) -7% +1 -10%",
        "Current Job Openings 35% -1 *",
    ]
    monkeypatch.setattr(context, "cover_lines", lambda _: lines)
    result = context.full_report(b"%PDF", context.MONTH)
    assert result["real_sales_expectations"] == {
        "level_percent": -7,
        "monthly_change_percentage_points": 1,
    }
    with pytest.raises(ValueError, match="month, report title or table units"):
        context.full_report(b"%PDF", context.CONTROL)
    lines[-1] = "Actual Job Openings Last Quarter 35% -1 *"
    with pytest.raises(ValueError, match="Current Job Openings"):
        context.full_report(b"%PDF", context.MONTH)


def test_stale_config_is_retained_without_fetching_a_pdf_and_jobs_are_earlier(
    context, monkeypatch, tmp_path
):
    publication = importlib.import_module("opening_receipt_publication")
    archive = tmp_path.resolve()
    folder = archive / "scheduled" / str(context.productivity.REVISED)
    first, second, *_ = context.FULL_SLOTS.values()
    clock = first - timedelta(days=1)
    calls = []

    def get(url, **_):
        nonlocal clock
        requested = clock
        calls.append(url)
        if url == context.INDEX:
            body = publisher_index(10 if requested < second else 11)
        else:
            body = b"%PDF"
        clock += TICK
        return {
            "url": url,
            "requested_at_utc": requested.isoformat(),
            "received_at_utc": clock.isoformat(),
            "http_status": 200,
            "error": None,
            "body_sha256": sha256(body).hexdigest(),
            "body": base64.b64encode(body).decode(),
        }

    monkeypatch.setattr(context, "request", get)
    monkeypatch.setattr(context, "now_utc", lambda: clock + TICK)
    monkeypatch.setattr(publication, "now_utc", lambda: clock + TICK)
    monkeypatch.setattr(
        context,
        "jobs_report",
        lambda *_: {"hiring_plans": 15, "job_openings": 35, "compensation_plans": 25},
    )
    monkeypatch.setattr(
        context,
        "full_report",
        lambda *_: {
            "hiring_plans": {"level_percent": 15},
            "job_openings": {"level_percent": 34},
            "real_sales_expectations": {"level_percent": 10},
        },
    )
    staged = context.stage_jobs(archive, clock)
    assert staged["compensation_plans"] == 25
    assert context.earlier_jobs(archive, clock) is None
    assert context.earlier_jobs(archive, clock + TICK) == staged

    clock = first
    assert context.receipts.run_due(
        folder, clock, context.FULL_SLOTS, context.capture, context.reconstruct
    )
    stale = context.replay(archive, clock + TICK)["attempts"]["plus-1m"]
    assert stale["status"] == "unverified_edition"
    assert set(stale["receipt_sha256"]) == {"configuration"}
    assert calls == [context.JOBS_URL[context.MONTH], context.INDEX]

    clock = second
    assert context.receipts.run_due(
        folder, clock, context.FULL_SLOTS, context.capture, context.reconstruct
    )
    assert calls[-2:] == [context.INDEX, PDF]
    assert context.replay(archive, clock)["attempts"]["plus-6m"]["status"] == "capture_unpublished"
    newer = context.replay(archive, clock + TICK)["attempts"]["plus-6m"]
    assert newer["changes_from_early_jobs_pp"] == {"job_openings": -1, "hiring_plans": 0}
    assert newer["components"]["real_sales_expectations"]["level_percent"] == 10
