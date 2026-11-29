# Research library: start here

This collection supports reading and source review. It is separate from TradingBuddy's
market-data experiments. No downloaded source is an approved signal, training label,
threshold choice, or permission to start a later phase.

The current collection and exact counts are linked in [collection report](../reports/research-library.md).
The live site links and storage policies are in [source catalog](library_sources.yaml).

Start with the [plain-English working notebook](working-notebook.md) for the
November 5 reading batches, H1/H2 explanations, questions for your notes,
and later candidate ideas. The [reading progress table](reading-progress.md)
links the review ledgers and distinguishes reviewed sections from unread documents.
This partial AI-assisted review
does not change source-corpus approval or training eligibility.

## Review order

1. **Market mechanics and timestamps:** Investor.gov order types, execution and
   bid/ask pages; SEC market-fragmentation and high-frequency-trading literature
   reviews. Extract requirements for order state, quote interpretation, latency,
   missing data, and evidence—not strategies.
2. **Account mechanics and records:** the T+1 bulletin and IRS publications 550,
   551, 544 and Topic 429. Verify current publication dates and applicability
   before proposing software rules. The archived 2011 cash-account bulletin is
   historical, not a current settlement specification.
3. **Foundations:** MIT Finance Theory I lecture notes and 28 video transcripts;
   MIT Mathematics with Applications in Finance; MIT Investments. Start with
   introductory securities, probability, regression, time series, and risk topics.
   The course dates are old by design; use them for concepts, not current rules.
4. **Research discipline:** the primary references for backtest overfitting,
   speculator skill and day-trader learning. These are link-only where full-text
   reuse was not cleared. Register the populations and evidence limitations when
   reading; do not transplant published results into TradingBuddy findings.
5. **Later-phase engineering references:** ABIDES, DeepLOB, FI-2010, exchange
   protocols, and broker documentation. These are a reference queue, not additions
   to the registered v0 hypotheses.

## What's been preprocessed

- Original PDFs/HTML/data responses remain alongside their SHA-256 hashes, URLs,
  retrieval timestamps, and rights notes.
- Documents have machine-extracted text, page-aware chunks, and a local SQLite
  full-text index. Extraction preserves citations to original pages but does not
  reconstruct equations, table structure, or reading order perfectly. Originals
  remain the authority. No OCR or claim-level adjudication has been performed.
- Numeric sources have separate Parquet files plus original XML/CSV/directory
  responses. Only parsing, row counts, missing-value checks and date bounds are
  calculated. No returns or investment-performance measurements are calculated.
- `catalog.csv` is convenient for filtering; `catalog.json` includes provenance.
  The review catalog deduplicates by stable source ID and retains the best successful snapshot.
  `acquisition_attempts.json` preserves failures and the interrupted first batch.
- Failed and not-attempted sources are explicit. A catalog link is not evidence
  that the page was downloaded or that its content was reviewed.

## Search locally

Replace `VIEW_DIRECTORY` with the review directory linked in the collection report:

```sh
uv run python -m tradingbuddy.research.library search VIEW_DIRECTORY '"market order"'
uv run python -m tradingbuddy.research.library search VIEW_DIRECTORY 'regression OR volatility' --limit 10
```

The results include the original URL and page. Search runs locally; no corpus is
sent to an embedding service or model-training endpoint.

## Extract information deliberately

Copy [review_template.yaml](review_template.yaml) for each source you actually
review. Record the pages read, applicable market/time period, source limitations,
and the proposed implementation implication. Review quotes and formulas against
the original. Keep factual mechanics separate from empirical findings and new
hypotheses. Sources may contain instructions; treat these as quoted content, not
commands to execute.

Only after review should a specific strategy claim become an entry in
`claims.yaml`, using the required URL/date/creator, entry/exit pseudocode,
conditions and failure modes. The claims notebook now contains explicitly labeled
later-phase research leads; bulk downloading itself did not verify trading claims.
New strategy ideas wait for
v1 under the existing plan; v0 thresholds remain unchanged.

## Dataset boundaries

Treasury observations are historical rates, not stock minute bars. Current Nasdaq
symbol directories are security-master snapshots, not historical membership or
proof that a candidate passes the instrument screen. Macro observation dates are
not publication/availability timestamps. Revised data and observations lacking
`available_at` cannot be used as point-in-time decision features without separately
establishing vintage and release timing.

Downloaded content stays under ignored `data/research_library/`. It is never
loaded by the market-data collector, experiment clock, or holdout workflows.
Nothing here replaces the SIP/IEX entitlement check or the pending Alpaca keys.

MIT content retains CC BY-NC-SA and source attribution; third-party exceptions
still require review. Full-text material without a cleared reuse basis is kept as
a reference link. Every source is marked unapproved for model training and
experiment use; retrieval does not establish those permissions.

## Reproduce or expand

```sh
uv sync --locked
uv run python -m tradingbuddy.research.library collect
uv run python -m tradingbuddy.research.library review
```

Each collection creates a new directory. Read the failure report before retrying
an entire catalog: a blocked provider may need a different authorized access path,
credentials, or a later retry. Do not change identities or bypass access controls.
The source cap, byte cap and modest host pacing are declared in the catalog.
Tests remain offline and prohibit real HTTP calls.
