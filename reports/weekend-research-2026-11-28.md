# TradingBuddy research handoff · November 28, 2026

The Huber account test is registered and waiting. The monthly experiment closed historical development as inconclusive on data eligibility. Both historical attribution runs reconcile. All commands below run from the TradingBuddy checkout on `phase-0` with the locked environment.

## 1. Huber account observation

[Protocol and collector/field coverage table](../research/registrations/huber-account-v1/protocol.md) · [Configuration](../research/registrations/huber-account-v1/config.json) · [Data manifest](../research/registrations/huber-account-v1/data.json) · [Timestamped bindings](../research/registrations/huber-account-v1/bindings.json)

The fit matched `ef1114d83db9c32e395bf9beec81690fc3912a6ab8f9481d008f4136a15374f5`. Ten frozen features use the immediately preceding exchange session inside the reservation. The account denominator includes every feature-eligible date, including dates whose later quote comparison is unavailable. There can be at most 124 eligible dates. Each cost has three independently evolving accounts. Each daily trace includes settled cash, unsettled proceeds, held shares and equity; terminal flat accounts continue across the full calendar. The designated primary is 5 bps plus half the frozen spread. The 2 bps run is secondary.

The separate 2:40 p.m. Pacific active-interval collector and 4:05 p.m. evaluator are loaded in the private deployment. Both also run at login, with exit code 0 on the pre-window runs. Extra collection starts December 1 and is capped at 32 MiB of framed uncompressed pages per day, up to 124 dates. The original two snapshots and three windows are due after the November 30 close plus 20 minutes. The observed pre-window counts were 0/0 and 0/0. Queue position, routing and actual fills remain unobserved. A displayed ask is supplementary evidence. The pre-window clarification limits quote-touch counts to the time before inferred fill or expiry. Initial deployment bindings and changed files were preserved privately.

**Collection health and publication**

```sh
uv run --no-sync python scripts/check_forward_coverage.py --include-quotes
launchctl print "gui/$(id -u)/org.tradingbuddy.huber-account-active"
launchctl print "gui/$(id -u)/org.tradingbuddy.huber-account-evaluate"
uv run --no-sync python scripts/huber_account.py
```

The last command publishes at or after **2027-06-01 20:20 UTC**, from the authoritative archive in `~/Library/Application Support/TradingBuddy-forward`. Its output is `data/huber-account-v1/result.json` under that deployment. The scheduled command also runs there. The evaluator returns pending before the deadline. Missing required evidence is recorded at the endpoint. A changed hash prevents a conflicting publication.

Synthetic tests exercised warmup, a missing session and loss of next-session context, pre-active and expired touches, midday protective exit, buying-power rejection, settlement, terminal drawdown, unresolved exit, tie and 19/20 boundaries. Replay publication repeated byte-for-byte and rejected a changed fit and changed inputs. A two-session snapshot fixture exercised real normalization, verification and corrupted-Parquet rejection. A full 126-session synthetic run produced 124 eligible dates, exercised both costs and three arms, and carried a halted account through the final date. The independent cash audit reapplied entries, fees and T+1 credits and rejected an altered daily balance. An interrupted quote request recovered on retry. Oversized diagnostics did not prevent collection on the next date.

## 2. Monthly trend

[Protocol and issuer sources](../research/registrations/monthly-trend-v1/protocol.md) · [Configuration](../research/registrations/monthly-trend-v1/config.json) · [Reservation and provenance](../research/registrations/monthly-trend-v1/data.json) · [Timestamped bindings](../research/registrations/monthly-trend-v1/bindings.json)

The registered opening convention sizes at the completed first minute and executes at the 09:32 ET raw SIP minute open. The development calendar called for 54 monthly decisions. Collection archived all 63 registered requests, including daily histories for all four ETFs, first-session minute marks and NY Fed EFFR. Eligibility checks occurred before portfolio scoring.

