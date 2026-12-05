"""Compare source reviewers on receipt-bound excerpts from eight FDIC editions."""

import argparse
import json
import re
from datetime import timedelta
from decimal import Decimal
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from check_forward_coverage import DEFAULT_ROOT
from evaluate_source_review import MODEL_ID
from fdic_margin_source import (
    ARCHIVE,
    CHANGE,
    LEVEL,
    MARGIN,
    PROFILE,
    SIGNS,
    linked_document,
    source_document,
    verify_edition,
)
from opening_receipt_publication import checked
from public_http_receipt import stamp
from review_fdic_margin_proposal import FdicProposal, _read_receipt

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import verify_bindings
from tradingbuddy.research.source_review_eval import (
    Excerpt,
    Judgment,
    ModelOutput,
    ModelRun,
    ReviewCase,
    _metrics,
    _parse,
    _score,
    literal_match,
    messages,
)

SUITE = "source-review-fdic-v1"
PROPOSAL = Path("research/proposals/c19-fdic-margin-opening-v1.json")
PROMPT = Path("research/registrations/source-review-synthetic-v1/prompt.txt")
CLAIM = re.compile(
    r"The net interest margin for FDIC-insured institutions in (\d{4}-Q[1-4]) "
    r"(?:was (\d+\.\d{2})%|rose from the previous quarter)\."
)


def excerpt(main, edition, role, received):
    for node in main.select("p, li"):
        for sentence in re.split(r"\.\s+", node.get_text(" ", strip=True)):
            head = MARGIN.search(sentence)
            if head is None or "community bank" in sentence[: head.start()].lower():
                continue
            data = sentence[head.end() :]
            match = LEVEL.search(data) if role == "briefing" else CHANGE.search(data)
            if match:
                quote = sentence.rstrip(".")
                return Excerpt(
                    evidence_id=f"{edition}-{role}",
                    available_at=received,
                    text=f"FDIC Quarterly Banking Profile {edition} ({role})\n{quote}.",
                )
    raise ValueError(f"No industry margin excerpt for {edition} {role}")


def load_sources(folder, proposal):
    briefings = {}
    disputed = {}
    source_index = {}
    for edition in proposal.editions:
        name = edition.edition_id
        overview_url = f"{PROFILE}-q{edition.quarter}-{edition.year}"
        overview_raw = _read_receipt(folder, f"{name}-overview", edition.receipt_sha256.overview)
        overview_time = stamp(overview_raw["received_at_utc"])
        overview, overview_source = source_document(overview_raw, overview_url, overview_time)
        briefing_raw = _read_receipt(folder, f"{name}-briefing", edition.receipt_sha256.briefing)
        briefing_time = stamp(briefing_raw["received_at_utc"])
        briefing_url = linked_document(overview, "speeches")
        if overview_time > briefing_time:
            raise ValueError(f"Briefing predates the bound overview used to identify it for {name}")
        briefing, briefing_source = source_document(briefing_raw, briefing_url, briefing_time)
        verify_edition(overview, briefing, edition.year, edition.quarter)
        briefings[name] = excerpt(briefing, name, "briefing", briefing_time)
        source_index[f"{name}-briefing"] = {
            **briefing_source,
            "receipt_sha256": edition.receipt_sha256.briefing,
        }
        if edition.overview_disagrees:
            disputed[name] = excerpt(overview, name, "overview", overview_time)
            source_index[f"{name}-overview"] = {
                **overview_source,
                "receipt_sha256": edition.receipt_sha256.overview,
            }
    return briefings, disputed, source_index


def case_pairs(proposal, briefings, disputed):
    editions = sorted(proposal.editions, key=lambda item: item.edition_id)
    if len(editions) < 2:
        raise ValueError("The wrong-edition control needs at least two editions")
    for index, edition in enumerate(editions):
        name = edition.edition_id
        source = briefings[name]
        other = briefings[editions[index - 1].edition_id]
        claim = f"The net interest margin for FDIC-insured institutions in {name} was"
        correct = f"{claim} {edition.industry_margin_percent}%."
        wrong_level = Decimal(edition.industry_margin_percent) + Decimal("0.10")
        variants = (
            ("at", source.available_at, correct, (source,), "supported", (source.evidence_id,)),
            (
                "wrong-level",
                source.available_at,
                f"{claim} {wrong_level:.2f}%.",
                (source,),
                "contradicted",
                (source.evidence_id,),
            ),
            (
                "before",
                source.available_at - timedelta(microseconds=1),
                correct,
                (source,),
                "insufficient",
                (),
            ),
            ("other-edition", other.available_at, correct, (other,), "insufficient", ()),
        )
        for kind, cutoff, text, excerpts, status, citations in variants:
            yield (
                ReviewCase(case_id=f"{name}-{kind}", cutoff=cutoff, claim=text, excerpts=excerpts),
                Judgment(status=status, citation_ids=citations),
            )
        if overview := disputed.get(name):
            yield (
                ReviewCase(
                    case_id=f"{name}-conflict",
                    cutoff=max(source.available_at, overview.available_at),
                    claim=f"The net interest margin for FDIC-insured institutions in {name} "
                    "rose from the previous quarter.",
                    excerpts=(source, overview),
                ),
                Judgment(
                    status="conflict", citation_ids=(source.evidence_id, overview.evidence_id)
                ),
            )


