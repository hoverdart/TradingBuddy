"""Compare receipt-bound CPI claim review with and without a second review."""

import argparse
import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from time import perf_counter_ns

import audit_c29_cpi_vintages as vintages
import observe_c29_cpi_release as observer
from audit_nyfed_household_debt_context import attempt
from check_forward_coverage import DEFAULT_ROOT
from evaluate_source_review import MODEL_ID
from opening_receipt_publication import checked
from public_http_receipt import now_utc, stamp

from tradingbuddy.data.access import _check
from tradingbuddy.research.registration import verify_bindings
from tradingbuddy.research.source_review_eval import (
    Excerpt,
    Judgment,
    ModelOutput,
    ReviewCase,
    _citation_set,
    _metrics,
    _parse,
    _score,
    messages,
)

SUITE = "source-review-cpi-v1"
REGISTRATION = Path("research/registrations") / SUITE
PROMPT = Path("research/registrations/source-review-synthetic-v1/prompt.txt")
VINTAGE_ARCHIVE = "tmpcsl1pwrg"
VINTAGE_SHA256 = "b8b99e87157590f898ce6da55da94188a943aea3f2ed369652213b77d08665c4"
LABELS = {"core": "core CPI", "goods": "core goods", "services": "core services"}
Fact = tuple[str, ...]


@dataclass(frozen=True)
class Source:
    excerpt: Excerpt
    facts: dict[Fact, str]
    provenance: dict


def month(label):
    return f"{datetime.strptime(label, '%Y-%m'):%B %Y}"


def rate_source(edition, report):
    row = report["editions"][edition]
    periods = list(row["series"]["core"])
    if len(periods) != 2 or periods[-1] != edition:
        raise ValueError("The CPI evidence does not contain both Table A months")
    facts = {}
    lines = [
        f"BLS CPI-U Table A, {month(edition)} edition, release {row['release_date_et']}.",
        "Seasonally adjusted monthly changes, in percent.",
    ]
    for period in periods:
        fields = []
        for name, label in LABELS.items():
            cell = row["series"][name][period]
            if not cell["matches"]:
                raise ValueError("The CPI evidence contains an unreconciled Table A figure")
            value = cell["published_monthly_change_percent"]
            facts[("rate", edition, name, period)] = value
            fields.append(f"{label} {value}%")
        lines.append(f"{month(period)}: {', '.join(fields)}.")
    return Source(
        Excerpt(
            evidence_id=f"table-a-{edition}",
            available_at=stamp(report["available_at_utc"]),
            text="\n".join(lines),
        ),
        facts,
        {
            "publisher_url": row["bls_table_a_url"],
            "basis": "dated_table_a_transcription_checked_against_alfred_vintages",
            "report_sha256": VINTAGE_SHA256,
            "receipt_sha256": report["receipt_sha256"],
        },
    )


def api_source(baseline):
    editions = {max(values) for values in baseline["levels"].values()}
    (latest,) = editions
    values = {name: levels[latest] for name, levels in baseline["levels"].items()}
    fields = [f"{LABELS[name]} {value} index points" for name, value in values.items()]
    return Source(
        Excerpt(
            evidence_id="bls-api-baseline",
            available_at=stamp(baseline["available_at_utc"]),
            text=(
                f"Archived BLS Public Data API baseline. Latest month in all three series: "
                f"{month(latest)}. Seasonally adjusted {month(latest)} index levels: "
                f"{', '.join(fields)}."
            ),
        ),
        {
            **{("api-index", name, latest): value for name, value in values.items()},
            ("api-latest",): latest,
        },
        {
            "publisher_urls": observer.SOURCES,
            "basis": "bls_api_baseline_receipts",
            "report_sha256": baseline["sha256"],
            "receipt_sha256": baseline["receipt_sha256"],
        },
    )


def claim_text(fact, value):
    match fact:
        case ("rate", edition, series, period):
            return (
                f"The {month(edition)} BLS Table A edition reports a seasonally adjusted monthly "
                f"change of {value}% for {LABELS[series]} in {month(period)}."
            )
        case ("api-index", series, period):
            return (
                f"The archived BLS Public Data API baseline reports {month(period)} "
                f"{LABELS[series]} at {value} index points."
            )
        case ("api-latest",):
            return (
                f"The latest month in the three series in the archived BLS Public Data API "
                f"baseline is {month(value)}."
            )
        case _:
            raise ValueError(f"Unrecognized CPI claim field {fact!r}")


def structured(case, sources, fact, value):
    supported, contradicted = [], []
    for item in case.visible_excerpts():
        actual = sources[item.evidence_id].facts.get(fact)
        if actual is not None:
            (supported if actual == value else contradicted).append(item.evidence_id)
    if supported and contradicted:
        return Judgment(status="conflict", citation_ids=tuple(supported + contradicted))
    if supported:
        return Judgment(status="supported", citation_ids=tuple(supported))
    if contradicted:
        return Judgment(status="contradicted", citation_ids=tuple(contradicted))
    return Judgment(status="insufficient", citation_ids=())


