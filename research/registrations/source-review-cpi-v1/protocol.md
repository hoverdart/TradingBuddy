# CPI source-review comparison v1

Test claim review on fifteen fresh CPI questions. The evidence consists
of normalized extracts from three dated BLS Table A editions and one
archived BLS API baseline. The May, June and October figures come from
the registered January–October comparison of manually transcribed
Table A rates against ALFRED. The baseline comes from the three original
BLS API receipts. Admit each extract at its local report publication
time. ALFRED vintage dates encode days. Intraday clocks for the
historical releases remain unknown.
[CPI vintage audit](../../working-notebook.md#e481-check-c29s-core-cpi-figures-against-the-release-day-vintages)

The case list fixes the claim ID, fact fields, asserted value, allowed
source IDs, source clock anchor, cutoff offset in microseconds and gold
verdict with decisive citations. Monthly change, API index level and
latest API month are distinct claim types. The answer key includes
wrong months, editions, series, units and signs, plus two one-microsecond
cutoff cases. A statement about the newest month can be contradicted by
the observed newest month. A missing month's numerical value remains
insufficient. This suite does not include a genuine conflicting pair of
official figures. The older FDIC suite covers that case.

Run the structured lookup, the pinned local Qwen reviewer with the
original evaluation prompt, and that same reviewer with the narrowly
scoped second prompt and its own previous answer. The second call uses
the same visible evidence packet. Run requests sequentially, one case
per call, with the pinned one-slot llama.cpp runtime, 2,048 context
tokens, seed 1, temperature zero, a 96-token generation cap and a JSON
schema. Archive the first complete run of both model arms, including
invalid responses. A transport failure invalidates the run.
[Model and runtime versions](../source-review-synthetic-v1/protocol.md#reproduce)

Score exact verdict and decisive citation set, unsupported approvals,
invalid responses and citations, and aggregate per-call latency and
tokens. The cost of two reviews is the sum of both calls. The sample
measures a fixed set of close-reading cases with shared source extracts.
It supplies descriptive counts for this packet. Open-ended retrieval
and outcomes in financial markets are outside the evaluation.

```sh
uv run python scripts/evaluate_cpi_source_review.py
uv run python scripts/evaluate_cpi_source_review.py --infer-local 19281
uv run python scripts/evaluate_cpi_source_review.py --responses /tmp/cpi-responses.json
```
