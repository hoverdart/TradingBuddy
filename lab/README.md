# TradingBuddy research workspace

[Open Today](http://127.0.0.1:8765) on this Mac. Today shows the latest completed review, draft theses, source gaps and older digests. The first release ends at reviewable research. Strategy testing, proposals for execution, account access and order submission are outside the application.

## Using Buddy

- **Ask Buddy** accepts questions about initial and continuing claims, core CPI and bank margins. Ask “Show me the latest jobless claims figures” for a deterministic answer. Open an answer or thesis and choose **Ask a follow-up** to explore a mechanism or a counterargument. A follow-up carries the previous question and note as context and checks the latest edition again. Answers that interpret evidence are tentative. Use Sources for earlier editions.
- **Research** separates candidate hypotheses, review tasks and user questions. **Memory** searches the experiment catalog, attempts and verdicts. Report entries contain names and hashes only. A reference to an existing proposal has no special authority.
- **Sources** distinguishes source fields, consistency checks, the discovery inbox and coverage. Follow linked records and earlier revisions to inspect receipt hashes, source links and availability. A discovery result has no permission to become a verified field. Opening a publisher link leaves the local app.
- **Theses** shows draft interpretations with the strongest alternative, falsifier and next check. The release panel shows verified values separately from model prose. Claims comparisons retain the distinct week endings and use each revised prior count. A new edition, protocol change or conflict can suspend a thesis. **Challenge this draft** records a local objection and removes the draft from the active count. The objection survives unchanged cycles. **Withdraw objection** restores the exact interpretation if its evidence and review rules still match. Retired revisions are read-only. **Activity** records attempts, invocations and job outcomes, including failures.
- **Settings** controls public discovery, private ranking terms, public search keywords, issuer CIKs and limits. Pause prevents new work. Work already underway checks pause between steps. An in-flight request can finish. Removing a watch stops monitoring it and retains its history.

## Data flow

1. `buddy.evidence.catalog` imports identities from the existing repository catalog with private experiments excluded. Re-run `sync` after changing the research catalog. It skips report bodies as evidence. Independent installation avoids changing the root dependency lock.
2. `buddy.discovery` rotates one public query per New York date and checks the first ten search results from each of Crossref and OpenAlex. It also checks Federal Reserve news and working papers, FDIC profile links, DOL and BLS. Optional SEC submissions cover the two repository issuers and additional CIKs, up to twenty recent links per issuer. This is bounded discovery. Feed coverage and failures are logged. Titles and links stay unverified. A match to an existing lead creates a question about the original source. Screening does not establish what a paper found.
3. `buddy.evidence.releases` uses the existing read-only publisher receipt readers in the forward archive. Direct DOL and BLS observations retain content-addressed bodies. The dated DOL PDF must also pass its 8:30 a.m. New York release clock. Only relative timing and directions go to the model for the claims analysis. Conflicting values for one edition are preserved. Later editions remain distinct. The lab does not collect market data or inspect the training, validation or holdout datasets.
4. `buddy.validation` compares weekly changes with revised prior counts for both claims series, recomputes the BLS monthly figures from adjacent indexes and checks FDIC direction against the stated basis point change. These are source consistency tests. They cannot establish a causal mechanism, predictive value or investment suitability. The latest incomplete edition stays incomplete. No missing input is interpolated.
5. `buddy.research` gates model calls on the review rules, lead, normalized question, interactive or reviewed scope, status and semantic field identities. New receipt timestamps, formatting changes and repeated requests with the same normalized wording do not justify another review. A genuinely new edition, value, scope or rules version can reopen one. Bump `RULES` for a substantive change in the review protocol. Freeform paraphrases can still form different questions. There is no automatic promotion from a similar title or a model suggestion.
6. A fresh thesis needs a researcher pass and a separate skeptical pass through the same local model. The reviewer issues a structured accept or revise decision. A revision request is recorded and fed into the next bounded round. A final objection withholds the thesis and stores a verdict so repeated cycles skip inference until the evidence or protocol changes. An unavailable model or malformed output remains an incomplete attempt. Check **Memory → Verdicts** for the objection and follow its review links. Structured output validation checks fields and citation membership. Deterministic checks run independently of the model. The reviewer can share the first pass's blind spots. Citation membership alone does not prove that every sentence follows from a source. A one-off answer cannot satisfy the thesis review. No model receives tools, raw discovered pages or credentials.
7. `buddy.journal` uses SQLite WAL, FTS5, immutable event revisions, parent edges and transactional work reservations. Each event records UTC availability and its New York session date. The local ingestion time is conservative for historical observations. The API supports a timezone-aware `at` cutoff on record listings. The browser shows current records by default. A process lock serializes work. The next worker marks interrupted jobs and reservations before resuming. Each key allows at most three attempts including interruptions. Inspect exhausted attempts before changing any review rules.

## Local runtime

Use Python 3.12 through uv, Node with npm and an Apple Silicon Mac. From the repository root, a fresh install uses the following commands.

```sh
cd lab
uv sync --frozen
(cd web && npm ci && npm run build)
uv run --frozen python manage.py model
uv run --frozen python -m buddy sync
uv run --frozen python -m buddy cycle
uv run --frozen python manage.py install
```

The model command downloads and verifies the pinned [llama.cpp build](https://github.com/ggml-org/llama.cpp/releases/tag/b12774) and [Qwen3-14B Q4_K_M](https://huggingface.co/Qwen/Qwen3-14B-GGUF). Expect about 9 GB for the weights. The server starts on demand on a random loopback port with a temporary key and shuts down after the job. The provider interface is `buddy.model.Provider.reason`. An alternative local implementation must honor the request and response contract. There is no remote inference fallback.

Installation copies a runtime snapshot under `~/Library/Application Support/TradingBuddy-research/releases`, runs a supervised cycle there and checks archive coverage before loading two per-user agents. Rebuild the client and repeat installation to deploy source changes. Prior releases are retained. Runtime state, receipts, logs and the private SQLite journal live outside the checkout. The directory is restricted to the current user. Local processes with loopback access can use the workspace. Prompts and completions persist in the journal, so keep secrets out of questions. The API omits these raw payloads.

The browser agent serves `127.0.0.1:8765`. The daily agent runs at 16:00 Mac local time, currently Pacific, while the user is logged in. Keep the system time zone Pacific for the intended schedule. A scheduled invocation waits up to five minutes for another job. The latest due Pacific slot gets one digest, including a partial one. A manual cycle is separate. Limits default to 45 minutes of work, 20 references screened, 30 model calls and three review rounds per attempt. Time limits are checked between stages. A digest lists gaps even if earlier evidence is reusable. Neither notifications nor paid services are configured.

The optional private file `~/Library/Application Support/TradingBuddy-research/sec-contact` holds a single contact email for the SEC request header. Leave it absent to disable EDGAR. Only a public watch term goes into the external academic query rotation. Private watch terms and Ask Buddy prompts remain local. Public feeds are fixed, redirects are disabled and the worker never follows a discovered link.

```sh
# From lab/
uv run --frozen python manage.py status
uv run --frozen python -m buddy status
uv run --frozen python -m buddy pause
uv run --frozen python -m buddy resume
uv run --frozen python -m buddy ask --question 'What changed today?'
# Remove the two research agents and preserve local memory.
uv run --frozen python manage.py uninstall
```

Use `python -m buddy serve` from the lab environment for foreground operation when the installed service is stopped. To investigate a failed daily job inspect `daily.err`, `daily.log` and Activity. For a consistent backup use SQLite's backup API and copy the objects directory. Protect backups like the original journal.

## Verification

```sh
# Repository root
uv run ruff check .
uv run ruff format --check .
uv run pytest
cd lab
uv run --frozen python -m pytest checks -q
cd web
npm run build
npx playwright install chromium
npm test -- --workers=1
```

Use `TB_CHROMIUM` to select an existing Chromium executable. Browser tests run on a temporary journal. Offline fixtures cover source arithmetic, conflicts, exact-question reuse, failure recovery, API restrictions and scheduling. The four-repeat control exercises eight fake provider calls in four fresh journals and two with persistent memory. It measures redundant work only. Real-model checks and observed launchd invocations are separate operational evidence.

## Deferred handoffs

The only current output for downstream review is a draft with an immutable thesis ID, evidence and check IDs, edition, basis hash, alternative explanation, falsifier, horizon and reopening condition.

| Later boundary | Required inputs and rejection conditions |
| --- | --- |
| Thesis to structured proposal | Bind the exact thesis revision and approved protocol, universe, data entitlements, availability cutoff, rationale, expiry and constraints. Reject superseded evidence, missing fields or missing human approval. Unknown values remain unresolved. |
| Proposal to deterministic risk review | Bind proposal hash, independent policy version, point-in-time portfolio snapshot and limits. Require a reproducible decision, explicit rejection reasons and expiry. Only a separately authorized risk component could issue approval. |
| Risk review to execution | A future executor would need independent authorization, exact matching unexpired hashes, an idempotency key, a kill switch and reconciliation. No route, credential, order object or approval token is produced here. |

These interfaces are design notes for a later phase. The existing disabled trading configuration and raising paper stub remain unchanged.