| Development check | Finding |
|---|---|
| Execution marks | DBC lacks the 09:32 bar on April 2 and August 1, 2018, and February 1, 2019. Wider single-symbol requests returned bars on either side and confirmed all three gaps. |
| Distributions | 60 vendor records have incomplete or invalid payable dates. The market-data archive omits two SPY quarters. The sponsor comparison found the missing ex-dates of June 15, 2018 and December 17, 2021, and an omitted August 1, 2016 IEF distribution. |
| Timing | 31 corporate-action records have unavailable or late processing dates relative to the ex-date. The May 31, 2017 EFFR fixing carries a revision indicator. |
| DBC entitlements | The vendor lists the same $0.18853 amount on two December 2018 ex-dates. DBC's filing shows a single $0.18853 per-share distribution for that year. [Invesco annual filing](https://www.sec.gov/Archives/edgar/data/1328237/000156459020007544/dbc-10k_20191231.htm) |
| Decision | **Inconclusive.** Zero eligible scored splits. Development exposure weights, reserved metrics, and a final-period exposure comparison are unavailable. The 2022–2025 reserved data were left unopened. |

The issuer evidence can repair part of the actions history. The independent DBC mark failures still prevent the registered development replay. Counting the same distribution twice, crediting cash before payment or substituting the 09:33 bar would change the test. The prospective reservation requires a verifiable calibration before its first decision. Any change to the convention would need a new prospective protocol.

```sh
uv run --env-file .env python scripts/collect_monthly_trend.py development
uv run python scripts/monthly_trend.py development
uv run --env-file .env python scripts/audit_monthly_sources.py
uv run pytest -q tests/test_monthly_trend_research.py
```

The eligibility report is `data/monthly-trend-v1/development-final-eligibility.json`. It binds the raw responses and records each defect. The earlier audit revisions are preserved. Before any real portfolio scoring, the runner added explicit late-action validation, reverified development input hashes at the reserved boundary, and made repeat reserved invocations verify the publication without rescoring. Wider retrievals and the issuer comparison are in `dbc-recovery.json` and `issuer-distribution-audit.json` alongside the report. The synthetic runner exercised all four arms at both costs, froze development weights, rejected changes to them, and checked next-session execution, leap February, an unavailable instrument, ex-date ownership, cash availability, splits, interest and block resampling.

## 3. Historical attribution

[Attribution order and precision](../research/registrations/xlf-attribution-v1/protocol.md) · [Data manifest](../research/registrations/xlf-attribution-v1/data.json) · [Source hashes](../research/registrations/xlf-attribution-v1/source-hashes.json)

| Counterfactual stage | Huber net USD | Change USD | Signed-volume net USD | Change USD |
|---|---:|---:|---:|---:|
| One share, fixed-clock quotes | +2.613595 | — | +5.728105 | — |
| Align opportunities | +2.613595 | 0.000000 | +5.728105 | 0.000000 |
| Size whole shares | +4.346800 | +1.733205 | +16.624160 | +10.896055 |
| Resting entry eligibility and cap price | +2.309285 | −2.037515 | +17.287405 | +0.663245 |
| Protective or scheduled bar exit | −9.993453 | −12.302738 | +5.043530 | −12.243875 |
| Account cost convention | −10.895954 | −0.902501 | +4.858618 | −0.184912 |
| Portfolio constraints and halts | −10.895954 | 0.000000 | +4.858618 | 0.000000 |

All 38 Huber selections and 9 signed-volume selections had matching quote records. Huber closed 37 positions, with 19 protective exits, 18 scheduled exits and one expired entry. Signed volume closed nine. Both reconciliations have zero unexplained residual. The exit-stage change combines stop timing and substitution of the execution bar low for the displayed fixed-clock bid. Earlier stages recompute quantity from their own accumulated capital; the last stage replays risk marks and settlement. Quantities and bar fills are counterfactual. Interactions make these allocations depend on stage order.

On April 9, 2025 the Huber quote reference gained $3.114280 on one share. The account inferred two shares at the $43.94 cap at 14:06 UTC. The protective exit triggered at 14:53 UTC and sold at a modeled $43.0842338053 two minutes later, including $0.02 in sell fees for net −$1.731532. On August 8, 2025 the one-share quote gained $0.008220. The five-share account order expired at its $51.70 cap and contributed zero.

