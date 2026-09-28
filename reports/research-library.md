# Public research collection — September 28, 2026

## Open the collection

- [Local review index](../data/research_library/review-20260928T090802Z-bd104d42/INDEX.md)
- [Filterable catalog CSV](../data/research_library/review-20260928T090802Z-bd104d42/catalog.csv)
- [Full provenance catalog](../data/research_library/review-20260928T090802Z-bd104d42/catalog.json)
- [Reading and extraction guide](../research/LIBRARY.md)
- [Source review template](../research/review_template.yaml)

The data links point to local, git-ignored files. They are intentionally unavailable
in a remote clone unless that machine independently collects the sources.

## What is actually present

| Item | Verified amount |
|---|---:|
| Downloaded documents | **108** |
| Downloaded dataset files | **63** |
| PDF pages across downloaded documents | **2,625** |
| Extracted document characters | **4,318,070** |
| Page-aware searchable text chunks | **3,576** |
| Numerical/directory rows | **28,409** |
| Original downloaded source bytes | **53,244,125** (about 53 MB) |
| Cataloged source identifiers | **256** |
| Link-only references, not full-text downloads | **31** |
| Failed downloads | **19** |
| Not attempted after stopping the problematic batch | **35** |

Counts are deduplicated by stable source identifier, preferring successful
snapshots. Original batches and all acquisition attempts remain intact. These
counts are collection evidence, not evidence that every document has been read,
that every extraction is accurate, or that any strategy is supported.

## Contents

**Finance and quantitative foundations: 83 PDFs.** MIT OpenCourseWare contributes
11 Finance Theory I lecture-note files, 28 video transcripts, 23 Mathematics with
Applications in Finance notes, and 21 Investments notes. Topics include securities,
market efficiency, probability, regression, time series, volatility, portfolio
construction, pricing and risk. Original publication/course dates are retained
in titles; old instructional material is not treated as current market guidance.

**Government documents: 25.** Downloaded materials include investor education,
order/execution mechanics, SEC market-structure literature reviews, Treasury/Fed
methodology, BEA definitions, and IRS publications 550, 551, 544 and related tax
pages. Historical documents require a currentness check before implementing rules.

**Numerical datasets: 63 files.**

- 37 annual Treasury nominal yield-curve files, 1990–2026.
- 24 annual Treasury real yield-curve files, 2003–2026.
- Two Nasdaq security-directory snapshots: 5,632 Nasdaq-listed rows and 7,648
  other-listed rows, with vendor creation footer dated September 28, 2026.
- Treasury files contain 15,129 dated rows in total; the 2026 nominal series ends
  September 25, 2026. A Treasury row contains several tenor fields, so row counts
  are not counts of individual yield values.

**Primary-source reading queue: 31 links.** This includes empirical day-trading
papers, backtest-overfitting research, ABIDES/DeepLOB/FI-2010, FINRA guidance,
NYSE/Nasdaq market specifications, Alpaca documentation, and additional data
catalogs. These references are clearly distinguished from downloaded documents.
Full text without a cleared reuse basis was not archived or indexed.

## Preprocessing and verification

Original source bytes, SHA-256 hashes, resolved URLs, retrieval timestamps, and
rights notes accompany each downloaded source. Documents have machine-extracted
text and page-linked chunks, with a local SQLite FTS index. Datasets have original
responses plus separate normalized Parquet files. Missing values stay missing;
no observations are interpolated and no series are blended.

- **342 artifact hashes verified** against saved files.
- Every downloaded dataset's Parquet row count matches its manifest.
- SQLite integrity check passed; indexed row count matches all **3,576** chunks.
- Local searches for order mechanics and regression returned source URLs and
  page citations.
- Representative PDF first-page text was checked; full page-by-page visual QA,
  OCR, equation reconstruction, table extraction, and claim adjudication have
  **not** been performed. Some initial PDF parsing emitted font-encoding warnings;
  fonttools was subsequently installed and pinned. Originals remain available
  for reviewing any affected text.
- **69 offline tests passed**, including the prior scaffold/collection tests and
  new provenance, parsing, search, deduplication and holdout-boundary tests.
- Ruff lint and format checks passed before each commit.

## Access limitations and retries

FRED CSV requests repeatedly timed out or disconnected. The first batch was
stopped, its completed files and failures were preserved, and a small five-series
retry also failed. No FRED values are reported as collected: nine series have
failed attempts and 35 remain unattempted. The direct Treasury feed succeeded
and is separately attributed; it is not relabeled as FRED data.

Several SEC and BLS routes returned 403 responses. One SEC PDF route returned 404.
Two initially stale Investor.gov paths were resolved to current official URLs and
successfully retrieved. No access controls were bypassed. The attempt ledger
preserves these distinctions.

## What can happen next

Start with the reading guide and review template. Extract cited mechanics,
requirements, definitions, and research-method limitations first. Strategy
suggestions require actual reading and the claims-notebook schema; bulk ingestion
is not evidence of a validated claim. `research/claims.yaml` remains empty.

All records are unapproved for experiment use and model training. In particular,
MIT materials carry noncommercial/share-alike terms and may contain third-party
exceptions. Reuse beyond personal review requires the recorded rights review.

This library is independent of the predeclared experiment. Treasury rates are
not equity minute bars, and current symbol lists are not point-in-time historical
membership. No returns, P&L, backtests, indicators, signal hit rates, or strategy
performance have been computed. No symbol or date split has been chosen. Holdout
files and registered hypotheses remain unchanged. The planned SIP/IEX minute-bar
collection still requires Alpaca credentials.

## Reproduce and search

```sh
uv sync --locked
uv run python -m tradingbuddy.research.library search \
  data/research_library/review-20260928T090802Z-bd104d42 \
  '"market order"'
```

The tracked source registry and collection code can create new immutable batches.
All downloaded content, numerical datasets, and search databases remain under
ignored `data/research_library/`. No push or PR was performed.
