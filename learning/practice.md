# Practice without trading or coding

Work these out after the corresponding lesson. The made-up numbers teach
mechanics; they are not market-data results.

## Questions

1. You transfer $200 from your bank to a brokerage account. Did you earn $200?
2. A company has $1,000 in assets and owes $350. What is its equity?
3. You own an ETF containing many energy companies. Are you automatically
   diversified across every part of the economy?
4. What do you own when you buy a company share? What is different about a bond?
5. A quote shows bid $49.98 and ask $50.02. What is the spread per share? Is
   $50.00 guaranteed as your buy price?
6. A 10:00–10:01 bar closes at $50.10. Could a 10:00:30 decision use that close?
7. You submitted a buy order but received no confirmation. Do you know whether
   you own the share? Why would an automatic retry need care?
8. A regular session should have 390 minute bars but has 387. What is missing?
   Should software invent the three missing prices?
9. A company report describes the quarter ending March 31 and was first
   published April 15. Could a March 31 historical decision use it?
10. Why keep a final holdout period sealed until the earlier research is fixed?
11. Why is a source PDF or YouTube claim not automatically a TradingBuddy signal?
12. Which three facts would you want before trusting a historical data file?

## Answers

1. No. You moved your own money between accounts.
2. $650, because $1,000 − $350 = $650.
3. No. It spreads exposure among energy holdings but remains concentrated in
   the energy sector.
4. A share is ownership; a bond makes you a lender with promised payments.
5. $0.04. No: the ask is $50.02, and even that quote can change or lack enough
   shares for your order.
6. No. The closing observation is only known after the minute finishes.
7. No. The order may have filled, failed, or still be pending. A blind retry
   could duplicate a purchase; check order identity and broker state.
8. Three expected observations. No: made-up prices are not historical trades.
9. No. The report was not available until April 15 or later.
10. It provides a later check that was not used to shape the idea. Peeking and
    revising destroys that clean comparison.
11. It may explain or suggest an idea, but it does not establish an exact,
    time-correct, executable rule or show that it works after costs.
12. For example: source/feed, exact time coverage and missing records, and a
    stored version/checksum. The applicable market session and corporate-action
    handling also matter.
