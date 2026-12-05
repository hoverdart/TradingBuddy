import importlib
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from bs4 import BeautifulSoup


def test_fdic_review_hides_late_evidence_and_distinguishes_editions(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    review = importlib.import_module("evaluate_fdic_source_review")
    first_time = datetime(2026, 12, 5, 20, 0, tzinfo=UTC)
    next_time = first_time + timedelta(seconds=1)
    first = SimpleNamespace(edition_id="2025-Q1", industry_margin_percent="3.25")
    second = SimpleNamespace(edition_id="2025-Q2", industry_margin_percent="3.26")

    def source(edition, role, received, sentence):
        return review.excerpt(
            BeautifulSoup(f"<p>{sentence}</p>", "html.parser"), edition, role, received
        )

    briefings = {
        first.edition_id: source(
            first.edition_id, "briefing", first_time, "The industry’s NIM was 3.25 percent."
        ),
        second.edition_id: source(
            second.edition_id,
            "briefing",
            next_time,
            "The industry’s NIM rose one basis point to 3.26 percent.",
        ),
    }
    overview = source(
        second.edition_id,
        "overview",
        next_time - timedelta(microseconds=1),
        "The industry net interest margin fell one basis point.",
    )
    pairs = tuple(
        review.case_pairs(
            SimpleNamespace(editions=(first, second)), briefings, {second.edition_id: overview}
        )
    )
    by_id = {case.case_id: case for case, _ in pairs}
    before = by_id["2025-Q2-before"]
    assert before.cutoff == next_time - timedelta(microseconds=1)
    assert "2025-Q2-briefing" not in review.messages(before, "Assess the claim.")[1]["content"]
    prior_case = by_id["2025-Q2-other-edition"]
    assert prior_case.visible_excerpts() == (briefings[first.edition_id],)
    report = review.evaluate(pairs, {})
    assert report["structured_match"]["summary"]["grounded_match"] == 9
    assert report["literal_match"]["summary"]["grounded_match"] == 4
    conflict = report["structured_match"]["rows"][-1]
    assert conflict["actual"] == {
        "status": "conflict",
        "citation_ids": ["2025-Q2-briefing", "2025-Q2-overview"],
    }
