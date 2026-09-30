# Lesson 2 — How a stock trade works

## From a decision to a completed trade

You decide to buy a share. A **broker** accepts your instruction, called an
**order**, and routes it to a place where someone can sell. That place may be an
exchange or another execution venue. An order can be rejected, cancelled,
partly filled, or fully filled. Sending an order is not the same as owning a
share; the actual execution is a **fill**.

```mermaid
flowchart LR
    A[You or a program] -->|order| B[Broker]
    B -->|route| C[Trading venue]
    C -->|fill or no fill| B
    B -->|execution record| A
```

TradingBuddy currently does **none** of this with real orders. Its paper
execution module is a disabled stub. Later phases may simulate the chain using
historical data; that is a model, not proof of what a live order would get.

## A quote is an offer; a trade is an event

Imagine the best visible **bid** is $99.98 and the best visible **ask** is
$100.02. The bid is what a buyer offers to pay. The ask is what a seller offers
to accept. Their difference, $0.04, is the **spread**. Buying immediately at
the ask and selling immediately at the bid would lose $0.04 per share before
other costs, even if the market price did not move.

A **last-traded price** is the price of a completed trade. It is not a promise
that *your* order can trade there. A **market order** seeks prompt execution but
does not lock in a price. A **limit order** states a price boundary but may never
fill. Broker details and order types can differ; read the live broker terms
before any future paper or live phase.

## Why we collect one-minute bars and quotes

A one-minute **bar** summarizes trades during a minute:

| Field | Meaning in a made-up 10:00–10:01 bar |
|---|---|
| Open | Price of the first included trade |
| High | Highest included trade price |
| Low | Lowest included trade price |
| Close | Price of the last included trade |
| Volume | Number of shares traded in the bar |

The bar does not tell us the order of its high and low, what was available at
each instant, or the price our own order would receive. That is why a simulation
cannot simply “buy at the bar's low.” TradingBuddy treats a bar as visible only
after it closes. Historical bars have an assumed visibility time at bar end;
the original data receipt delay is unknown.

**Quotes** record bids and asks. We sample them to estimate spreads and examine
whether a later simulated fill assumption is plausible. Historical quote receipt
times are not established, so quotes are not currently decision inputs in replay.

## Exchanges, feeds, and time zones

U.S. stocks trade across multiple venues. A **feed** is a source of market
observations. Alpaca offers an IEX feed from one exchange and a SIP feed that
consolidates U.S. exchange reporting. The same minute can have different bars
on the two feeds because they include different trades. We label and store them
separately rather than mixing them into one series.

The repository stores timestamps in **UTC**, a standard global time scale, and
also stores the New York **session date**. A trading session is a scheduled
market day; holidays and early closing days matter. “10:00 New York time” changes
its UTC offset when daylight saving time changes.

## Cash, settlement, and corporate actions

After a U.S. stock or ETF trade, **settlement** is the official transfer of
cash and shares. The standard cycle for most such trades is T+1: one business
day after the trade date. A future cash-account simulator must track money that
is available versus money from a sale that has not settled. This lesson does
not decide what a particular broker will permit.

A **stock split** changes the number of shares and price per share without
creating value by itself: two shares at $50 represent the same $100 position as
one share at $100, before other effects. A **dividend** is a distribution from a
company or fund. Vendors may provide raw and adjusted historical prices; the
adjusted series reflects actions according to the vendor's method. TradingBuddy
collects raw, fully adjusted, and split-only bars to check consistency, not to
invent prices or mix the series.

## Watch and read

- **Article:** [Investor.gov, bid and ask](https://www.investor.gov/introduction-investing/investing-basics/glossary/ask-price). Read it before looking at quote data.
- **Article:** [Investor.gov, understanding order types](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins-14). Focus on the difference between price certainty and execution certainty.
- **Article:** [Investor.gov, executing an order](https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work/executing-order). Follow the broker-to-venue path.
- **Article:** [Investor.gov, T+1 settlement](https://www.investor.gov/introduction-investing/general-resources/news-alerts/alerts-bulletins/investor-bulletins/new-t1-settlement-cycle-what-investors-need-know-investor-bulletin). Apply the one-business-day example.
- **Developer article:** [Alpaca, historical stock data](https://docs.alpaca.markets/us/v1.1/docs/historical-stock-data-1). Skim “Data Sources” after you understand quotes and bars.

**Check yourself:** Does seeing a $100 last-traded price guarantee you can buy
for $100? Can TradingBuddy know a one-minute bar's closing price at the start of
that minute? See [practice](practice.md), then continue to [Lesson 3](03-data-and-evidence.md).
