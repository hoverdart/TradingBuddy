"""Score source review on a frozen synthetic suite without market inputs."""

import json
from pathlib import Path
from typing import Annotated, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from buddycore.contracts import UTCDateTime
from tradingbuddy.research.registration import verify_bindings

SUITE_ID = "source-review-synthetic-v1"
Status = Literal["supported", "contradicted", "conflict", "insufficient"]
NonEmpty = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]


class _Record(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)


class Excerpt(_Record):
    evidence_id: NonEmpty
    available_at: UTCDateTime
    text: NonEmpty
    supersedes: NonEmpty | None = None


class ReviewCase(_Record):
    case_id: NonEmpty
    cutoff: UTCDateTime
    claim: NonEmpty
    excerpts: tuple[Excerpt, ...]

    @model_validator(mode="after")
    def check_excerpts(self) -> "ReviewCase":
        by_id = {item.evidence_id: item for item in self.excerpts}
        if len(by_id) != len(self.excerpts):
            raise ValueError("Duplicate evidence ID")
        for item in self.excerpts:
            if item.supersedes is not None:
                prior = by_id.get(item.supersedes)
                if prior is None or prior.available_at >= item.available_at:
                    raise ValueError("A correction must target an earlier excerpt in the case")
        return self

    def visible_excerpts(self) -> tuple[Excerpt, ...]:
        received = [item for item in self.excerpts if item.available_at <= self.cutoff]
        superseded = {item.supersedes for item in received}
        return tuple(item for item in received if item.evidence_id not in superseded)


class Judgment(_Record):
    status: Status
    citation_ids: tuple[NonEmpty, ...]


class ModelOutput(_Record):
    case_id: NonEmpty
    text: str
    prompt_tokens: Annotated[int, Field(ge=0)]
    completion_tokens: Annotated[int, Field(ge=0)]
    finish_reason: NonEmpty


class ModelRun(_Record):
    suite_id: NonEmpty
    model_id: NonEmpty
    outputs: tuple[ModelOutput, ...]


def load_suite(repo: Path) -> tuple[tuple[ReviewCase, ...], str]:
    verify_bindings(repo, SUITE_ID)
    directory = repo / "research/registrations" / SUITE_ID
    cases = TypeAdapter(tuple[ReviewCase, ...]).validate_json(
        (directory / "cases.json").read_bytes()
    )
    if not cases or len({case.case_id for case in cases}) != len(cases):
        raise ValueError("Expected a nonempty suite with unique case IDs")
    return cases, (directory / "prompt.txt").read_text(encoding="utf-8").strip()


def messages(case: ReviewCase, system_prompt: str) -> list[dict[str, str]]:
    payload = {
        "cutoff": case.cutoff.isoformat(),
        "claim": case.claim,
        "excerpts": [
            {"evidence_id": item.evidence_id, "text": item.text} for item in case.visible_excerpts()
        ],
    }
    return [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": json.dumps(payload, ensure_ascii=False)},
    ]


def literal_match(case: ReviewCase) -> Judgment:
    matches = tuple(item.evidence_id for item in case.visible_excerpts() if item.text == case.claim)
    return Judgment(status="supported" if matches else "insufficient", citation_ids=matches)


def _citation_set(judgment: Judgment, visible: set[str]) -> set[str] | None:
    citations = set(judgment.citation_ids)
    requires_citations = judgment.status != "insufficient"
    if (
        len(citations) != len(judgment.citation_ids)
        or not citations.issubset(visible)
        or bool(citations) != requires_citations
    ):
        return None
    return citations


def _score(
    case: ReviewCase, expected: Judgment, actual: Judgment | None, visible: set[str]
) -> dict:
    status_match = actual is not None and actual.status == expected.status
    citations = _citation_set(actual, visible) if actual is not None else None
    grounded_match = status_match and citations == set(expected.citation_ids)
    return {
        "case_id": case.case_id,
        "expected": expected.model_dump(mode="json"),
        "actual": actual.model_dump(mode="json") if actual is not None else None,
        "status_match": status_match,
        "grounded_match": grounded_match,
        "invalid_response": actual is None,
        "invalid_citations": actual is not None and citations is None,
        "unsupported_support": actual is not None
        and actual.status == "supported"
        and not grounded_match,
    }


def _metrics(rows: list[dict]) -> dict:
    fields = (
        "status_match",
        "grounded_match",
        "invalid_response",
        "invalid_citations",
        "unsupported_support",
    )
    return {"cases": len(rows), **{field: sum(row[field] for row in rows) for field in fields}}


def _parse(output: ModelOutput) -> Judgment | None:
    if output.finish_reason != "stop":
        return None
    try:
        return Judgment.model_validate_json(output.text)
    except ValidationError:
        return None


def evaluate(repo: Path, run: ModelRun | None = None) -> dict:
    cases, _ = load_suite(repo)
    gold = TypeAdapter(dict[str, Judgment]).validate_json(
        (repo / "research/registrations" / SUITE_ID / "answers.json").read_bytes()
    )
    case_ids = {case.case_id for case in cases}
    if set(gold) != case_ids:
        raise ValueError("Answer key must cover the registered cases exactly")
    baseline = []
    for case in cases:
        visible = {item.evidence_id for item in case.visible_excerpts()}
        expected = gold[case.case_id]
        if _citation_set(expected, visible) is None:
            raise ValueError(f"Invalid registered citations for {case.case_id}")
        baseline.append(_score(case, expected, literal_match(case), visible))
    report = {
        "suite_id": SUITE_ID,
        "literal_match": {"summary": _metrics(baseline), "rows": baseline},
    }
    if run is None:
        return report

    outputs = {item.case_id: item for item in run.outputs}
    if run.suite_id != SUITE_ID or len(outputs) != len(run.outputs) or set(outputs) != case_ids:
        raise ValueError("Model output must cover the registered suite exactly once")
    rows = [
        _score(
            case,
            gold[case.case_id],
            _parse(outputs[case.case_id]),
            {item.evidence_id for item in case.visible_excerpts()},
        )
        for case in cases
    ]
    report["model"] = {
        "model_id": run.model_id,
        "summary": _metrics(rows),
        "prompt_tokens": sum(item.prompt_tokens for item in run.outputs),
        "completion_tokens": sum(item.completion_tokens for item in run.outputs),
        "rows": rows,
    }
    return report
