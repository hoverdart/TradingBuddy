import importlib
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path


def test_second_cpi_reviewer_receives_only_visible_sources_and_the_first_answer(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts"))
    evaluator = importlib.import_module("evaluate_cpi_source_review")
    cutoff = datetime(2026, 12, 6, 5, tzinfo=UTC)
    case = evaluator.ReviewCase(
        case_id="receipt-clock",
        claim="The latest CPI observation was published in November.",
        cutoff=cutoff,
        excerpts=(
            evaluator.Excerpt(evidence_id="visible", available_at=cutoff, text="October edition"),
            evaluator.Excerpt(
                evidence_id="future",
                available_at=cutoff + timedelta(microseconds=1),
                text="November edition",
            ),
        ),
    )
    answer = '{"status":"insufficient","citation_ids":[]}'
    received = []

    class Response:
        status = 200

        def read(self):
            return json.dumps(
                {
                    "model": evaluator.MODEL_ID,
                    "choices": [{"finish_reason": "stop", "message": {"content": answer}}],
                    "usage": {"prompt_tokens": 10, "completion_tokens": 4},
                }
            )

    class Connection:
        def __init__(self, host, port, *, timeout):
            assert host == "127.0.0.1" and port == 19281 and timeout > 0

        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/v1/chat/completions"
            received.append(json.loads(body)["messages"])

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(evaluator, "HTTPConnection", Connection)
    gold = evaluator.Judgment(status="insufficient", citation_ids=())
    result = evaluator.run_models([(case, gold, gold)], "first", "second", 19281)
    assert len(received) == 2
    assert result["runs"][case.case_id]["single"]["output"]["text"] == answer
    first, second = (json.loads(call[1]["content"]) for call in received)
    assert first == {
        "claim": case.claim,
        "cutoff": cutoff.isoformat(),
        "excerpts": [{"evidence_id": "visible", "text": "October edition"}],
    }
    assert second == {**first, "previous_review": answer}