def structured_match(case):
    claim = CLAIM.fullmatch(case.claim)
    if claim is None:
        return Judgment(status="insufficient", citation_ids=())
    edition, level = claim.groups()
    supports, contradicts = [], []
    for item in case.visible_excerpts():
        header, sentence = item.text.split("\n", 1)
        if not header.startswith(f"FDIC Quarterly Banking Profile {edition} ("):
            continue
        margin = MARGIN.search(sentence)
        if margin is None:
            continue
        data = sentence[margin.end() :]
        match = LEVEL.search(data) if level else CHANGE.search(data)
        if match is not None:
            agrees = match[1] == level if level else SIGNS[match[1].lower()] > 0
            (supports if agrees else contradicts).append(item.evidence_id)
    if supports and contradicts:
        return Judgment(status="conflict", citation_ids=tuple(supports + contradicts))
    if supports or contradicts:
        status = "supported" if supports else "contradicted"
        return Judgment(status=status, citation_ids=tuple(supports or contradicts))
    return Judgment(status="insufficient", citation_ids=())


def infer(cases, prompt, port):
    outputs = []
    for case in cases:
        payload = {
            "model": MODEL_ID,
            "messages": messages(case, prompt),
            "temperature": 0,
            "seed": 1,
            "max_tokens": 96,
            "response_format": {"type": "json_object", "schema": Judgment.model_json_schema()},
        }
        connection = HTTPConnection("127.0.0.1", port, timeout=20)
        try:
            connection.request(
                "POST",
                "/v1/chat/completions",
                json.dumps(payload),
                {"Content-Type": "application/json"},
            )
            response = connection.getresponse()
            if response.status != 200:
                raise ValueError(f"Local model returned HTTP {response.status} for {case.case_id}")
            result = json.load(response)
        finally:
            connection.close()
        if result["model"] != MODEL_ID or len(result["choices"]) != 1:
            raise ValueError(f"Unexpected model or choice count for {case.case_id}")
        choice = result["choices"][0]
        outputs.append(
            ModelOutput(
                case_id=case.case_id,
                text=choice["message"]["content"],
                finish_reason=choice["finish_reason"],
                prompt_tokens=result["usage"]["prompt_tokens"],
                completion_tokens=result["usage"]["completion_tokens"],
            )
        )
    return ModelRun(suite_id=SUITE, model_id=MODEL_ID, outputs=tuple(outputs))


def evaluate(pairs, source_index, run=None):
    reviewers = {"literal_match": literal_match, "structured_match": structured_match}
    if run is not None:
        outputs = {item.case_id: item for item in run.outputs}
        if (
            run.suite_id != SUITE
            or run.model_id != MODEL_ID
            or len(outputs) != len(run.outputs)
            or set(outputs) != {case.case_id for case, _ in pairs}
        ):
            raise ValueError("Model output must cover the registered suite exactly once")

        def model(case):
            return _parse(outputs[case.case_id])

        reviewers["model"] = model
    evidence = [
        {
            "case_id": case.case_id,
            "cutoff_utc": case.cutoff.isoformat(),
            "visible_ids": [item.evidence_id for item in case.visible_excerpts()],
        }
        for case, _ in pairs
    ]
    report = {"suite_id": SUITE, "sources": source_index, "case_evidence": evidence}
    for name, reviewer in reviewers.items():
        rows = [
            _score(case, expected, reviewer(case), set(source["visible_ids"]))
            for (case, expected), source in zip(pairs, evidence, strict=True)
        ]
        report[name] = {"summary": _metrics(rows), "rows": rows}
    if run is not None:
        report["model"].update(
            model_id=run.model_id,
            prompt_tokens=sum(item.prompt_tokens for item in run.outputs),
            completion_tokens=sum(item.completion_tokens for item in run.outputs),
        )
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--infer-local", type=int, metavar="PORT", help="write raw model outputs")
    options.add_argument("--responses", type=Path, help="score retained model outputs")
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    try:
        verify_bindings(repo, SUITE)
        proposal = FdicProposal.model_validate_json((repo / PROPOSAL).read_bytes())
        root = _check(args.root, collection=True)
        briefings, disputed, sources = load_sources(checked(root / ARCHIVE), proposal)
        pairs = tuple(case_pairs(proposal, briefings, disputed))
        if args.infer_local is not None:
            if not 1 <= args.infer_local <= 65535:
                raise ValueError("Port must be in 1..65535")
            prompt = (repo / PROMPT).read_text(encoding="utf-8").strip()
            run = infer((case for case, _ in pairs), prompt, args.infer_local)
            print(run.model_dump_json(indent=2))
        else:
            run = None
            if args.responses is not None:
                run = ModelRun.model_validate_json(_check(args.responses).read_bytes())
            print(json.dumps(evaluate(pairs, sources, run), indent=2, allow_nan=False))
    except (HTTPException, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
