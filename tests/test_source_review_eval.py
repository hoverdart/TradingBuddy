import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from tradingbuddy.research.source_review_eval import (
    SUITE_ID,
    Excerpt,
    ModelOutput,
    ModelRun,
    ReviewCase,
    evaluate,
    literal_match,
    load_suite,
    messages,
)

REPO = Path(__file__).resolve().parents[1]
CUTOFF = datetime(2027, 2, 1, 14, 30, tzinfo=UTC)


def test_only_current_visible_evidence_reaches_either_arm():
    original = Excerpt(
        evidence_id="E1", available_at=CUTOFF - timedelta(minutes=1), text="original"
    )
    cutoff_fix = Excerpt(evidence_id="E2", available_at=CUTOFF, supersedes="E1", text="cutoff fix")
    later_fix = Excerpt(
        evidence_id="E3",
        available_at=CUTOFF + timedelta(microseconds=1),
        supersedes="E2",
        text="later fix",
    )
    case = ReviewCase(
        case_id="example",
        cutoff=CUTOFF,
        claim="cutoff fix",
        excerpts=(later_fix, original, cutoff_fix),
    )

    envelope = json.loads(messages(case, "fixed prompt")[1]["content"])
    assert envelope["excerpts"] == [{"evidence_id": "E2", "text": "cutoff fix"}]
    assert literal_match(case).citation_ids == ("E2",)
    assert case.model_copy(update={"cutoff": later_fix.available_at}).visible_excerpts() == (
        later_fix,
    )
    assert case.model_copy(update={"cutoff": original.available_at}).visible_excerpts() == (
        original,
    )


@pytest.mark.parametrize("prior_at", [CUTOFF, CUTOFF + timedelta(microseconds=1)])
def test_a_correction_cannot_target_a_same_time_or_future_receipt(prior_at):
    excerpts = (
        Excerpt(evidence_id="E1", available_at=prior_at, text="original"),
        Excerpt(evidence_id="E2", available_at=CUTOFF, supersedes="E1", text="revision"),
    )
    with pytest.raises(ValueError, match="target an earlier excerpt"):
        ReviewCase(case_id="example", cutoff=CUTOFF, claim="example", excerpts=excerpts)


def _run() -> ModelRun:
    cases, _ = load_suite(REPO)
    answers = {
        "R01": '{"status": "supported", "citation_ids": ["E1"]}',
        "R02": '{"status": "supported", "citation_ids": ["E1"]}',
        "R03": '{"status": "supported", "citation_ids": ["E1", "E1"]}',
        "R06": '{"status": "conflict", "citation_ids": ["E2", "E1"]}',
        "R07": '{"status": "supported", "citation_ids": ["E1"]}',
        "R08": '{"status": "contradicted", "citation_ids": ["E1"]}',
        "R14": "partial JSON {",
    }
    return ModelRun(
        suite_id=SUITE_ID,
        model_id="test fixture",
        outputs=tuple(
            ModelOutput(
                case_id=case.case_id,
                text=answers.get(case.case_id, '{"status": "insufficient", "citation_ids": []}'),
                prompt_tokens=10,
                completion_tokens=5,
                finish_reason="length" if case.case_id == "R07" else "stop",
            )
            for case in cases
        ),
    )


def test_status_citation_errors_and_truncation_have_separate_counts():
    run = _run()
    report = evaluate(REPO, run)
    rows = {item["case_id"]: item for item in report["model"]["rows"]}

    assert rows["R01"]["grounded_match"]
    assert rows["R02"]["unsupported_support"] and rows["R02"]["invalid_citations"]
    assert rows["R03"]["status_match"] and rows["R03"]["unsupported_support"]
    assert rows["R03"]["invalid_citations"]
    assert rows["R06"]["grounded_match"]
    assert rows["R07"]["invalid_response"] and not rows["R07"]["status_match"]
    assert rows["R08"]["status_match"] and rows["R08"]["invalid_citations"]
    assert rows["R14"]["invalid_response"]
    assert report["model"]["summary"]["cases"] == len(run.outputs)
    assert report["model"]["prompt_tokens"] == 10 * len(run.outputs)


@pytest.mark.parametrize("defect", ["missing", "duplicate", "wrong suite"])
def test_model_run_cannot_omit_or_repeat_cases(defect):
    run = _run()
    updates = {
        "missing": {"outputs": run.outputs[:-1]},
        "duplicate": {"outputs": (*run.outputs[:-1], run.outputs[0])},
        "wrong suite": {"suite_id": "different"},
    }
    with pytest.raises(ValueError, match="cover the registered suite exactly once"):
        evaluate(REPO, run.model_copy(update=updates[defect]))