```sh
uv run python scripts/attribute_xlf.py huber
uv run python scripts/attribute_xlf.py signed-volume
jq '.opportunities["2025-04-09"], (.rows[] | select(.session == "2025-04-09"))' data/xlf-attribution-v1/huber.json
```

Each command writes a Markdown summary and machine-readable JSON to `data/xlf-attribution-v1/`. Join `rows` to `opportunities` by session within a strategy. The strategy, opportunity, stage, order and fill keys identify the counterfactual event. The source map gives snapshot paths and hashes, decision, interval and reference times, tape marks and inferred entry/exit evidence. Final account rows include fees, trigger, realized net and settlement. The original historical runner was also executed independently and compared event by event. Reconciliation fails above 1e-20 USD internally, with separate tolerances for published rounding.

Synthetic checks include a missed winner, protective stops that help and hurt, sell fees, a drawdown halt suppressing a later trade, and rejection of an altered endpoint.

## Verification and artifact identity

| Artifact | SHA-256 |
|---|---|
| `research/registrations/huber-account-v1/bindings.json` | `78108edc03e1a4d4bec3b9cf85f9b5de5560341aabcae8a5a71f2fc0dd722b2b` |
| `research/registrations/monthly-trend-v1/bindings.json` | `82a62e911f6fc9720906188318694ba8c356a8fe81bf43f8385612a8ddd87a34` |
| `research/registrations/xlf-attribution-v1/bindings.json` | `2191485d835eca4ee76667166285bb0fe49ce78022e2500d1a2b94ed297f0137` |
| `research/registrations/huber-account-v1/config.json` | `c4ed00e5426e82aed67445493d89718e2595dbbe8e06cdf8d1925f1b1bc40de7` |
| `research/registrations/monthly-trend-v1/config.json` | `9f409e70bdcb3a0b5cdf4195272dc37832ece5887e6a5f9cb1612a3c23870e0d` |
| `data/monthly-trend-v1/development-final-eligibility.json` | `aff527ef84c1e187e88eccf88b2fa4ce32aea07a08f067754cb60ab210215710` |
| `data/monthly-trend-v1/dbc-recovery.json` | `f2df1bf79d6b312dfd82ef6ac31288b3383b1f98f149d7b1c632a2bcfb549846` |
| `data/monthly-trend-v1/issuer-distribution-audit.json` | `d14a8bdc550572acd1efe76661989fcfff70c62ea566e50b081cffea22f051c5` |
| `data/xlf-attribution-v1/huber.json` | `4f7527756afff57b5d2e39e5003211abf97f62f4e84d570a45ea523e4dab19f8` |
| `data/xlf-attribution-v1/signed-volume.json` | `9e98452997e9b34abdc1a0ce931594c88cf230d85e8e49765d277e8fdb501f1a` |
| `data/xlf-attribution-v1/huber.md` | `9e71c2d846e8844acb16e7e60102c9f4816acf0e7b433a5c3fbd3822972bda0a` |
| `data/xlf-attribution-v1/signed-volume.md` | `5f592b33f3c417a5d576ca86aa0a84da35afcd325d35fc17ae280a824aeb3d2f` |

The final checkout passed `uv run ruff check .`, `uv run ruff format --check .` (304 files) and `uv run pytest` (102 passed in 48.94 s, Python 3.12.13). Both historical CLIs reproduced the listed JSON and Markdown hashes on a second run. Monthly eligibility and issuer diagnostics also reproduced. The session used Codex with gpt-6.2-astra. The checkout and the private deployment verified identical Huber registration contents. The disabled paper constructor raised as expected, and both risk and experiment configurations specify `live_enabled: false`.

During rehearsal, early synthetic fixtures had inconsistent numeric types, an incorrect cash-relative expectation and an opening range that did not select the intended halt case. The corrected fixtures now exercise those paths. The monthly archive gaps are outstanding research evidence. The November 30 collection and the June account verdict are pending. Work is local and uncommitted on `phase-0`; credentials, private observations and scheduler plists are outside Git.
