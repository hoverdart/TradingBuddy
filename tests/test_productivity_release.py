import base64
import importlib
from datetime import timedelta
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace

import pytest

TICK = timedelta(microseconds=1)
PRELIMINARY = ("3.6", "3.7", "0.1", "2.9", "1.1", "-0.7")
REVISED = ("2.6", "2.7", "0.1", "3.1", "1.2", "0.5")


@pytest.fixture
def observer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    return importlib.import_module("observe_productivity_release")


def test_productivity_pdf_checks_the_clock_headline_and_same_quarter_revised_rows(
    monkeypatch, observer
):
    audit = importlib.import_module("audit_productivity_vintages")
    previous = " ".join(PRELIMINARY)
    latest = " ".join(REVISED)
    cover = """
    USDL 26-1234
    8:30 a.m. (ET) Tuesday, December 8, 2026
    PRODUCTIVITY AND COSTS
    Third Quarter 2026, Revised
    All quarterly percent changes in this release are seasonally adjusted annualized rates.
    Nonfarm business sector labor productivity increased 2.6 percent.
    Unit labor costs in the nonfarm business sector increased 0.5 percent.
    """
    comparison_title = (
        "Table B1. Labor productivity growth and related measures - "
        "revised and previously published third-quarter 2026"
    )
    tables = f"""
    Table A1. Labor productivity growth and related measures - revised third-quarter 2026
    (percent change from previous quarter at annual rate and from same quarter a year ago)
    Nonfarm business Previous quarter {latest}
    A year ago 1.0 1.1 0.1 2.0 0.6 1.0
    {comparison_title}
    (percent change from previous quarter at annual rate)
    Nonfarm business Revised {latest}
    Previously published {previous}
    """
    texts = [cover, tables]
    monkeypatch.setattr(
        audit,
        "PdfReader",
        lambda _: SimpleNamespace(
            pages=[SimpleNamespace(extract_text=lambda text=text: text) for text in texts]
        ),
    )
    parsed, _ = audit.parse_pdf(b"example", observer.QUARTER, "revised", observer.REVISED)
    assert parsed["previously_published"]["productivity"] == "3.6"
    assert parsed["annualized_quarterly_percent"]["unit_labor_costs"] == "0.5"
    texts[1] = tables.replace(f"Revised {latest}", f"Revised {previous}")
    with pytest.raises(ValueError, match="Tables A1 and B1 disagree"):
        audit.parse_pdf(b"example", observer.QUARTER, "revised", observer.REVISED)
    texts[:] = [cover.replace("8:30", "8:31"), tables]
    with pytest.raises(ValueError, match="embargo clock"):
        audit.parse_pdf(b"example", observer.QUARTER, "revised", observer.REVISED)


def test_productivity_observer_preserves_stale_index_and_checks_baseline_as_of(
    observer, monkeypatch, tmp_path
):
    audit = importlib.import_module("audit_productivity_vintages")
    publication = importlib.import_module("opening_receipt_publication")
    first, backup = observer.SLOTS.values()
    clock = first - timedelta(days=1)
    archive = tmp_path.resolve()
    folder = archive / "scheduled"

    def get(url, **_):
        nonlocal clock
        requested = clock
        link_day = observer.PRELIMINARY if clock < backup else observer.REVISED
        link = observer.dated_pdf(link_day)
        body = (
            f'<a href="{link}">Productivity and Costs</a>'.encode()
            if url == observer.INDEX
            else b"%PDF"
        )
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

    prior = dict(zip(audit.FIELDS, PRELIMINARY, strict=True))
    current = dict(zip(audit.FIELDS, REVISED, strict=True))

    def parse(body, quarter, kind, day):
        assert body == b"%PDF"
        report = {
            "reference_quarter": quarter,
            "edition": kind,
            "scheduled_at_utc": observer.schedule_clock(day).isoformat(),
            "annualized_quarterly_percent": prior if kind == "preliminary" else current,
        }
        if kind == "revised":
            report["previously_published"] = prior
        return report, []

    monkeypatch.setattr(observer, "parse_pdf", parse)
    monkeypatch.setattr(observer, "request", get)
    monkeypatch.setattr(observer, "now_utc", lambda: clock + TICK)
    monkeypatch.setattr(publication, "now_utc", lambda: clock + TICK)
    assert observer.stage_baseline(archive, clock)["annualized_quarterly_percent"] == prior
    assert observer.load_baseline(archive, clock) is None
    assert observer.load_baseline(archive, clock + TICK)["annualized_quarterly_percent"] == prior
    clock = first
    assert observer.receipts.run_due(
        folder, clock, observer.SLOTS, observer.capture, observer.reconstruct
    )
    stale = observer.replay(archive, folder, clock + TICK)["attempts"]["plus-1m"]
    assert stale["status"] == "unverified_edition"
    assert set(stale["receipt_sha256"]) == {"publisher-index", "dated-pdf"}

    clock = backup
    assert observer.receipts.run_due(
        folder, clock, observer.SLOTS, observer.capture, observer.reconstruct
    )
    before = observer.replay(archive, folder, clock)["attempts"]["plus-6m"]
    assert before == {"status": "capture_unpublished"}
    result = observer.replay(archive, folder, clock + TICK)["attempts"]["plus-6m"]
    assert result["revision_percentage_points"]["unit_labor_costs"] == "1.2"
    assert result["revision_percentage_points"]["productivity"] == "-1.0"
