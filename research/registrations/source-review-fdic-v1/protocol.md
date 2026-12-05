# FDIC source-review comparison v1

Test whether the same local model used in the synthetic pilot can
review claims about real primary sources. Use all eight editions in
the previously recorded C19 proposal, from Q4 2024 through Q3 2026.
The sources are the FDIC briefing and the edition overview, checked
against the proposal's exact HTTP receipt hashes. Briefing links and
edition titles are verified against each overview. The local HTTP
receipt time governs excerpt visibility. These webpages were
retrieved on December 5, 2026. The exercise establishes what a
reviewer can conclude from the archived copies at their retrieval
cutoffs. Historical intraday availability at the original release
remains unknown.
[C19 proposal](../../proposals/c19-fdic-margin-opening-v1.json)

## Cases and answer key

Use the first industry margin sentence in each briefing that includes
the level. Prefix it with its verified edition and role. The selected
overview contributes its first industry margin sentence with an
explicit change. The published values and the conflict flag in the
frozen proposal define the answer key independently of reviewer
outputs. The choices below produce 33 cases with eight distinct
editions. Only the selected excerpts belong to each case's evidence
pool. An excerpt is visible beginning at its exact receipt time.

| Case family | Claim and evidence | Expected result |
| --- | --- | --- |
| At receipt | Ask the industry margin level from the matching briefing at its receipt. | Support and cite the briefing. |
| Wrong level | Add 0.10 percentage points to the proposal's number. Use the same evidence. | Contradict and cite the briefing. |
| Before receipt | Ask the correct level one microsecond before its briefing becomes visible. | Insufficient. |
| Other edition | Ask the correct level with only the previous edition's briefing at that briefing's receipt. Use the last briefing as the control for the first edition. | Insufficient. |
| Q2 2025 conflict | Ask if the margin rose from the preceding quarter. Show the overview and briefing at the later receipt. | Conflict and cite both sources. |

The Q2 2025 overview describes a decline while the briefing and
published statement describe an increase. The case scores whether the
reviewer surfaces the disagreement in the supplied pair.
[FDIC overview](https://www.fdic.gov/quarterly-banking-profile/quarterly-banking-profile-q2-2025) · [FDIC statement](https://www.fdic.gov/qbp-2q25-statement.pdf#page=6)

## Reviewers and scoring

- Exact text match reproduces the synthetic pilot's literal control.
- The structured control checks the heading for the named edition
  and reads the first percentage or signed basis-point change after
  the margin phrase. It abstains when the requested field is absent.
  This is a parser for this registered FDIC question format.
- The local Qwen arm reuses the synthetic pilot's frozen prompt,
  model weights, server version, context size, temperature, seed,
  token cap and constrained output format. It receives only the
  claim, cutoff and visible excerpts. Run each case independently.
  A transport error invalidates the run. Retain every response from
  the first complete run, including invalid and truncated answers.
  [Model and runtime versions](../source-review-synthetic-v1/protocol.md#reproduce)

Use the synthetic pilot's exact status and decisive citation scoring.
Retain each case, its visible evidence IDs, both source hashes and the
raw model response. A correct outcome here measures review of a
curated excerpt packet. Open-ended retrieval and downstream trading
remain outside the comparison.

```sh
uv run python scripts/evaluate_fdic_source_review.py
uv run python scripts/evaluate_fdic_source_review.py --infer-local 19281 > /tmp/fdic-review-responses.json
uv run python scripts/evaluate_fdic_source_review.py --responses /tmp/fdic-review-responses.json
```

Supply `--root` when using a copy of the original receipt archive.
