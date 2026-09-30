# Lesson 1 — Money and investments

## The smallest useful picture

A person or business has **assets** (things it owns), **liabilities** (amounts it
owes), and **equity** (what is left after debts):

> Assets − liabilities = equity.

Cash in a bank is an asset to you. A credit-card balance is your liability. If
you own $1,000 of assets and owe $200, your equity is $800. An investment is an
asset acquired with the hope of receiving future cash or selling it later; its
value can fall. A deposit is simply money you add to an account. It is not an
investment gain.

**Cash flow** means money moving in or out over a period. **Wealth/equity** is a
snapshot at one moment. A company can report a profit yet be short of cash if
customers have not paid it; FinanceBuddy will eventually need to distinguish
those concepts when reading company filings.

## Stocks, bonds, and funds

| Thing | What you hold | Main uncertainty |
|---|---|---|
| Stock/share | A small ownership stake in a company | The business and its share price may weaken. |
| Bond | A promise of payments from a borrower | The borrower might fail to pay; market value can change. |
| Exchange-traded fund (ETF) | A share of a fund holding a defined basket of assets | The basket's value changes, and the ETF's trading price may differ from it. |
| Cash | Money available to pay or save | Its buying power can erode with inflation. |

TradingBuddy's initial candidates are ETFs, not individual company shares.
`SPY` is an ETF used only as market context in the current experiment. The plan
does not say an ETF is safe or that its price will rise. FinanceBuddy is broader:
it may later analyze companies, funds, economic information, and portfolios over
longer periods.

**Diversification** means spreading exposure across different holdings. An ETF
can offer some diversification, but a sector ETF can still be concentrated in one
industry. Owning many highly related assets does not remove market risk.

## Why time and interest matter

Interest is the price of borrowing or the payment for lending. If $100 earns 5%
for one year, it becomes $105 before tax and other effects. If the 5% is earned
again on $105, the next year's amount is $110.25. That second $5.25 includes
interest on earlier interest: **compounding**.

**Present value** asks what a future amount is worth today at a chosen discount
rate. At 5% for one year, $105 next year has a present value of $100
(`105 ÷ 1.05`). The chosen rate is an assumption, not a universal fact. This
concept matters more to FinanceBuddy's longer-horizon questions than to the
minute-by-minute TradingBuddy dataset.

## Risk is more than “price goes down”

- **Market risk:** prices move against you.
- **Liquidity risk:** you cannot trade the amount you want at the quoted price.
- **Credit risk:** a borrower fails to pay.
- **Operational risk:** software, data, or a broker behaves incorrectly.
- **Model risk:** a plausible rule fails when used outside the data on which it
  was designed.

A high past return does not establish low risk or a future result. The Buddy
projects therefore measure the data and the system before asking whether a
trading idea has value.

## Watch and read

- **Video:** [Khan Academy, “What it means to buy a company's stock”](https://www.khanacademy.org/economics-finance-domain/core-finance/stock-and-bonds/stocks-intro-tutorial/v/what-it-means-to-buy-a-company-s-stock). Start here for ownership versus lending.
- **Video course:** [Khan Academy, interest and debt](https://en.khanacademy.org/science/core-finance/interest-tutorial/present-value). Watch “Introduction to interest,” “Compound interest,” and “Introduction to present value.”
- **Article:** [FINRA, Investing Basics](https://www.finra.org/investors/investing/investing-basics). Read the introductions to securities and funds.
- **Article:** [FINRA, ETFs and other exchange-traded products](https://www.finra.org/investors/investing/investment-products/exchange-traded-funds-and-products). Focus on what an ETF is and how it trades.

**Check yourself:** If you transfer $100 from your bank into a brokerage account,
have you earned $100? If an ETF owns many technology companies, is it necessarily
diversified across the whole economy? Explain both in your own words before
reading [Lesson 2](02-how-markets-work.md).
