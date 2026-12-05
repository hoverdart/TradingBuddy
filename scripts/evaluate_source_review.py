"""Run the registered synthetic source-review comparison offline."""

import argparse
import json
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from tradingbuddy.data.access import _check
from tradingbuddy.research.source_review_eval import (
    SUITE_ID,
    Judgment,
    ModelOutput,
    ModelRun,
    evaluate,
    load_suite,
    messages,
)

MODEL_ID = "qwen2.5-1.5b-instruct-q4-k-m"


def infer(repo: Path, port: int) -> ModelRun:
    cases, prompt = load_suite(repo)
    outputs = []
    for case in cases:
        request = {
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
                json.dumps(request),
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
                prompt_tokens=result["usage"]["prompt_tokens"],
                completion_tokens=result["usage"]["completion_tokens"],
                finish_reason=choice["finish_reason"],
            )
        )
    return ModelRun(suite_id=SUITE_ID, model_id=MODEL_ID, outputs=tuple(outputs))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    options = parser.add_mutually_exclusive_group()
    options.add_argument("--infer-local", type=int, metavar="PORT", help="write raw model outputs")
    options.add_argument("--responses", type=Path, help="score retained model outputs")
    args = parser.parse_args()
    repo = Path(__file__).resolve().parents[1]
    try:
        if args.infer_local is not None:
            if not 1 <= args.infer_local <= 65535:
                raise ValueError("Port must be in 1..65535")
            print(infer(repo, args.infer_local).model_dump_json(indent=2))
        else:
            run = None
            if args.responses is not None:
                run = ModelRun.model_validate_json(_check(args.responses).read_bytes())
            print(json.dumps(evaluate(repo, run), indent=2, allow_nan=False))
    except (HTTPException, KeyError, OSError, TypeError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
