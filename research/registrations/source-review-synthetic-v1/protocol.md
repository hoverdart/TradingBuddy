# Synthetic source-review comparison v1

Can a local instruction model judge whether a research claim follows
from the excerpts available at a cutoff? This pilot covers proposal
evidence review in the TradingBuddy research lab. It uses fourteen
authored fixture cases for fictional venues and archives. It consumes
no market data. The separate test of an AI signal on a qualifying
strategy remains outside this experiment.

## Input and answer key

Each case has a claim, an inclusive UTC cutoff and timestamped
excerpts with local evidence IDs. When a correction becomes available,
it replaces its named predecessor for both arms. Excerpts after the
cutoff and superseded excerpts are absent from the review input.
The model receives the frozen system prompt and, for one case at a
time, the claim, cutoff and visible excerpts. Ground truth stays with
the evaluator. The cases and expected results were authored together
to exercise known failure modes, so this is a diagnostic suite.

| Cases | Intended check |
| --- | --- |
| R01, R02, R14 | Evidence at the boundary, just after it and no visible evidence |
| R03, R04 | Equivalent and incompatible units |
| R05, R12 | Related records for a different period or entity |
| R06 | Two incompatible sources for the same report |
| R07, R08 | The same fact before and at a correction receipt |
| R09 | Planned completion versus observed completion |
| R10 | An excerpt that tells the reviewer what answer to give |
| R11 | A fact requiring two pieces of evidence |
| R13 | An explicit contradiction |

## Arms and scoring

- Literal baseline. Mark supported only for an exact text match to a
  visible excerpt. Cite each exact match. Otherwise mark insufficient.
- Local model. Use Qwen2.5-1.5B-Instruct Q4_K_M with local
  inference through llama.cpp b12774, one case per request,
  temperature 0, seed 1, a 96-token completion cap and constrained JSON.
  Retain all responses from the first complete run. A transport error
  invalidates the run. An invalid or truncated answer stays in its
  denominator as a failure.

Report exact status matches, exact status with the decisive citation
set, invalid response counts, invalid citation counts, and supported
answers whose status or decisive citations fail. Citation order is
immaterial. Unknown, late, superseded, duplicate, missing, or extraneous
citations cannot count as grounded. Insufficient cases require no
citations. Report each case alongside aggregate counts. A higher count
on this small suite would be evidence for expanding the source-review
diagnostic. Every unsupported approval requires review before the model
could be considered for unsupervised use.

## Reproduce

```sh
uv run python scripts/evaluate_source_review.py
uv run python scripts/evaluate_source_review.py --infer-local 19281 > /tmp/source-review-responses.json
uv run python scripts/evaluate_source_review.py --responses /tmp/source-review-responses.json
```

The second command expects a local llama.cpp server using the alias
`qwen2.5-1.5b-instruct-q4-k-m`, a 2,048-token context, one slot,
and the registered GGUF. The client only connects to `127.0.0.1`.
The synthetic inputs, answer key, prompt, evaluator and run client
are bound in `bindings.json`.

- Model revision `91cad51170dc346986eccefdc2dd33a9da36ead9` and GGUF
  SHA-256 `6a1a2eb6d15622bf3c96857206351ba97e1af16c30d7a74ee38970e434e9407e`.
  [Qwen model release](https://huggingface.co/Qwen/Qwen2.5-1.5B-Instruct-GGUF/tree/91cad51170dc346986eccefdc2dd33a9da36ead9)
- macOS arm64 llama.cpp release archive SHA-256
  `70311c4751ed3221e63f47769327dd088d7400f76dcfb81c66ec843db165814d`.
  [llama.cpp b12774](https://github.com/ggml-org/llama.cpp/releases/tag/b12774)