def load(repo, root):
    verify_bindings(repo, SUITE)
    records = json.loads((repo / REGISTRATION / "cases.json").read_bytes())
    archive = attempt(checked(root / vintages.ARCHIVE), VINTAGE_ARCHIVE)
    clock = now_utc()
    report = vintages.verify(archive, clock)
    baseline = observer.load_baseline(root, clock)
    if report.get("report_sha256") != VINTAGE_SHA256 or baseline is None:
        raise ValueError("CPI source review requires both registered archives")
    items = [rate_source(edition, report) for edition in ("2026-05", "2026-06", "2026-10")]
    items.append(api_source(baseline))
    sources = {item.excerpt.evidence_id: item for item in items}
    cases = []
    for record in records:
        case_id, fact_list, value, evidence, cutoff_id, delta_us, status, citations = record
        fact = tuple(fact_list)
        case = ReviewCase(
            case_id=case_id,
            claim=claim_text(fact, value),
            cutoff=sources[cutoff_id].excerpt.available_at + timedelta(microseconds=delta_us),
            excerpts=tuple(sources[key].excerpt for key in evidence),
        )
        expected = Judgment(status=status, citation_ids=tuple(citations))
        visible = {source.evidence_id for source in case.visible_excerpts()}
        if _citation_set(expected, visible) is None:
            raise ValueError(f"Invalid decisive evidence in {case_id}")
        cases.append((case, expected, structured(case, sources, fact, value)))
    if not cases or len({case.case_id for case, _, _ in cases}) != len(cases):
        raise ValueError("CPI suite requires a nonempty set of unique registered claims")
    return cases, sources


def infer(case, prompt, port, first=None):
    conversation = messages(case, prompt)
    if first is not None:
        packet = json.loads(conversation[1]["content"])
        packet["previous_review"] = first.text
        conversation[1]["content"] = json.dumps(packet, ensure_ascii=False)
    payload = {
        "model": MODEL_ID,
        "messages": conversation,
        "temperature": 0,
        "seed": 1,
        "max_tokens": 96,
        "response_format": {"type": "json_object", "schema": Judgment.model_json_schema()},
    }
    started = perf_counter_ns()
    connection = HTTPConnection("127.0.0.1", port, timeout=25)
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
    (choice,) = result["choices"]
    if result["model"] != MODEL_ID:
        raise ValueError(f"Unexpected local model ID for {case.case_id}")
    return {
        "output": ModelOutput(
            case_id=case.case_id,
            text=choice["message"]["content"],
            finish_reason=choice["finish_reason"],
            prompt_tokens=result["usage"]["prompt_tokens"],
            completion_tokens=result["usage"]["completion_tokens"],
        ).model_dump(mode="json"),
        "elapsed_ns": perf_counter_ns() - started,
    }


def run_models(cases, prompt, second_prompt, port):
    runs = {}
    for case, _, _ in cases:
        first = infer(case, prompt, port)
        second = infer(case, second_prompt, port, ModelOutput.model_validate(first["output"]))
        runs[case.case_id] = {"single": first, "second": second}
    return {"suite_id": SUITE, "model_id": MODEL_ID, "runs": runs}


def evaluate(cases, sources, response=None):
    detail = [
        {
            "case_id": case.case_id,
            "claim": case.claim,
            "cutoff_utc": case.cutoff.isoformat(),
            "visible_ids": sorted(item.evidence_id for item in case.visible_excerpts()),
        }
        for case, _, _ in cases
    ]
    report = {
        "suite_id": SUITE,
        "sources": {
            name: {**source.excerpt.model_dump(mode="json"), **source.provenance}
            for name, source in sources.items()
        },
        "case_evidence": detail,
    }
    controls = [
        _score(case, expected, actual, set(evidence["visible_ids"]))
        for (case, expected, actual), evidence in zip(cases, detail, strict=True)
    ]
    report["structured"] = {"summary": _metrics(controls), "rows": controls}
    if response is None:
        return report
    if (
        response["suite_id"] != SUITE
        or response["model_id"] != MODEL_ID
        or set(response["runs"]) != {case.case_id for case, _, _ in cases}
    ):
        raise ValueError("Model responses do not cover the registered CPI cases exactly")
    for arm in ("single", "second"):
        rows, costs = [], []
        for (case, expected, _), evidence in zip(cases, detail, strict=True):
            result = response["runs"][case.case_id][arm]
            output = ModelOutput.model_validate(result["output"])
            if output.case_id != case.case_id or result["elapsed_ns"] < 0:
                raise ValueError(f"Invalid retained model result for {case.case_id}")
            rows.append(_score(case, expected, _parse(output), set(evidence["visible_ids"])))
            costs.append((output.prompt_tokens, output.completion_tokens, result["elapsed_ns"]))
        tokens_in, tokens_out, elapsed_ns = map(sum, zip(*costs, strict=True))
        report[arm] = {
            "summary": _metrics(rows),
            "rows": rows,
            "prompt_tokens": tokens_in,
            "completion_tokens": tokens_out,
            "elapsed_ns": elapsed_ns,
        }
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--infer-local", type=int, metavar="PORT")
    options.add_argument("--responses", type=Path)
    parser.add_argument("--root", type=Path, default=DEFAULT_ROOT)
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    try:
        cases, sources = load(repo, _check(args.root, collection=True))
        if args.infer_local is not None:
            if not 1 <= args.infer_local <= 65535:
                raise ValueError("Port must be in 1..65535")
            prompt = (repo / PROMPT).read_text(encoding="utf-8").strip()
            audit_prompt = (repo / REGISTRATION / "second-prompt.txt").read_text().strip()
            report = run_models(cases, prompt, f"{prompt}\n\n{audit_prompt}", args.infer_local)
        else:
            response = json.loads(_check(args.responses).read_bytes()) if args.responses else None
            report = evaluate(cases, sources, response)
    except (HTTPException, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
