# Lesson 3 — How to test an idea without fooling ourselves

## Start with a question, not a chart

TradingBuddy's research question is whether a *fixed* simple intraday rule can
survive a fair later test after realistic costs. A rule that looks attractive on
old charts may have been picked because those charts were already known. To
learn anything, we must record the rule, data, costs, dates, and comparison in
advance, then resist changing them after seeing the answer.

**A hypothesis** is a testable claim. “A candle looks strong” is too vague;
“after a precisely defined event, use a specified entry, exit, and time window”
can be tested. TradingBuddy's H1 and H2 are registered *ideas*, not proven ways
to make money. Phase 1 never computes their outcomes.

## The data must be suitable first

Suppose a market should have 390 one-minute observations in a regular session
but our file has 388. Two minutes are **missing**. We do not fill them in by
drawing a line between neighboring prices, because that line is not a recorded
trade. The quality report also checks duplicate times, invalid prices, zero
volume, quote problems, feed identity, and adjustments.

The current collection is in **quarantine**: it is stored for checking but is
not approved as replay input. **Coverage** is the share of expected minutes
actually present. A candidate can fail the screen because its data is too
incomplete even if its price history looks interesting.

## Time travel is the central trap

Imagine a bar covers 10:00–10:01 and its closing price is known at 10:01. A
decision stamped 10:00:30 must not see that close. The relevant time is
`available_at`: when an observation could be used. The **replay clock** advances
through old data and releases each observation only after that time.

The same issue appears in FinanceBuddy. A company's report may describe a
quarter ending March 31 but be published weeks later. The quarter-end date is
not the time an investor could have read the report. A data vendor may also
revise old numbers. FinanceBuddy must preserve the source, publication time,
first-seen time, and version before treating a fact as known in the past.

## Three chronological compartments

| Compartment | Simple analogy | Allowed purpose |
|---|---|---|
| Exploration | Practice questions with answers available | Build and debug a fixed idea. |
| Validation | A separate mock exam | Check that idea without tuning it on those answers. |
| Holdout | A sealed final exam | Open once under a declared rule after the earlier report is complete. |

The split dates are chosen from data coverage, not from which dates made a
strategy look good. If we peek at the holdout and revise the idea, it stops
being an untouched final test. The repo guards normal loaders from reading
`data/holdout/` during the earlier work.

## What a fair comparison eventually needs

A **baseline** is a simple alternative used for comparison, such as doing
nothing. A **backtest** is a historical simulation; it is not a live result.
Future Phase 2 reports must consider the bid/ask spread, possible slippage,
fees, missed fills, and whether the same cash could actually be reused. An
apparently good result that ignores these is not a credible result.

We also need to count all ideas tried. Trying 100 rules and showing only the
best one hides the search. This is **selection bias** or **overfitting**: a
pattern may fit old noise rather than a repeatable market effect. A future
positive number, by itself, will not prove a durable advantage.

## Research sources are not all the same data

- Market bars and quotes describe trading activity.
- Company filings describe what a company reported, with filing and publication
  times.
- Economic data may be published later and revised.
- A video or article can teach a concept or suggest a claim; it does not verify
  that the claim works in TradingBuddy's data.

The separate `research/` archive has books, course notes, documents, and data
with source records. Those materials are for learning and review, not automatic
strategy inputs or training labels.

## Watch and read

- **Video course:** [MIT OpenCourseWare, Finance Theory I](https://ocw.mit.edu/courses/15-401-finance-theory-i-fall-2008/pages/video-lectures-and-slides/). After the basics, watch “Risk and Return,” “Portfolio Theory,” and “Efficient Markets.” These are advanced, older lectures for concepts rather than current rules.
- **Article:** [FINRA, day trading](https://www.finra.org/investors/investing/investment-products/stocks/day-trading). Read for the risks and account context, not as a strategy tutorial.
- **Project guide:** [TradingBuddy implementation plan](../TradingBuddy_Implementation_Plan.md), especially §§0.1, 2, 5–6. Its later-phase sections are a roadmap, not work currently running.

**Check yourself:** A company filed a report on April 15 covering the quarter
ending March 31. Could a March 31 decision use that report? Why does a missing
10:03 bar matter even if 10:02 and 10:04 bars exist? Then read
[Lesson 4](04-fintech-engineering.md).
