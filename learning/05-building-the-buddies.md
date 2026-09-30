# Lesson 5 — What we are building

## TradingBuddy in five minutes

TradingBuddy asks a narrow research question: can a small, fixed intraday
trading rule hold up in a careful historical and later forward test? “Intraday”
means within a market day. Today the project is at the **data and replay**
stage. This stage collects old one-minute records for a declared ETF candidate
list, checks whether those records are trustworthy, and prepares a clock
that reveals only information available at each past moment.

It does **not** know a profitable strategy, place orders, run a live account,
or calculate strategy results in Phase 1. The current `live_enabled: false`
setting and a paper-order stub enforce that boundary.

The planned steps are:

| Phase | Plain-language goal | What you will see |
|---|---|---|
| 0 — contract | Write down the question and safety rules. | Config files and empty claims notebook. |
| 1 — data and replay | Gather old observations, check them, choose one ETF by a rule fixed in advance, and protect future-test dates. | Quality report, candidate screen, date proposal, replay clock. |
| 2 — simulation | Test the registered ideas with a pretend cash account and conservative execution assumptions. | Traces, accounting checks, and comparison reports. |
| Later — shadow/paper | Observe live conditions and, only after new gates, connect to a broker paper environment. | Separate operational evidence and reconciliation. |

The data is kept in **quarantine** until reviewed. Then we propose three date
periods: exploration, validation, and an untouched holdout. You review the
candidate ETF and dates before they are frozen. A screen chooses based on price,
spread, completeness, listing, and liquidity—not on which ETF made the most
money in an old simulation.

## FinanceBuddy in five minutes

FinanceBuddy is the longer-horizon project. Its proposed **Researcher** would
read dated company filings and other allowed sources, preserve exact citations,
and produce claims that can be checked. Its proposed **Investor** would make
versioned, reviewable portfolio decisions. Both would use shared event records,
time controls, risk checks, and an audit trail. The plan is a roadmap, not a
statement that those agents or a broker connection already exist.

The projects ask different questions. A minute-by-minute ETF rule does not
automatically help make a months-long company investment decision. Sharing
software contracts is useful; sharing an unproven strategy would not be.

## Where the pieces live

| Path | Plain meaning |
|---|---|
| [`configs/experiment_v0.yaml`](../configs/experiment_v0.yaml) | The proposed experiment; symbol and dates are still unresolved until review. |
| [`configs/instrument_screen_v0.yaml`](../configs/instrument_screen_v0.yaml) | The rule for choosing an ETF without looking at strategy outcomes. |
| [`src/buddycore/`](../src/buddycore) | Shared event definitions and clock. |
| [`src/tradingbuddy/data/`](../src/tradingbuddy/data) | Collector, quality checks, guardrails, and replay loader. |
| [`data/quarantine/`](../data/quarantine) | Local, ignored market-data snapshots awaiting review. |
| `data/holdout/` | Reserved location for sealed final-test data after approval; it has not been created. |
| [`research/`](../research) | Source library and future idea notebook, separate from market data. |

The data directories are ignored by Git. Someone cloning the source code will
not automatically receive the market data or your `.env` credentials.

## One example from start to finish

Suppose a made-up ETF had a 10:00–10:01 bar. Its price summary is unavailable
to a 10:00:30 decision. At 10:01 or later, after the bar is complete, a replay
can show it. If that minute is missing or invalid, the loader blocks the whole
session instead of pretending it knows the price. If all approved data passes,
Phase 2 could later ask whether a precisely registered rule would have proposed
an action. That proposal would still need a risk check and a conservative
simulated fill model. It would not become a real order.

## What you will be asked to review

1. **Data quality:** Were enough expected minutes present? Did prices and quote
   records pass the checks? What did the vendor not provide?
2. **ETF screen:** Which candidates passed each *predeclared* criterion? Unknown
   evidence stays unknown. A candidate with a pending structural change cannot
   be called a clean pass.
3. **Dates:** Which sessions belong to exploration, validation, and holdout?
   Were they chosen using coverage only?
4. **Approval:** Do you accept that specific ETF and split for the frozen
   experiment? Until then, nothing is promoted from quarantine.

If a term in those reports is unclear, use the [glossary](glossary.md). You can
ask for any report to be translated into ordinary language before approving it.
