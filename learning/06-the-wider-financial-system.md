# Lesson 6 — The wider financial system

The first five lessons give you enough language to follow TradingBuddy. This
lesson fills in the wider finance and fintech picture needed for FinanceBuddy.

## Banks, brokers, and payment apps are different

A **bank deposit** is a claim on a bank and may qualify for FDIC insurance when
held in an eligible account at an insured bank. A **brokerage account** holds
investments; a stock or ETF is not an FDIC-insured bank deposit. A **payment
app** may be a user interface over several companies and accounts. You must
trace who actually holds the money and which protections apply, rather than
assuming every screen labeled “balance” is the same thing.

This distinction is a fintech design issue: the app's internal balance,
payment processor's status, bank account, and broker ledger can update at
different times. Software needs clear ownership, identifiers, and
reconciliation. [FDIC's deposit-insurance guide](https://www.fdic.gov/resources/deposit-insurance)
and [third-party app guide](https://www.fdic.gov/consumer-resource-center/2024-06/banking-third-party-apps)
explain why account structure matters.

## A company has three core financial views

| Statement | Main question | Simple picture |
|---|---|---|
| Balance sheet | What does it own and owe on a date? | A photograph. |
| Income statement | What revenue and expenses occurred over a period? | A scorecard for that period. |
| Cash-flow statement | Where did actual cash move over a period? | A bank-activity story, grouped by purpose. |

The three relate but are not interchangeable. A sale may appear as revenue
before the customer pays, so income is not identical to cash flow. A company's
annual **10-K** filing includes business, risks, management discussion, and
audited statements. FinanceBuddy's proposed Researcher would preserve the
filing and its publication time, extract source-backed facts, and make them
reviewable before any Investor component uses them.

Start with the [SEC beginner's financial-statement guide](https://www.sec.gov/about/reports-publications/investorpubsbegfinstmtguide),
then [Investor.gov's 10-K guide](https://www.investor.gov/introduction-investing/getting-started/researching-investments/how-read-10-k).
The guides explain reading, not whether a particular company is attractive.

## Inflation, rates, and the economy

**Inflation** is a broad rise in prices over time; it reduces what a fixed
amount of money can buy. **Interest rates** affect borrowing, saving, and how
people compare payments at different times. A central bank's policy can affect
rates and economic activity, but one announcement does not mechanically
determine a stock price. FinanceBuddy might eventually use economic releases
as dated context. A revised macro series with only an observation month is
not proof that those values were known during that month.

Read the [Federal Reserve's monetary-policy explainer](https://www.federalreserve.gov/monetarypolicy/monetary-policy-what-are-its-goals-how-does-it-work.htm)
after the Khan Academy interest lessons. No macro series is currently a
TradingBuddy strategy feature.

## Rules, taxes, and scope

Financial rules depend on jurisdiction, account type, date, product, and
broker. For example, settlement and cash-account restrictions can change how
soon sale proceeds are usable; taxes depend on the transactions and the
person's circumstances. The software should preserve records and mark unknown
rules rather than inventing a universal answer. Current official sources and
qualified advice are needed before a real-money decision.

The later learning map includes insurance, retirement accounts, credit,
derivatives, options, foreign exchange, bonds in depth, portfolio construction,
and taxes. These are valuable financial-literacy topics, but adding their
instruments to TradingBuddy now would change its predeclared experiment.

## Learn more

- [FDIC Money Smart](https://www.fdic.gov/consumer-resource-center/money-smart): structured everyday banking and money lessons.
- [Khan Academy Finance and capital markets](https://www.khanacademy.org/economics-finance-domain/core-finance?t=practice): units on accounting, banking, inflation, and later derivatives.
- [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces): how software can access public company filings and tagged facts.

**Check yourself:** Why might a company report accounting income while its cash
falls? Why should FinanceBuddy store when a filing became available rather than
only the quarter it describes? What would you check before trusting a balance
displayed in a payment app?
