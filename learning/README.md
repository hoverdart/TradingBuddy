# Finance and the Buddy projects: start here

This is a beginner course for understanding money, markets, financial software,
and the two projects in this repository. **You do not need to know any finance to
start.** The lessons are original explanations; [the resource shelf](resources.md)
links to videos and articles from the organizations that publish them.

This folder is separate from `data/` and `research/`. Nothing here is fed to a
trading program, treated as a market signal, or used to choose a strategy.

## Your first 45 minutes

1. Read [Lesson 1: money and investments](01-money-and-investments.md) through
   “Stocks, bonds, and funds” (about 15 minutes).
2. Watch [Khan Academy: what it means to own stock](https://www.khanacademy.org/economics-finance-domain/core-finance/stock-and-bonds/stocks-intro-tutorial/v/what-it-means-to-buy-a-company-s-stock)
   (14 minutes).
3. Read the [five-minute explanation of TradingBuddy](05-building-the-buddies.md#tradingbuddy-in-five-minutes).
4. Try questions 1–4 in [practice](practice.md). Answers are at the bottom; no
   calculator or brokerage account is needed.

## The route through the course

| Step | Read | You should be able to explain… |
|---|---|---|
| 1 | [Money and investments](01-money-and-investments.md) | Cash, debt, shares, bonds, ETFs, risk, and why time matters. |
| 2 | [How trading works](02-how-markets-work.md) | What a broker, exchange, order, quote, spread, and one-minute bar do. |
| 3 | [How to test an idea honestly](03-data-and-evidence.md) | Why data quality, future-information controls, and an untouched holdout matter. |
| 4 | [How financial software stays trustworthy](04-fintech-engineering.md) | Records, permissions, reconciliation, risk checks, and failure handling. |
| 5 | [Build TradingBuddy and FinanceBuddy](05-building-the-buddies.md) | What each product does, what exists now, and what comes later. |
| 6 | [The wider financial system](06-the-wider-financial-system.md) | Banks, statements, inflation, rules, and the larger fintech landscape. |
| Reference | [Glossary](glossary.md) · [videos and articles](resources.md) · [practice](practice.md) | Look up a term, follow a source, and check your understanding. |

At a relaxed pace, do one lesson and its resources per day. MIT's Finance Theory I
videos are an optional deeper course after Lessons 1–2; they are graduate-level
and use 2008 teaching examples, so they are not a source for current rules.

## The short map

```mermaid
flowchart LR
    A[Money and companies] --> B[Stocks, bonds, funds]
    B --> C[Markets and orders]
    C --> D[Historical market data]
    D --> E[TradingBuddy: test a fixed trading question]
    B --> F[Filings and company information]
    F --> G[FinanceBuddy: research and longer-horizon decisions]
    E --> H[Shared records, clock, and risk rules]
    G --> H
```

**Your role now:** learn the concepts and later review the proposed ETF and date
split. You do not need to buy anything or place a trade. The market-data
collector downloads old observations; it does not submit orders. See its
separate collection report for the current run status.

## Source and date policy

The linked sources were checked on September 29, 2026. Finance rules, broker
features, fees, and product documentation can change; follow the live source
before acting on one. Examples in these lessons use made-up prices to teach
mechanics. They are not forecasts or evidence that a strategy works.

The existing [research library](../research/LIBRARY.md) is a deeper, searchable
archive with original PDFs, source records, and rights notes. It is useful once
you have the basics; this course does not copy its licensed content into Git.
