# TradingBuddy research notebook: understanding and challenging our ideas

Started November 5, 2026. Updated November 21, 2026. This is a working notebook,
with space for your own notes. [Batch 3](#9-reading-batch-3-what-the-data-can-tell-us)
explains the market data we're gathering now.

**Where we stand:** we have two testable ideas, not two established trading
advantages. We are learning their mechanics and improving their specifications.
No market-data analysis or model training was performed for this notebook.

## How to use this notebook

Read sections 1–3 first. Then take one lesson card at a time. Add your questions
under “Your notes”; leave the source and review-status lines intact so we can
distinguish your thinking, my interpretation, and the original author's work.

Labels used throughout:

- **Definition:** explains a term or the current project specification.
- **Hypothesis:** a statement we would need to test; it can be wrong.
- **Design question:** a detail still requiring a decision before testing.
- **Later candidate:** an idea for a separately registered future experiment.
- **Source limitation:** what the material does not establish.

Published studies are used here for definitions, methods, and limitations. This
Phase 1 notebook does not reproduce returns, backtest results, hit rates, or
indicator-performance findings, including from outside studies. It does not
change the current hypotheses, thresholds, screen, or dataset splits.

## 1. The vocabulary we need first

| Term | Plain-English meaning |
|---|---|
| Stock | A share of ownership in a company |
| ETF | A fund whose shares trade on an exchange; its holdings can be broad or concentrated |
| Price bar / candle | A summary of a time period: opening, highest, lowest, closing price, and usually volume |
| Volume | Shares traded during the period; each trade has a buyer and seller |
| Bid / ask | A quoted buying price / selling price; the best available quotes can change quickly |
| Spread | The difference between the best ask and best bid |
| Liquidity | How readily you can trade an amount without a large price concession |
| Momentum / continuation | The hypothesis that a movement tends to keep going over a specified horizon |
| Reversal / mean reversion | The hypothesis that a movement turns back toward a specified reference |
| Volatility | How much a price fluctuates; it does not specify the direction |
| Signal | A precise rule that identifies a possible action; it is not evidence of an advantage |
| Fill | An actual or simulated execution of an order |
| Slippage | The difference between the assumed/reference price and the executed price |
| Benchmark / control | A comparison that helps tell whether our extra rules contribute anything |
| Leakage | Giving a historical decision information that would only become available later |
| Overfitting | Adapting a rule to the quirks of the observations used to design it |

Sources for ownership/funds and execution vocabulary: lesson cards E1–E5 below.
Continuation and reversal are research concepts; the definitions do not assert
that either describes our ETF at any particular moment.

**Your notes:**

- Terms I want explained again:
- My example of a bid and an ask:

## 2. Idea H1: opening-range breakout

### What are we asking?

**Hypothesis:** after price closes above the highest price from the opening
30 minutes, might an upward movement continue over a short, fixed period?

This is a continuation idea. Its opposite is not automatically “sell short”; our
current account model permits buying or staying in cash only.

### A made-up example, without trading outcomes

Imagine the highest observed price between 9:30 and 10:00 Eastern is $100.
A later completed one-minute bar closes at $100.10. That may meet the price
part of the breakout condition. We would still need the registered filters,
data-quality checks, time window, and risk checks. The decision cannot use that
bar until it has ended and become available. A fill would require a later
eligible observation; $100.10 is not a promised purchase price.

This example explains a condition only. It is not a historical trade or result.

### Why might somebody think it makes sense?

Possible explanations, **not established causes in our data**:

- New information may take time to be reflected in trading decisions.
- A large institution may spread an order across time instead of trading all at once.
- Crossing a widely watched level may activate other participants' orders.

There are equally plausible competing explanations: the price crossing might
be a brief fluctuation, the buyers might already have finished, or a new event
might reverse the movement. A convincing story is a reason to ask a question,
not a reason to assume the answer.

### What the name hides

“Opening-range breakout” describes a family of rules. A rule based on distance
from the opening price is different from a rule based on the first half-hour's
highest price. A brief touch is different from a completed close above a level.
An entry immediately on crossing is different from our later-observation entry.

Holmberg, Lönnbark, and Lundström's 2013 paper studies an ORB formulation in
crude-oil futures. The accessible publisher excerpt describes threshold crossings
and an older futures sample. That is a related research method, not a direct
replication of our 30-minute sector-ETF rule. Full-paper access attempts failed;
the exact protocol and cost treatment have not been reviewed here. [R1]

### Details we must settle

| Question | Why it matters | Current status |
|---|---|---|
| What does “crosses” mean when the previous close equals the boundary? | Prevents two programmers building different rules | Needs an explicit boundary convention |
| What if the first post-range close is already above the level? | Distinguishes a crossing from simply remaining above | Needs an explicit initial-state rule |
| Which volume filter and market filter? | Each adds another condition and possible source of leakage | Unresolved in configuration |
| How long is the holding horizon? | Defines what continuation means | Unresolved |
| Where is the stop, and which exit wins if several apply? | Completes the strategy rather than just its entry | Unresolved |
| Can we re-enter after an exit? | Changes the number and dependence of decisions | Needs explicit registration |
| What if a minute in the opening range is missing? | We do not know the true observed range from our feed | Reject incomplete decision data; never invent a bar |

A proposed implementation interpretation is to construct the range from bars
starting at 9:30 through 9:59 on a normal session, all available by 10:00, and then
evaluate subsequent completed bars. Exact boundary and availability conventions
must be frozen before implementation; this notebook does not select them.

### How the idea could fail

The crossing can reverse; a later entry can be much more expensive than the
trigger; the spread can widen; missing data can create a false boundary; or the
rule can depend on one unusual market environment. These are future failure
categories to record, not findings from our dataset.

**Your notes:**

- Explain this idea in my own words:
- Why might a crossing fail to continue?
- Which unresolved detail surprised me?

## 3. Idea H2: lower-wick rejection

### What are we asking?

**Hypothesis:** when price falls during a five-minute period but finishes near
that period's high, might the recovery continue briefly afterward?

The word “rejection” is a trader's interpretation. What we directly observe is
a shape in recorded prices. We do not directly observe traders' intentions.
The informal “John Wick” name is not a scientific definition or a verified source.

### Read a candle without a story

For a completed candle with opening price O, highest price H, lowest price L,
and closing price C:

```text
Body        = absolute value of C − O
Lower wick  = smaller of O and C, minus L
Upper wick  = H minus larger of O and C
Range       = H − L
```

These are definitions, not calculations on downloaded observations. The current
configuration requires the lower wick to be at least twice the body and at least
60% of the range, with the close in the upper third. It also requires the low to
be at or below session VWAP and a still-undecided minimum-range condition.

```text
              highest price
                   │
             ┌─────┴─────┐
             │   body    │  opening and closing prices bound the body
             └─────┬─────┘
                   │
                   │        lower wick
                   │
               lowest price
```

The drawing is schematic, not a qualifying candle or actual market observation.

### What is VWAP?

Volume-weighted average price gives more influence to prices where more shares
traded. **It is an average of observed transactions, not a guarantee of fair
value or a price the market must return to.** With minute summaries, we must
specify whether to use a vendor's within-minute VWAP or an approximation from
bar prices. Different constructions are not interchangeable. The current
feature module does not implement this choice.

### Possible explanations and counter-explanations

Our interpretation might be that selling pressure temporarily exhausted itself
or that buyers absorbed the selling. But a wick could also reflect a brief
trade at an extreme price, a spread effect, or a pause in a larger downward move.
The candle does not prove that a large buyer appeared, stops were deliberately
“hunted,” or anyone manipulated the price.

### Details we must settle

- Build each five-minute candle from five complete, consistently aligned
  one-minute bars from one feed. All five must be available to the decision.
- Define the minimum-range percentile, its lookback, and its warmup requirement.
  Compare with previously available ranges, not a full day's future distribution.
- Decide how to handle a zero body, a zero range, equalities, and price rounding.
  A zero body alone should not make a meaningless tiny candle informative.
- Define session VWAP precisely and state whether it includes the completed
  candidate candle. It must exclude every later observation.
- Fix the stop offset, holding horizon, entry timing, re-entry, and exit precedence.
- Decide what happens if the next eligible entry observation is already below
  the planned stop. Do not assume entry at a price that is no longer available.

All unresolved choices remain unresolved; these notes are not config defaults.

### What the literature can and cannot tell us

Marshall, Young, and Rose (2006) study mechanically defined candlestick rules
on daily DJIA-component observations from 1992–2002, using a bootstrap method.
Lu, Chen, and Hsu (2015) explicitly examine how trend definitions and holding
rules change a candlestick experiment. I inspected indexed publisher abstracts
and excerpts, not their full papers. Their empirical outcomes are not reproduced
in this Phase 1 notebook. Neither source establishes our exact five-minute,
VWAP-conditioned ETF hypothesis. [R2, R3]

The lesson is methodological: the candle, context, and exit rule all need a
definition. We cannot borrow a familiar pattern name and treat it as evidence.

**Your notes:**

- What can a candle tell me directly?
- Which story am I tempted to attach to it?
- What extra observation would help distinguish that story from alternatives?

## 4. Lessons from the educational documents: first reading batch

These are short original explanations, not copied lecture notes. “Read” means
AI-assisted review of the recorded text/sections, not human adjudication or a
claim to have checked every figure or equation. Exact coverage and source hashes
are recorded in [the first review ledger](reviews/2026-11-05-first-pass.yaml).

### E1. What owning a stock means

**Source:** Andrew W. Lo, MIT 15.401, Equities, Fall 2008, PDF pages 3–4 and 7–12.
[Original lecture](https://ocw.mit.edu/courses/15-401-finance-theory-i-fall-2008/1aea40b063cad5a335e980ecf30d84b7_MIT15_401F08_lec07.pdf).

A stock is ownership in a business. Valuation asks what future payments to
owners might be worth today, allowing for uncertainty and waiting. Changing
assumptions about growth or risk changes that estimate. This is different from
asking whether the next five minutes will move upward.

**Project implication:** FinanceBuddy may eventually examine businesses and
evidence about their future. TradingBuddy's candle rule does not do that.
Neither approach can silently claim the other's justification.

**Limit:** the course is historical. Formula images are imperfectly extracted;
no equation reconstruction or old market-structure claims are adopted here.

**Your notes:** Why can a good business still be an unattractive purchase price?

### E2. Finance is about choices through time under uncertainty

**Source:** Andrew W. Lo, MIT 15.401, Introduction, Fall 2008, pages 4–16 and 18.
[Original lecture](https://ocw.mit.edu/courses/15-401-finance-theory-i-fall-2008/6445d784e4bacb5a5b0fee96716bc084_MIT15_401F08_lec01.pdf).

Finance includes deciding what something is worth and deciding what to do with
it. Timing and uncertainty complicate both. A sound decision needs an objective,
observations, and assumptions; more mathematics cannot rescue the wrong question.

**Project implication:** separate our observation (“price crossed a level”),
hypothesis (“it might continue”), and action (“a risk-approved proposal”).

**Your notes:** Is my goal learning software, testing a claim, or managing savings?

### E3. Orders and quotes are different from chart prices

**Sources:** SEC Investor.gov, [Types of Orders](https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work/types-orders),
[Executing an Order](https://www.investor.gov/introduction-investing/investing-basics/how-stock-markets-work/executing-order),
and [Ask Price](https://www.investor.gov/introduction-investing/investing-basics/glossary/ask-price).
Archived main text reviewed; Types of Orders also opened live on November 5.

A market order requests immediate trading without fixing the execution price.
A limit order restricts price but can remain unfilled. A stop order becomes a
market order after its trigger. Quotes are offers to trade, whereas a candle
summarizes past transactions. Routing and time affect the eventual execution.

**Project implication:** a chart touching our desired price is insufficient to
promise a simulated fill. A stop price cannot promise the eventual sale price.

**Your notes:** Which matters more for a given order: price restriction or speed?

### E4. An ETF is a container; inspect what is inside

**Source:** SEC Investor.gov, [Exchange-Traded Funds](https://www.investor.gov/introduction-investing/investing-basics/investment-products/mutual-funds-and-exchange-traded-2),
archived sections on definition, diversification, costs, and trading versus NAV.

An ETF holds investments and sells shares representing interests in that fund.
Some funds spread exposure widely; others concentrate it. The price quoted on
an exchange and the estimated value of the fund's holdings are different
concepts. There are fund expenses as well as costs associated with trading.

**Project implication:** selecting one sector ETF simplifies engineering but
does not make the experiment a diversified personal investment plan.

**Limit:** this is a conceptual summary of an archived page, not a review of
today's fund documents, tax treatment, or broker terms.

**Your notes:** What common event could affect many companies in one sector?

### E5. A portfolio's parts can move together

**Sources:** Andrew W. Lo, MIT 15.401, Portfolio Theory, Fall 2008, pages 8–16;
SEC Investor.gov, archived main text of Asset Allocation and Diversification.
[MIT lecture](https://ocw.mit.edu/courses/15-401-finance-theory-i-fall-2008/dd628e151309a7f23962b1a31b9356e5_MIT15_401F08_lec13.pdf)
· [SEC lesson](https://www.investor.gov/introduction-investing/getting-started/asset-allocation).

Diversification means spreading exposure across investments whose risks do not
all behave alike. Counting ticker symbols is insufficient: different funds can
hold similar companies. Correlation describes how variables move together;
it does not explain why.

**Project implication:** two differently named strategies may still react to
the same market event. A future challenger should ask a meaningfully different
question, rather than add another name for the same exposure.

**Your notes:** How could two funds be less different than their names suggest?

### E6. Uncertainty is more than a single average

**Source:** Andrew W. Lo, MIT 15.401, Risk and Return, Fall 2008, pages 3–9.
[Original lecture](https://ocw.mit.edu/courses/15-401-finance-theory-i-fall-2008/637f2121ff813c0385c42c8f7d376761_MIT15_401F08_lec12.pdf).

A mean summarizes the center of observations. Dispersion describes variation;
skewness describes asymmetry. A bell-shaped probability model is an assumption,
not a fact to impose on every situation. Unusual events and changing conditions
can make a tidy description incomplete.

**Project implication:** later evaluation must describe uncertainty and failures,
not just present one attractive average. No historical lecture performance
tables are reproduced or adopted here.

**Your notes:** What important detail can an average hide?

### E7. Markets are competitive, and people make mistakes

**Source:** Andrew W. Lo, MIT 15.401, Efficient Markets, Fall 2008, pages 3, 10,
and 20–22. [Original lecture](https://ocw.mit.edu/courses/15-401-finance-theory-i-fall-2008/ce45c66100cf852cb9ac8ce41f931341_MIT15_401F08_lec21.pdf).

Market efficiency is a framework for asking how information enters prices.
Behavioral finance studies biases; the adaptive-markets perspective emphasizes
learning and competition. These are frameworks, not instructions to assume
either perfect predictability or perfect randomness.

**Project implication:** ask why an opportunity would remain available to us,
and what would change if many participants used the same rule. Do not use the
lecture's dated neuroscience illustrations as current scientific authority.

**Your notes:** What would make an obvious trading opportunity disappear?

## 5. Research methods worth borrowing

### R4. A candle loses the order of events

Maier-Paape and Platen's *Backtest of Trading Systems on Candle Charts*
(arXiv submission 2014) discusses ambiguous entry/exit sequences when only
OHLC bars are available. Introduction and sections 2.1 and 2.5 reviewed in HTML;
the decision-tree figures were not independently checked. Their simplifying
liquidity and within-bar price-continuity assumptions must not become our defaults.
[Paper](https://arxiv.org/html/1412.5558v1).

**Our implication:** if both an exit threshold and another relevant level occur
inside the same minute, we may not know which happened first. Record ambiguity
and apply a predeclared conservative policy; do not invent a favorable sequence.

### R5. Many attempts can create misleading confidence

Bailey, Borwein, López de Prado, and Zhu's *The Probability of Backtest
Overfitting* discusses selection across strategy trials and a statistical
framework for that problem. Only the indexed abstract was accessible in this
pass; the full method has not been reviewed or implemented.
[Author-hosted paper](https://www.davidhbailey.com/dhbpapers/backtest-prob.pdf).

**Our implication:** preserve rejected ideas and attempted definitions. A hidden
history of changing the rule makes a later “final test” difficult to interpret.
This does not replace our chronological split and untouched-holdout rules.

### R6. A possible mechanism is not a transferable strategy

Carol Osler's New York Fed Staff Report 150 (2002) studies stop orders and
rapid price movements in currency markets. The official abstract was reviewed,
not the full paper. It is a useful lead for understanding order feedback, not
evidence that an ETF candle exposes stop locations or participants' intentions.
[Official report page](https://www.newyorkfed.org/research/staff_reports/sr150.html).

### R7. Different times of day are different hypotheses

Gao, Han, Li, and Zhou's *Market Intraday Momentum* examines the relationship
between the first and last half-hour using SPY trades from the TAQ database.
Section 2 of the June 2017 manuscript defines the opening comparison from
the previous session's 4:00 p.m. Eastern price to today's 10:00 a.m. price.
The closing interval runs from 3:30 to 4:00 p.m. The market-timing example
allows long and short positions and closes at the end of the session.
[Published article](https://www.sciencedirect.com/science/article/abs/pii/S0304405X18301351) · [June 2017 manuscript](https://studylib.net/doc/29012270/ssrn-2440866)

TradingBuddy's existing XLF screen adapted that question into a long-or-cash
rule with a later entry bar and an exit before the close. v0 stops accepting
entries at 3:30 p.m. Eastern and requires the account flat by 3:55 p.m. The
source's timing and closing price therefore belong to a separate protocol.
[Existing XLF screen](../reports/v1-fixed-window-research.md) · [v0 session policy](../TradingBuddy_Implementation_Plan.md#01-v0-scope-card-phases-02-only)

## 6. Ideas that could challenge H1 and H2 later

These are **unranked hypotheses**, not recommendations to trade. None is approved
for execution or included in v0. Missing parameters are deliberate. The next
comparison should be chosen for scientific clarity and data feasibility, never
by inspecting outcomes across candidates.

| Candidate | Simple question | What makes it a useful challenger? | Main weakness / data need |
|---|---|---|---|
| C1: VWAP recovery without a wick requirement | Does price recovering above an earlier session reference matter without the special candle shape? | Could isolate whether H2 adds anything beyond a simpler recovery condition | VWAP construction, recovery boundary, horizon and exit undefined; the reference may keep moving |
| C2: failed-breakout recovery | After dropping back inside a previously broken range, does a later recovery above its high behave differently? | Separates an initial H1 crossing from a failed move followed by recovery | Extra conditions create more opportunities to overfit; sequence, reset and repeat-entry rules undefined |
| C3: opening information and late-day direction | Does information from the opening period help formulate a late-day decision? | Separates the timing question from candle shape | The XLF adaptation has frozen clocks. A source-aligned protocol would require eligible point-in-time prices and a separate session policy |
| C4: scheduled diversified rebalancing | What if a longer-horizon system follows a simple allocation schedule rather than candle patterns? | Challenges the need for an active FinanceBuddy agent at all | Requires a separate multi-asset, daily-data protocol; outside intraday v0 |

C1 and C2 are TradingBuddy comparisons designed to isolate existing conditions.
The existing XLF screen adapts C3 with its own timing and price assumptions.
C4 comes from the allocation lesson as a FinanceBuddy baseline candidate.

Before promoting any candidate, write its exact entry/exit pseudocode, necessary
data, causal availability, failure modes, parameter-attempt budget, and controls.
The [claims notebook](claims.yaml) records the current research leads without
changing the experiment configuration.

**Your notes:**

- Which question do I understand best, and why?
- What observation could show my favorite explanation is wrong?
- My own idea, with the source and assumptions clearly separated:

## 7. Reflection and next reading batch

**My current assessment:** the useful work is making H1 and H2 less ambiguous,
not increasing the number of indicators. H1 needs complete exit/filter rules.
H2 needs a precise reference-price construction and a clear way to distinguish
its candle-shape condition from a simpler recovery idea. That is a design
assessment, not a finding about either strategy's performance.

We now have an initial source-linked vocabulary, two deeper strategy dossiers,
seven educational lesson cards, four methods notes, and four future questions.
We have not read the entire downloaded library. Catalog entries remain
unapproved for training and experimental use.

Next reading priorities:

1. Find an accessible full-method version of R1 and review its exact threshold,
   session, cost, and validation definitions. Current excerpts are insufficient.
2. Read full methods for R2/R3 if authorized access becomes available; compare
   their daily definitions with H2 without transferring empirical conclusions.
3. Review MIT probability/regression notes, checking equations against originals.
   Explain estimation uncertainty and correlation versus causation.
4. Review official market-structure material on quotes, fragmented venues, and
   price discovery. Keep trade bars separate from order-book evidence.
5. Expand the lesson sequence into fixed income and time value of money before
   tackling options. Those subjects are educational, not additions to v0.

### Research access log

R1's Umeå PDF timed out in the browser; the institutional DiVA PDF timed out
there and returned 403 through a normal HTTP request. R2/R3 publisher full-page
opens returned 403; only indexed abstracts/excerpts were inspected. R5's PDF
timed out. R7's full record returned 403 when opened; indexed metadata/abstract
were available. No access controls were bypassed, and no inaccessible full text
is represented as reviewed. NBER search records on systematic pattern recognition
and liquidity provision were identified as further leads, not summarized as read.

### Source references for the strategy dossiers

- **R1:** Holmberg, U., Lönnbark, C., and Lundström, C. (2013),
  *Assessing the profitability of intraday opening range breakout strategies*,
  Finance Research Letters 10, 27–33.
  [Publisher record](https://www.sciencedirect.com/science/article/pii/S1544612312000438).
- **R2:** Marshall, B. R., Young, M. R., and Rose, L. C. (2006),
  *Candlestick technical trading strategies: Can they create value for investors?*
  Journal of Banking & Finance 30, 2303–2323.
  [Publisher record](https://www.sciencedirect.com/science/article/pii/S0378426605002116).
- **R3:** Lu, T.-H., Chen, Y.-C., and Hsu, Y.-C. (2015),
  *Trend definition or holding strategy: What determines the profitability of
  candlestick charting?* Journal of Banking & Finance 61, 172–183.
  [Publisher record](https://www.sciencedirect.com/science/article/pii/S0378426615002678).

### Attribution and reuse

Educational explanations above are original paraphrases informed by the cited
sources. MIT source materials: Andrew W. Lo, MIT OpenCourseWare, 15.401 Finance
Theory I, Fall 2008; CC BY-NC-SA 4.0 with third-party exceptions. Corresponding
MIT-derived lesson adaptations are offered under
[CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/);
changes consist of simplification and project-specific commentary. Original
images, historical tables, and third-party excerpts are not reproduced.
This attribution does not approve the source corpus for model training.

## 8. Reading batch 2: how to reason about uncertain observations

Added November 5, 2026. This batch covers sections from **12 additional archived
documents**, bringing the total with documented conceptual review to **22**.
That does not mean 22 complete documents have passed a full technical review.
Coverage is in [the second ledger](reviews/2026-11-05-second-pass.yaml), and the
[reading progress table](reading-progress.md) lists the remaining documents.
The first-pass assessment in section 7 is retained as a dated record of thinking.

### E8. Probability describes uncertainty; it does not remove it

**Source:** MIT 18.S096, Probability Theory, Fall 2013, lecture 3, text pages 1–6.
[Original notes](https://ocw.mit.edu/courses/18-s096-topics-in-mathematics-with-applications-in-finance-fall-2013/94dc1d08ef12065198102ae23b2e4a8f_MIT18_S096F13_lecnote3.pdf).
PDF pages 1, 4 and 5 were also checked visually for the definitions and assumptions
used here. Other proofs have not been independently verified.

A random variable is a quantity whose value we do not yet know. A probability
model describes its possible values and how likely they are. An expected value
is a probability-weighted average, not a promise about the next observation.

**Independent** means knowing one outcome gives no information about the other
under the model. **Identically distributed** means the observations follow the
same probability law. Neither condition follows merely from storing observations
in separate rows.

The law of large numbers explains when a sample average can approach the model's
mean. The version in these notes assumes independent, identically distributed
observations with finite variance. Its companion central-limit result concerns
the distribution of a properly scaled average under stated assumptions. It does
not say individual observations become bell-shaped when we collect more of them.

**Our inference:** a large bar count is not automatically a large set of independent
experiments. Adjacent minutes can describe the same unfolding event. This is why
we must later consider dependence and repeated decisions within a session when
designing evaluation, rather than declaring certainty from the number of rows.
No dependence statistic has been calculated here.

**Your notes:**

- Explain “expected” without using the word “guaranteed”:
- How could ten nearby observations share one underlying cause?

### E9. Regression is a fitted relationship, not an explanation by itself

**Source:** Dr. Kempthorne, MIT 18.S096, Regression Analysis, Fall 2013,
lecture 6, pages 3–23 and 40–44. Page 9's least-squares criterion also checked
visually. [Original slides](https://ocw.mit.edu/courses/18-s096-topics-in-mathematics-with-applications-in-finance-fall-2013/fc0c08db6b497cc3bd09020aec39f9b5_MIT18_S096F13_lecnote6.pdf).
The intervening advanced distribution proofs have not received a complete review.

Regression relates an outcome to one or more inputs. For a nonfinancial example,
we might relate a delivery's duration to distance and traffic. Ordinary least
squares chooses coefficients to minimize the sum of squared fitting errors.
It optimizes that particular criterion on the fitting sample; it does not certify
the model's explanation, future usefulness, or suitability for trading.

An **error** is the model's unobserved deviation from its assumed relationship.
A **residual** is the difference between an observed value and the value fitted
by the estimated model. They are related concepts, not interchangeable objects.
The lecture distinguishes model assumptions from the rules used to estimate it.

**Our inference:** if a future model uses candle shape, time of day, and market
context together, a coefficient alone cannot tell us which factor caused an
event. Input availability and a held-out evaluation would still matter. “Linear”
also means linear in the coefficients: adding curved transformations of inputs
does not automatically turn it into an entirely different estimation framework.

**Your notes:**

- In the delivery example, what relevant variable might be missing?
- Why might fitting the past closely fail to help with a new delivery?

### E10. Inspect what the model fails to explain

**Sources:** the regression lecture above, especially pages 5–7, 15–16 and 20;
NIST/SEMATECH, [Check of assumptions](https://www.itl.nist.gov/div898/handbook/pri/section2/pri245.htm),
main explanatory text opened November 5, 2026. This online reference is additional
to the 12 archived documents counted for this batch.

Residual patterns can reveal shortcomings: errors that drift through time,
spread out as the fitted value grows, or vary with an input suggest that parts
of the model need examination. A neat equation does not make assumptions true.

The Gauss–Markov result concerns a particular class of estimators under explicit
conditions. It is not a statement that ordinary least squares is the best possible
predictor for every problem. Normality is an additional assumption for some
distributional conclusions, not a requirement merely to calculate a least-squares fit.

**Our inference:** diagnosis belongs in the later modeling protocol. It should
not become an endless cycle of changing inputs until a favored evaluation
period looks convincing. Missing data should remain visible; a general textbook's
discussion of incomplete data does not override this repo's no-interpolation rule.

**Your notes:** What would a long stretch of errors in the same direction suggest?

### E11. Time order changes the problem

**Source:** Dr. Kempthorne, MIT 18.S096, Time Series Analysis I, Fall 2013,
lecture 8, pages 3–32; conceptual review, not verification of every formula.
[Original slides](https://ocw.mit.edu/courses/18-s096-topics-in-mathematics-with-applications-in-finance-fall-2013/1926c83ecd7ea700f7cb63914c6d7c0f_MIT18_S096F13_lecnote8.pdf).

A time series is a sequence indexed by time. A **lag** is an earlier observation.
An autoregressive model relates the present quantity to its earlier values.
A moving-average model in this statistical sense uses present and past shocks;
it is not the same thing as a chart's rolling average of observed prices.

**Stationarity** describes stability of a probability model through time. One
version requires constant mean and variance and covariance that depends only
on the separation between observations. It does not mean a flat chart, no
randomness, or a guarantee that a price returns to yesterday's level.

Differencing examines changes between observations. It can help with certain
modeled trends, but is not an automatic cure for every form of changing behavior.
Statistical tests have their own assumptions; a test's failure to reject a claim
does not prove that claim true.

**Our inference:** if the average, scale, or relationships change, a model fitted
to an earlier environment may need separate scrutiny. Our later data split must
respect chronology. Normalization and model fitting must not use the future
portion of a dataset to transform earlier decisions.

**Your notes:**

- What could change between one year's market conditions and another's?
- Why is a past-only rolling average different from a full-sample average?

### E12. A stopping rule must be knowable when it triggers

**Source:** MIT 18.S096, Stochastic Processes I, Fall 2013, lecture 5,
text pages 1–7. [Original notes](https://ocw.mit.edu/courses/18-s096-topics-in-mathematics-with-applications-in-finance-fall-2013/f5784e4facf3de690210d17c97358eba_MIT18_S096F13_lecnote5.pdf).
Definitions and teaching arguments reviewed; proof details and apparent source
typos are not treated as implementation specifications.

A stochastic process describes possible paths through time. A **stopping time**
is a rule whose triggering can be determined from information available so far.
“Stop when the observed temperature first reaches a threshold” is knowable then.
“Stop at the day's highest temperature” generally requires seeing the future.

A **martingale** is a mathematical model whose conditional expected next value
equals its current value. Optional-stopping theorems need conditions; the version
in these notes uses a bounded stopping time. We cannot assume the market satisfies
this model or transfer a theorem without its assumptions.

**Our inference:** rules about when to stop do not by themselves establish
predictive information. The existing profit-stop variation is an explicit policy
question, not a reason to assume a daily target can reliably be reached. A stop
rule and a signal hypothesis need separate definitions.

**Your notes:** Why can't a replay choose the day's best exit in advance?

### E13. More columns need not mean more independent information

**Source:** MIT 18.S096, Linear Algebra, Fall 2013, lecture 2, text pages 1–5;
conceptual overview of matrices, eigenvectors, and singular-value decomposition.
[Original notes](https://ocw.mit.edu/courses/18-s096-topics-in-mathematics-with-applications-in-finance-fall-2013/bf77e900565f6487e3f46ba38dcc6dd6_MIT18_S096F13_lecnote2.pdf).
Proofs and worked matrix arithmetic were not independently verified.

A matrix is a table of numbers that can also represent a mathematical operation.
Matrix decompositions express that table in simpler components. They provide
ways to describe shared directions of variation; those directions are not
automatically meaningful economic causes.

**Our inference:** adding many transformations of the same price history can
create overlapping inputs rather than new information. Later, a simple model
with interpretable inputs should be a comparison before a large feature set.
Any learned transformation would need fitting on the permitted past data only.
This is a modeling lesson, not a reason to add dimensionality reduction to v0.

**Your notes:** What could two differently named indicators still have in common?

### E14. “Fixed income” does not mean a fixed market price

**Source:** Andrew W. Lo, MIT 15.401, Fixed-Income Securities, Fall 2008,
selected conceptual text on PDF pages 3, 9–19, 25–26, 30–36, 39–41 and 44.
[Original slides](https://ocw.mit.edu/courses/15-401-finance-theory-i-fall-2008/df418b972d36cd53ae5c375b8af61e53_MIT15_401F08_lec04.pdf).
Numerical valuation examples, historical charts, and formula implementations are
outside this summary's reviewed scope.

A plain fixed-coupon bond promises scheduled payments and repayment of principal.
Its market price can change because waiting, interest rates, repayment risk,
liquidity, and other conditions matter. A promise to pay is different from
certainty that payment will occur. Some fixed-income instruments have variable
or conditional payments; the simple fixed-coupon example is not the whole category.

**Maturity** is the final scheduled repayment date. A **coupon** is a scheduled
interest payment. **Duration** describes payment timing and, in a related form,
price sensitivity to yield changes; it is not simply another name for maturity.
A **forward rate** reflects terms implied or agreed today for a future interval,
not a guaranteed prediction of the rate that will prevail then.

**Our inference:** longer-horizon FinanceBuddy needs to understand cash flows
and risk exposures, not just price shapes. These definitions do not select bonds,
interpret today's yield curve, or add interest-rate features to TradingBuddy.

**Your notes:** How could a scheduled payment stay fixed while its present value changes?

### E15. One ticker can trade in many places

**Source:** SEC Division of Trading and Markets staff, *Equity Market Structure
Literature Review, Part I: Market Fragmentation*, October 7, 2013, pages 4–8.
[Archived original](https://www.sec.gov/marketstructure/research/fragmentation-lit-review-100713.pdf).
Historical conceptual sections reviewed; empirical study results and current
regulatory requirements are not summarized here. This is a staff review, not a
statement that the Commission endorsed its conclusions.

**Fragmentation** means activity is spread across venues. A listing exchange
and the venues on which shares trade are different concepts. Displayed quotes
also do not reveal all trading interest. Comparing studies requires examining
their instruments, observation periods, data access, and measurement choices.

**Our inference:** a single-venue feed is a particular view of activity, not the
whole market. Feed provenance matters for both the opening high and candle
construction. We must keep the series separate instead of filling one feed's
gaps with another's records.

**Your notes:** Why might two feeds describe the same ticker differently?

### E16. A fast pattern does not identify who caused it

**Source:** SEC Division of Trading and Markets staff, *Equity Market Structure
Literature Review, Part II: High Frequency Trading*, March 18, 2014, pages 2–5
and 7–8. [Archived original](https://www.sec.gov/marketstructure/research/hft_lit_review_march_2014.pdf).
Definitions and data limitations reviewed; historical market shares and study
performance findings are not reproduced.

The report distinguishes identified trading accounts from public-data proxies
such as message activity. Algorithmic trading includes many activities; the
report warns against treating all automated activity as one category. A large
order split over time is conceptually different from a firm making very short
trades for its own account.

**Our inference:** a wick in minute bars cannot identify a trader, locate hidden
orders, or establish manipulation. Even more detailed public observations can
leave participant identity unknown. We should describe the recorded movement
before speculating about intent.

**Your notes:** What observation would distinguish a price shape from proof of intent?

### E17. Predicting the size of movement is different from predicting direction

**Source:** Dr. Kempthorne, MIT 18.S096, Volatility Modeling, Fall 2013,
lecture 9, conceptual text on pages 3–7, 9–11, 16–17 and 19–30.
[Original slides](https://ocw.mit.edu/courses/18-s096-topics-in-mathematics-with-applications-in-finance-fall-2013/32f868169964ba3cf5015de880cf2172_MIT18_S096F13_lecnote9.pdf).
Estimator comparisons, numerical claims, and full formula verification excluded.

A volatility model describes uncertainty about the size of fluctuations. A
directional model asks a different question. Even if we had a useful forecast
of how unsettled conditions might be, it would not by itself say “buy.”

ARCH and GARCH are model families in which the scale of uncertainty changes
with earlier shocks and, for GARCH, earlier variance estimates. Jump models
allow discontinuous changes rather than assuming every path is smooth. Choosing
the model and its estimation window introduces assumptions that need scrutiny.

**Our inference:** H2's minimum-range requirement needs a precise reference
distribution and causal lookback. It should not silently become a volatility
forecast or a directional claim. No volatility model is fitted here; none is
being added to v0. A narrow historical spread sample also cannot promise stable
execution conditions during an unusual event.

**Your notes:** Could I know that tomorrow's weather is highly uncertain without
knowing whether it will be hotter or colder?

### E18. Several assets can share a common influence

**Source:** Dr. Kempthorne, MIT 18.S096, Factor Models, Fall 2013,
lecture 15, pages 3–17; conceptual reading of definitions, assumptions and model
families. [Original slides](https://ocw.mit.edu/courses/18-s096-topics-in-mathematics-with-applications-in-finance-fall-2013/3c8e688538b350a73a8c1cd46056fc5a_MIT18_S096F13_lecnote15.pdf).
Estimation formulas and economic interpretations are not independently verified.

A factor model describes several observed quantities using shared influences
plus asset-specific components. A **loading** describes a modeled exposure to
an influence. Factors may be economically named, based on asset attributes, or
constructed statistically. A statistical component does not acquire a proven
economic explanation just because we give it a persuasive label.

**Our inference:** SPY is already collected as market context, but we have not
defined or implemented H1's market filter. A future review could ask whether a
sector move simply accompanies a wider move, without assuming that relationship
or calculating it in Phase 1. Macroeconomic inputs would also need actual release
times and revision histories; an observation date alone is insufficient.

**Your notes:** How could several sector funds respond to the same news?

### E19. “Leads” in a time series does not automatically mean “causes”

**Source:** Dr. Kempthorne, MIT 18.S096, Time Series Analysis II, Fall 2013,
lecture 11, pages 3–14, introductory multivariate and vector autoregressive
concepts. [Original slides](https://ocw.mit.edu/courses/18-s096-topics-in-mathematics-with-applications-in-finance-fall-2013/e4cd8dc88db55a6049b4d2aa3e4a1fb1_MIT18_S096F13_lecnote11.pdf).
Later estimation proofs and full technical definitions remain unverified.

A multivariate time series follows several quantities together. A vector
autoregressive model allows each modeled quantity to depend on earlier values
of multiple quantities. Lag relationships describe a particular statistical
arrangement; hidden influences, asynchronous timestamps, or observation delays
can complicate the explanation.

**Our inference:** if we later compare market context with a sector ETF, matching
rows on the same displayed minute is not enough. Each input must actually have
been available at the decision. A lead created by a timestamp mismatch would
be an engineering error, not a discovered market mechanism.

**Your notes:** Could a slow thermometer appear to follow a fast one even though
neither thermometer causes the temperature?

### E20. An optimizer answers the question its inputs and constraints specify

**Source:** Dr. Kempthorne, MIT 18.S096, Portfolio Theory, Fall 2013,
lecture 14, pages 3–15 and 23–33; conceptual objective, constraint, estimation
and risk-measure discussion. [Original slides](https://ocw.mit.edu/courses/18-s096-topics-in-mathematics-with-applications-in-finance-fall-2013/bba02164ba6642f7d516df35347aec01_MIT18_S096F13_lecnote14.pdf).
Proofs, optimization solutions and risk-measure formulas not independently verified.

Portfolio optimization chooses weights according to a stated objective,
assumed inputs, and constraints. Change any of these and you change the problem.
Estimated relationships are uncertain, even when the optimization algorithm
solves its mathematical problem exactly. Practical conditions such as integer
shares can also make a textbook's unrestricted solution unavailable.

Different risk measures summarize different concerns. A percentile-based
value-at-risk threshold is not a maximum possible loss. Expected shortfall
concerns the tail beyond a threshold under a specified distribution. Neither
concept removes model uncertainty. **VaR** here means value at risk; **VAR** in
E19 means vector autoregression—similar acronyms, different subjects.

**Our inference:** the proposed $1,000 whole-share cash account and exposure caps
are real constraints, not details an Investor model can waive. A future agent's
proposal still needs ordinary-code checks. This reading does not implement
accounting, optimization or risk calculations in Phase 1.

**Your notes:** What could go wrong if an exact mathematical answer uses uncertain inputs?

### Technical note: source errors can survive extraction

The AR(1) variance line on page 17 of the original Time Series Analysis I slides
shows a denominator of `1 − phi`. I checked the PDF image; this is not simply
an extraction omission. For the stated stationary AR(1) model with uncorrelated
innovations, the standard denominator is `1 − phi²`, as given in Penn State's
[STAT 510 time-series lesson](https://online.stat.psu.edu/stat510/Lesson01).
The search-indexed official lesson supplied that cross-check; a full-page open
returned a gateway error. No model was fitted or variance computed here.

This is an erratum in our reading notes, not an edit to the archived source.
Other formulas and proofs remain unverified unless a ledger explicitly says
otherwise. A reputable source still needs careful reading.

### What this batch changes in our thinking

| Earlier question | Sharper question after reading | Status |
|---|---|---|
| Do we have many bars? | How many distinct episodes do those bars describe, and what dependence would later evaluation need to allow for? | Future protocol question; no statistics calculated |
| Did a wick appear? | What did the feed record, and which causal explanations remain indistinguishable? | Improves H2 description without changing its rule |
| Does a model fit? | What is it fitting, when were the inputs available, and which assumptions need diagnosis? | Future modeling requirements |
| Should we stop at a target? | Is the rule causal and fully specified, and what distinct policy question does it ask? | Existing variant unchanged |
| Does the opening high matter? | Would a simpler continuation reference ask the same question without the opening-range construction? | New later candidate C5 below |

### C5. A simpler continuation reference

**Later candidate; our synthesis, not a strategy prescribed by the time-series
lecture.** Ask whether a completed price crossing above a trailing average of
previously completed prices would be a useful simple comparator to H1. This
separates the broad continuation idea from H1's special opening-range reference.
It is related to H1, not an independent economic mechanism merely because it has
a different name.

The lookback length, input price, average construction, candidate-bar inclusion,
warmup, crossing boundary, horizon, and exits are **all undecided**. No window is
selected here. A later protocol would need comparable entry windows, data
eligibility, costs, and risk policies. A moving reference can cause repeated
crossings; changing conditions can invalidate an assumed relationship.

Do not confuse this trailing price average with the statistical moving-average
error model in E11. C5 is recorded in [claims.yaml](claims.yaml) and excluded from v0.

The December 4 synthetic rehearsal compares a fixed prior average with one
updated between the same two closes. The moving level can change the
crossing label by itself. [C5 timing and comparison design](reviews/2026-12-04-trailing-average-crossing.md)

**Your notes:** What would comparing C5 with H1 help us learn about the opening range?

### Check your understanding

1. Does a million rows necessarily give a million independent examples?
2. Does a fitted relationship establish a cause?
3. Can a rule use the day's final high when deciding at noon?
4. Are a rolling price average and a statistical moving-average model the same?
5. Does “fixed income” guarantee a fixed resale price?

**Suggested answers:** (1) No; observations may share events or be dependent.
(2) No; a causal explanation needs additional justification. (3) No; that high
may not yet be known. (4) No; one averages observed prices, the other models
effects of shocks. (5) No; promised payments and market price are different.

### Next reading priorities after batch 2

- Finish reviewing the technical details that were deliberately omitted from
  regression and time-series notes, with an errata log rather than blind copying.
- Continue fixed-income/default-risk material and the Finance Theory course's
  discussion of valuation versus growth. Keep old examples historical.
- Read additional market-structure definitions; clearly separate literature
  reviews from the underlying papers they cite.
- Review the later volatility and factor-modeling lessons for assumptions and
  data requirements before considering any new model feature.
- Continue seeking ordinary authorized access to the partial H1/H2 paper leads.
  Do not label blocked full papers as read.

**Attribution:** the MIT-derived explanations in this batch adapt concepts from
MIT OpenCourseWare 18.S096, Fall 2013 (Dr. Kempthorne credited on the regression
and time-series slides; other lecture-note authors not independently verified),
and Andrew W. Lo's MIT 15.401, Fall 2008. These simplified adaptations are offered
under [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/) with
source attribution and third-party exceptions retained. No source figures or
historical performance tables are reproduced. Training approval remains absent.

## 9. Reading batch 3. What the data can tell us

### E21. A stock split changes the unit you count

Imagine you have one share priced at $90. In a three-for-one split, you receive
three shares. At the mechanically equivalent price of $30 per share, those
shares still represent $90 in total. The split changes the units. The market
sets the actual trading price.

A **raw bar** records prices in the units used when the trades happened. A
**split-adjusted bar** can restate an earlier $90 price as $30 per new share.
That makes older and newer observations easier to compare. For a whole-share
purchase at the earlier date, the raw $90 price is the one that describes
what one share cost at the time.

iShares announced SOXX's three-for-one split on August 21, 2026 and specified
November 5 as the first split-adjusted trading date. Our collection window
ends September 29. A snapshot retrieved before the split and one retrieved
afterward can therefore use different historical units. TradingBuddy checks
split adjustments against the retrieval date of the adjusted bars.
[iShares prospectus supplement filed with the SEC](https://www.sec.gov/Archives/edgar/data/1100663/000119312526361162/d133118d497.htm)

**Your notes.** Would $30 or $90 describe the cost of one share in the earlier day's market?

### E22. A bar's timestamp marks the start of its minute

An Alpaca bar stamped 10:00 a.m. summarizes eligible trades from 10:00 up to
10:01. Its close can incorporate a trade from 10:00:58. TradingBuddy exposes the
historical bar to replay at 10:01 at the earliest. Actual receipt can be later.
The exchange calendar assigns the New York session date, and the software
compares timestamps in UTC. [Alpaca's bar aggregation FAQ](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

**Coverage** compares observed minutes against scheduled minutes. A missing
row might reflect the feed, trade eligibility, or a vendor gap. A replay that
needs all the minute bars in a window has to reject the incomplete window.
Copying the previous price would create an observation the feed never supplied.

**Your notes.** If the 10:00 bar is missing, what would make a copied 9:59 close misleading?

### E23. A median quote spread describes updates in the sample

The bid is a quoted buying price and the ask is a quoted selling price. The
spread is their difference. Dividing the spread by the midpoint puts spreads
from different price levels on a common scale. With a $99.99 bid and a $100.01
ask, the $0.02 spread at a $100 midpoint is two basis points.

TradingBuddy counts every eligible quote update in its median. Imagine one
wide quote followed by nine narrow updates in the same minute. The median
reflects the narrow updates even if the wide quote lasted most of the minute.
The screen measures the spread of a typical sampled update. Actual fill costs
also depend on timing, size, and the ability to trade at the quote.

The API delivers the updates in pages. A page can be shorter than the requested
size and still have more data behind it. The collector follows the continuation
token to finish each session's snapshot.
[Alpaca historical quote documentation](https://docs.alpaca.markets/us/reference/stockquotes-1)

**Your notes.** When could the typical quote update look different from the quote
you'd observe at an arbitrary moment?

### E24. A ticker needs a history

A **listing** identifies the exchange on which a security is admitted to
trade. A **ticker** is the short code used to identify it. A current directory
answers where an ETF is listed today. A historical listing and corporate-action
record helps answer whether the same security kept that listing throughout
the period and whether a change had been announced for later.

For the instrument screen, each part needs evidence. Nasdaq and NYSE describe
historical products that include listings, delistings, and changes. SEC
delisting notices offer a separate check for recorded removals. A prospectus
can confirm the exchange named at a point in time.
[Nasdaq Daily List](https://www.nasdaqtrader.com/trader.aspx?id=DailyListPD) ·
[NYSE Corporate Actions](https://www.nyse.com/market-data/corporate-actions) ·
[SEC Exchange Delistings](https://www.sec.gov/rules-regulations/exchange-delistings)

**Your notes.** What records would you look for if a ticker existed at both ends
of a two-year period?

### Check your understanding

1. One share priced at $80 becomes two shares in a split. What is the mechanically equivalent price per share?
2. What is the earliest the replay can show a completed bar stamped 2:15 p.m.?
3. Nine narrow quote updates arrive in one second after a wide quote sat for a minute. Which spread dominates the project's median?
4. What does an ETF's current listing establish about the start of the sample?

**Suggested answers.** (1) $40. (2) 2:16 p.m. (3) The narrow spread, because each
update counts once. (4) The earlier listing still needs dated evidence.

The [source-review ledger](reviews/2026-11-21-market-data.yaml) records the
sections consulted and what remains unverified.

### E25. A quote can exist during a missing trade bar

In the January 2019 sector pilot, XLC had 58 SIP quote updates in the first
five seconds of the 9:32 a.m. Eastern minute. The SIP bar archive omitted that
minute in two requests and supplied the surrounding minutes. Quotes record
displayed prices and sizes. Minute bars summarize eligible trades. A quote can
arrive without a trade that contributes to a bar, and the historical quote's
event time leaves its original receipt time unknown.

The distribution records showed a separate timing problem. A vendor record
identified each ex-date and amount. State Street supplied the date when the
cash was payable. A strategy that rebalances between those dates has to keep
the dividend receivable separate from cash available for purchases.
[Sector data pilot](reviews/2026-12-03-sector-data-pilot.md)

### E26. A portfolio decision needs one shared clock

All eleven funds had a usable update somewhere within five seconds of
9:32 a.m. At the one-second cutoff, two records at XLY's latest timestamp
disagreed. The portfolio could have a complete event-time view at two
seconds, after a later XLY update arrived in the historical sequence. That
still leaves open when all eleven would have been visible to the software.
A live batch gives the whole response one observed receipt time while
preserving the event time of each quote.
[Sector quote-clock checks](reviews/2026-12-03-sector-quote-clock.md)

### E27. Waiting can make a quote too old

On March 1, 2019, the XLRE quote qualified two seconds after the opening
mark. At three and four seconds it was too old. A later update made it
usable again at five seconds. Across the twelve-month sample, each fixed
cutoff missed at least two months. A strategy and its controls would
need the same rule for carrying positions when a shared observation fails.
[2019 sector data coverage](reviews/2026-12-03-sector-monthly-coverage.md)

### E28. Skipping a rebalance still moves the settlement clock

The synthetic sector account carried its positions after a stale quote
blocked the monthly rebalance. Its previously scheduled cash credits still
settled. At the next eligible rebalance, the proposed sale would have covered
the difference between the purchase price and settled cash, but the sale's
cash was due on the next exchange session. The fixture kept the shares
and denied the whole batch. A real execution policy would have to account
for the separate possibility that a sale fills before a buy can be funded.
[Carry and settlement rehearsal](reviews/2026-12-03-sector-rebalance-rehearsal.md)

### E29. Cancelling the remainder leaves completed fills in place

In the synthetic rehearsal, three shares were offered for sale. One filled
before the other two were cancelled. The account still held four of its five
original shares, and the proceeds for the share sold remained pending until
settlement. In a separate purchase, cancelling the open two shares released
their reserved buying cash. The share that had already filled stayed in
the account. This is why a rebalance needs separate records for what was
planned, what filled, what is still open and what cash will settle later.
[Partial-fill and cancellation rehearsal](reviews/2026-12-03-sector-partial-fills.md)

### E30. A calendar date can be known before the amount

State Street's schedule showed a December 21 ex-date for the eleven sector
funds. A separate December 3 capture of the issuer's fund histories found
zero December amounts. Capturing the same interface on later dates gives
the replay a time when it can know each amount, while keeping the earlier
view available for comparison. An announcement through a different
channel could have preceded the first observed response.
[Distribution timing audit](reviews/2026-12-03-sector-distribution-timing.md)

### E31. An equal-weight target can leave unequal cash behind

Splitting $1,000 into eleven equal sleeves gives each fund about $90.91.
A share costing more than that cannot be bought inside its sleeve. The
2019 quote snapshots left nine or ten sleeves funded even though displayed
depth covered the affordable quantities. The unopened share positions
and leftover cash would change what the benchmark actually holds.
[Spread and funding audit](reviews/2026-12-03-sector-spread-and-funding.md)

### E32. Matching dollars can still change sector exposure

Rounding sleeve quantities up selectively made the eleven-fund control
invest almost the same total dollars as most three-fund baskets. That
calculation often left a control sleeve empty. Requiring a share in every
sleeve kept all eleven funds represented, but the largest sleeve
deviation was still about half an equal sleeve in the median case. Measure
both the invested dollars and their allocation when comparing portfolios.
[Whole-share exposure matching](reviews/2026-12-03-sector-exposure-matching.md)

### E33. A high-water mark needs the whole window

Six monthly windows had every scheduled close for all eleven sector
funds. Five of the funds traded on a different nominal scale in the
current split-adjusted history because of a later split. A common
multiplier leaves a ratio to the same series' high unchanged before
rounding. It still changes what a share appears to cost, so the price
used to reconstruct an order must be in the units that traded at the
time. [Daily-input and split coverage](reviews/2026-12-03-sector-52-week-data.md)

### E34. A daily close can hide a delayed closing trade

All eleven August 12, 2019 daily bars existed in the archive. Seven
separate NYSE Arca closing-trade records had timestamps hours after the
scheduled close on a day with a documented consolidated-tape outage.
Across the sample, nearly one in eight matched bar and auction prices differed.
Missing closing auctions can also have an official fallback price. A
strategy that specifies the official close needs the published price and
evidence of when it became available.
[Closing-trade reconciliation](reviews/2026-12-03-sector-close-auctions.md)

### E35. The date on a price is different from its receipt time

State Street's fund pages name the primary exchange's official close
and date it separately from NAV. A successful download of all eleven
pages on December 4 still showed December 2 prices. The after-close and
pre-open checks will show which session was visible at each receipt.
A corrected value gets its own receipt time, so it cannot replace what
was known at an earlier cutoff.
[Issuer close observations](reviews/2026-12-03-sector-official-close-source.md)

### E36. A fractional budget can remove the whole-share funding gap

Every three-fund budget translated to an eleven-fund cent allocation on
the same historical quotes. Every sleeve stayed within a cent of its
equal-dollar target. A precisely sized basket can still fill unevenly.
Alpaca's fractional time-in-force table lists day orders and does not
support immediate-or-cancel, so an unfinished basket needs explicit
accounting for open orders, fills and spendable cash.
[Fractional sizing audit](reviews/2026-12-03-sector-fractional-funding.md)

### E37. A ticker can keep trading while its sector changes

Alphabet, Facebook, Comcast and Netflix accounted for over half of
XLC's June 2018 net assets. XLK or XLY owned those names at the same
time. After the September rebalance, the older funds removed the stocks
moving to Communication Services. Three windows in each research grid
span that change. Count the underlying exposure as well as the number
of tickers. [Sector mandate audit](reviews/2026-12-03-sector-mandate-change.md)

### E38. A bar can be complete and still unavailable

Every approved historical XLF minute was visible exactly at its recorded
bar end. That equality is an assumption recorded in the file. In a
separate synthetic check, one completed bar arrived a microsecond after
the decision. The decision loop omitted it at that cutoff and used it
at the next one. [Approved replay visibility](../reports/phase-1-approved-replay-clock.md)

### E39. Capture completeness and cutoff readiness answer different questions

The December 2 stream eventually delivered 30 opening bars per symbol.
The archived timestamps show 29 per symbol at 10:00 a.m. Eastern. The
last required bar arrived 98.831 ms after the cutoff. Verify completeness
against the whole capture, then check which records were available at
the decision time. Both answers can be recovered from the saved frames.
[IEX opening evidence](../reports/v1-forward-observer-operations.md#first-30-minutes-on-iex)

### E40. A cap makes the volatility scale part of the rule

A monthly inverse-variance mix puts less in SPY after a more variable month.
With a 100% cap, the scale determines which months hit the ceiling and how
much cash the others hold. A fixed mix matched on intended development
exposure would help distinguish changes in timing from simply holding less
SPY. The twelve-month input check found every daily close, baseline and
opening mark it requested. It also showed why a distribution's ex-date and
the date its cash becomes spendable belong in separate fields.
[SPY volatility-sizing input audit](reviews/2026-12-03-spy-volatility-inputs.md)

### E41. A late daily close can still reach a monthly decision

State Street's first SPY response showed the December 3 official close
before the December 4 opening diagnostic. The archive now checks each
close at the next open and the whole January window at the February 1
cutoff. The two views distinguish a daily delay from a missing formation
input. State Street's calendar also names a conditional December 31
distribution. An empty amount history alone cannot establish whether
that distribution occurred.
[SPY issuer availability audit](reviews/2026-12-03-spy-issuer-availability.md)

### E42. Validate the clock fields where replay loads the data

A complete minute grid can still contain a bar whose labeled event time
disagrees with its start. The replay loader now requires both labels to
agree and checks that the historical availability assumption has its stated
fields. The approved loader checks the resolved manifest path before
opening it, including when the approved folder contains a symbolic link.
[Replay entry-point checks](../reports/phase-1-approved-replay-clock.md#checks-at-the-replay-entry-point)

### E43. Preserve the abstention at the original cutoff

The December 2 IEX replay saw 58 bars at 10:00 a.m. Eastern, 59 one
microsecond before the complete grid, and 60 at the final receipt. Each
observation-only decision hashes just the bars it could see at that
checkpoint. The later complete grid leaves the original abstention intact.
[IEX opening decision trace](../reports/v1-forward-observer-operations.md#first-30-minutes-on-iex)

### E44. Matching bar values leave arrival times unresolved

The 60 initial December 2 IEX bars matched the later historical request
in all seven fields. The stream still recorded two of them arriving after
10:00 a.m. Eastern. Use the original receipts to reconstruct which inputs
were available, including when a historical download reproduces every
value. [Initial versus later IEX bars](../reports/v1-forward-observer-operations.md#initial-versus-later-iex-bars)

### E45. A cash benchmark has an effective date and a publication date

Every sampled SPY opening had an EFFR observation in the previous day's
archive. Each opening-day archive added a newer effective date. A daily
vintage shows the dates under which a value was archived and leaves its
availability at 9:32 a.m. unresolved. Broker cash credits need their own
account evidence. [Cash rate vintage audit](reviews/2026-12-03-spy-cash-rate-coverage.md)

### E46. A larger budget makes share steps finer and demands more depth

The $1,000 SPY reference budget could afford only three or four whole shares
on the sampled 2019 opening quotes. At $100,000, the share steps were roughly
one hundredth as large, and displayed depth fell short of the full-budget
quantity on five of twelve dates. Measure both limits before comparing a
variable allocation with a fixed mix.
[SPY whole-share sizing audit](reviews/2026-12-03-spy-whole-share-sizing.md)

### E47. A later rate revision has its own receipt time

The new EFFR sampler checks before the usual morning release, before the
SPY opening cutoff, and after the usual afternoon revision. Both first
responses showed December 2 as the latest effective date. A revised
observation enters the rate history when the collector receives it, so
the earlier opening can be reconstructed from the version it had.
[Timestamped New York Fed observations](reviews/2026-12-03-spy-cash-rate-coverage.md#timestamped-new-york-fed-observations)

### E48. An ex-date sale leaves the distribution entitlement attached to the prior holding

In the synthetic SPY rehearsal, four shares earned a $5 distribution even
though they sold on the ex-date. The receipt arrived after the payable-day
opening, so a purchase at that opening could use neither the $5 receivable
nor the $80 in unsettled sale proceeds. The two credits became spendable
at separate times. [Cash distribution rehearsal](reviews/2026-12-04-spy-distribution-rehearsal.md)

### E49. Two target allocations can lead to the same filled position

In the synthetic SPY sale, one arm wanted to cut five shares to two and
the other wanted to cut to one. The bid showed two shares, so both ended
with three. Record requested holdings, order size and filled holdings
before interpreting how much the allocation rule changed exposure.
[SPY allocation rehearsal](reviews/2026-12-04-spy-allocation-rehearsal.md)

### E50. The cancellation receipt releases the reservation

After one synthetic SPY share filled, the three open shares still
reserved $303. A cancellation event and a passed submission deadline
each left that reservation intact until the cancellation receipt arrived.
The completed fill remained in the account.
[SPY partial-fill checks](reviews/2026-12-04-spy-allocation-rehearsal.md#partial-fills-and-cancellation-receipts)

### E51. A restart has to recover the open reservation as well as the fill

The synthetic order journal rebuilt the first filled share and $303 still
reserved after the writer was killed. The restarted process ignored a
duplicate copy of the same receipt. It released the reservation only
when it received the cancellation.
[Local restart rehearsal](reviews/2026-12-04-spy-allocation-rehearsal.md#local-restart-rehearsal)

### E52. A matching snapshot can still contain an open order

The restarted synthetic account matched a snapshot that showed one
filled share and three open shares. The open order kept the next
decision blocked. After cancellation, the journal had newer information
than that snapshot. A fresh snapshot confirming the released reservation
and empty order list cleared the check.
[Restart reconciliation](reviews/2026-12-04-spy-allocation-rehearsal.md#reconciliation-after-restart)

### E53. A trading session can fall on a clearing holiday

Counting exchange sessions gave a settlement date one calendar day early
in five of twelve published cases even with the correct settlement lag.
In the synthetic cash check, Friday's sale remained pending through the
Monday exchange session and could fund a purchase on Tuesday.
[Settlement calendar review](reviews/2026-12-04-equity-settlement-calendar.md)

### E54. The account can still show pending cash on the due date

A restarted synthetic account still showed $100 pending on the scheduled
settlement morning. The later snapshot showed the pending credit gone and
the full $100 settled. The balance became available at the snapshot's
receipt time. A $99 balance and an early credit each failed reconciliation.
[Cash confirmation after restart](reviews/2026-12-04-equity-settlement-calendar.md#cash-confirmation-after-restart)

### E55. Broker buying power and settlement need separate evidence

The pinned paper account reported stable non-marginable buying power
on both reads. Both responses omitted settled-cash and withdrawal
fields, and the account had no fills. The preflight can report which
fields it saw. It leaves the actual settlement gate unverified.
[Broker cash field review](reviews/2026-12-04-equity-settlement-calendar.md#what-the-alpaca-paper-account-exposes)

### E56. A bar's reported volume can exceed the volume used in its VWAP

All twelve sampled minutes reproduced the published SIP VWAP using
fewer shares than the reported bar volume. The Arca opening trade
accounted for 12.5% to 39.2% of first-minute VWAP-eligible shares, and
its price agreed with the first bar open in one of six symbol-sessions.
A VWAP recovery test needs to define which trades its reference includes.
[Opening VWAP review](reviews/2026-12-04-opening-vwap-definition.md)

### E57. A trade correction keeps the original minute and gains a new receipt time

The synthetic replay saw different versions of the same two-minute
window as the correction and cancellation arrived. Replaying the first
cutoff later still produced its original state. The delayed SIP trade
subscription worked, and revision delivery still needs live receipt
evidence. [Trade revision review](reviews/2026-12-04-opening-vwap-definition.md#which-version-was-visible-at-the-cutoff)

### E58. Reconciliation depends on which receipt window you compare

A later historical trade list can agree with a corrected stream state
while the earlier cutoff still contains the original trade. The new
check compares the same two exchange minutes at two receipt cutoffs
and counts where exact IDs or their fields differ.
[Historical comparison](reviews/2026-12-04-opening-vwap-definition.md#comparison-with-the-later-historical-response)

### E59. An auction print can keep its identity through a correction

The synthetic correction changed the auction trade's ID and price.
The auction-excluded calculation still omitted that trade. Once the
provider cancelled it, the two references agreed. The historical check
also computed both references for all six sampled symbol-sessions.
[Paired auction references](reviews/2026-12-04-opening-vwap-definition.md#paired-references-with-a-confirmed-auction)

### E60. The auction timestamp gives the event time

The independent auction request has its own clock. The availability
check requires the full response to arrive before the requested cutoff
and checks for a single eligible opening record per symbol. A match in
the previous day's archive leaves today's availability open.
[Auction receipt timing](reviews/2026-12-04-opening-vwap-definition.md#independent-auction-receipt-timing)

### E61. Lot review needs both trade dates and receipt times

The offline review looks for purchases from 30 calendar days before
through 30 calendar days after a classified loss sale. The synthetic
ledger flagged two replacement shares when the loss classification
arrived. Coverage of the whole window requires its own receipt.
[Wash-sale evidence](reviews/2026-12-04-wash-sale-evidence.md)

### E62. Overlapping wash-sale windows can point to the same shares

The earlier sale used two shares from a range that also appeared in
the later sale's review. The matcher gave the later sale the two unused
eligible shares and kept two sale shares unmatched. The lot's total
purchase quantity alone could not resolve that allocation.
[Overlapping disposition windows](reviews/2026-12-04-wash-sale-evidence.md#overlapping-disposition-windows)

### E63. The same closes can cross one reference and stay below another

In the synthetic test, closes of $99 and $100 crossed the $100
auction-inclusive reference and stayed below the $102 auction-excluded
reference. The comparison required the same two completed bars and the
same reference freeze. Late confirmation left both comparisons open.
[Synthetic recovery comparison](reviews/2026-12-04-opening-vwap-definition.md#synthetic-vwap-recovery-comparison)

### E64. Quoting can resume before trading resumes

The synthetic gate remained blocked when quotations resumed. The
trading-resumption receipt made a new decision eligible under the
exchange check. On a new connection, the gate waited for fresh status
from that subscription. [Exchange status rehearsal](reviews/2026-12-04-exchange-status-rehearsal.md)

### E65. A scheduled resumption time gives a window to check

All six sampled news resumption notices listed a five-minute gap
between scheduled quoting and trading. The historical SIP endpoint
showed neither quotes nor trades in those gaps. The schedule and the
recorded market events each answer a different timing question.
[Scheduled resumption review](reviews/2026-12-04-exchange-status-rehearsal.md#scheduled-resumption-times-and-consolidated-events)

### E66. An exchange resume leaves account recovery to verify

The synthetic market resumed while three order shares were still open.
A later snapshot with no open shares also arrived before the second
resume receipt. The combined check cleared only after a fresh snapshot
matched the already-resumed exchange state.
[Combined restart readiness](reviews/2026-12-04-exchange-status-rehearsal.md#restart-readiness-after-a-trading-resumption)

### E67. Shutdown has separate order and position checks

A durable halt stopped new entries. The cancellation snapshot showed
zero open orders and one share held. The separate exit fixture needed
an actual synthetic fill and a fresh matching snapshot to confirm
that holdings and open orders were both zero.
[Shutdown confirmation](reviews/2026-12-04-exchange-status-rehearsal.md#shutdown-and-flat-account-confirmation)

### E68. A restart can recover entry and exit from the same receipts

A fresh process replayed one synthetic journal through the partial
entry, shutdown cancellation and completed exit. The account still
held one share immediately before the exit fill became visible. A late
cancellation receipt could not make an earlier exit decision eligible.
[Shutdown restart](reviews/2026-12-04-exchange-status-rehearsal.md#restart-with-entry-and-exit-in-one-journal)

### E69. Calendar quote coverage includes the response pages

Each window now checks the original response timestamps, the complete
continuation sequence and the matching normalized timestamps. All 12
windows due through December 3 passed. Four otherwise checksummed
fixtures exposed failures the previous archive check accepted.
[Forward-observer operations](../reports/v1-forward-observer-operations.md#same-day-collection-retry)

### E70. Initial and revised bars have different receipt times

The IEX probe can now observe both versions on the same connection.
The verifier exposes a revision only when its original minute and the
update receipt are both visible. A synthetic change that arrived 20 ms
after the decision appeared only in the later report. Alpaca confirmed
both subscriptions for XLF and SPY before the scheduled captures.
[Updated-bar receipt timing](../reports/v1-forward-observer-operations.md#receipt-timing-for-updated-iex-bars)

### E71. An ETF's holdings and NAV history can have different dates

The XLF workbook received before the December 4 open listed December 2
holdings. The share history already included December 3. The same-date
join used December 2 shares and the proposed candidate remained blocked
on the preceding-session holdings requirement. The file included a
money-market class, two currencies and a sector futures line, so its
stock quotes alone would leave part of the valuation unresolved.
[XLF basket-source review](reviews/2026-12-04-xlf-basket-source.md)

### E72. Equity quote coverage depends on the feed and clock window

In the five seconds before 10:00 Eastern, SIP had two-sided updates
for 72 of the 76 XLF equity constituents and IEX for 38. Looking back
one minute accounted for the four missing SIP names and all but one IEX
name. The archive gives exchange-event times. The original local quote
receipt times and the other basket inputs remain open.
[Historical equity coverage](reviews/2026-12-04-xlf-basket-source.md#historical-equity-quote-coverage)

### E73. A derivative quantity and weight need separate interpretation

The December workbook's 113,750 units match the September filing's
455 contracts times CME's $250-per-index-point multiplier. The dates
leave the current count and direction unverified. The money-market
identifier also differed from the public Class G CUSIP. The basket
still needs those identities and mark times before it can be valued.
[Non-equity source check](reviews/2026-12-04-xlf-basket-source.md#non-equity-identifiers-and-valuation-units)

### E74. A currency quote carries two relevant clocks

The indicative GBP/USD response arrived 1,871.779 ms after its
provider timestamp during the preflight. The 10:00 Eastern observer
will check both clocks. The fixture kept a late response in the archive
and excluded it from cutoff eligibility.
[GBP/USD receipt rehearsal](reviews/2026-12-04-xlf-basket-source.md#prospective-gbpusd-quote-observation)

### E75. Basket readiness requires the exact contract and its receipt

The offline check rejected the next futures contract and a delayed
quote. A valid December contract quote received one millisecond after
the cutoff changed only the later assessment. The retained preflight
had December 3 shares outstanding and still lacked timely holdings,
local futures and equity quotes, and several non-equity references.
[Exact-contract and basket readiness](reviews/2026-12-04-xlf-basket-source.md#exact-contract-quotes-and-basket-readiness)

### E76. Missing capture evidence has an explicit abstention record

Both due opening checkpoints now get a recorded abstention when the
archive is missing or unverifiable. Those records use zero trusted
bars and become visible at the audit timestamp. The deployed replay
also reproduced December 2's four input hashes and kept the original
receipt intact.
[Full-opening abstention audit](../reports/v1-forward-observer-operations.md#full-opening-abstentions-when-evidence-is-missing)

### E77. A received bar can still be missing from the committed grid

The opening probe now records its committed raw frame prefix at the
cutoff. In the fixture, the final bars' receive times cleared the
cutoff while the disk sync finished a microsecond later. The replay
counted 30 bars per symbol. The committed grid counted 29 and the
cutoff stayed blocked.
[Live cutoff receipt](../reports/v1-forward-observer-operations.md#live-receipt-for-the-committed-opening-grid)

### E78. A restart can recover the outstanding shutdown issue

The offline status command recovered one held share and zero open
orders from the last saved check. A fresh matching exit snapshot
cleared the flag while the entry halt persisted. A damaged flat
receipt left the operator flag raised and both quantities unknown.
[Operator status after restart](reviews/2026-12-04-exchange-status-rehearsal.md#operator-status-after-restart)

### E79. The cash row checks the XLF weight denominator

Applying XLF's December 2 net assets to the workbook weights implied
about $0.995 per unit for both the money-market line and U.S. dollar
cash. The cash line exposes the denominator problem. The workbook
still leaves the money-market NAV unresolved.
[XLF money-market source check](reviews/2026-12-04-xlf-basket-source.md#can-xlf-holdings-weights-recover-the-money-market-nav)

### E80. Creation-unit cash and fund cash answer different questions

The trust uses balancing cash to reconcile a one-unit deposit with
creation-unit NAV. XLF's portfolio valuation needs the fund's own cash
and margin. The readiness fixture kept the fund cash requirement open
until a dated fund record arrived, even with a verified creation-unit
file already present.
[Creation-unit sources and fixture](reviews/2026-12-04-xlf-basket-source.md#creation-unit-files-and-fund-balances)

### E81. One response gives the equity basket a common receipt time

The early IEX preflight returned all 77 requested symbols. At receipt,
52 were stale and 25 were unusable. The observer pins the holdings file
available at request time and requires the entire response by the
cutoff before a quote can qualify. Market-time coverage is pending.
[Equity receipt preflight](reviews/2026-12-04-xlf-basket-source.md#prospective-equity-quote-receipts)

### E82. The cutoff audit follows the holdings used to request quotes

The same issuer attempt supplied December 2 holdings and December 3
shares outstanding. The former left the cohort unresolved, even with
the latter available. The fixture also showed that a later FX receipt
and late issuer NAV file kept their own cutoff failures.
[Combined cutoff audit](reviews/2026-12-04-xlf-basket-source.md#combined-cutoff-audit)

### E83. A release calendar supplies the scheduled clock

The BLS schedule placed the Employment Situation at 8:30 a.m. Eastern.
Direct automated access returned HTTP 403. The reference-date SIP
replay supplied both equity symbols around that clock. The market
comparison and first actual release receipt remain open.
[Employment quote-window review](reviews/2026-12-04-employment-quote-window.md)

### E84. A live quote subscription and a fresh quote have separate evidence

The IEX stream acknowledged both symbols. The latest REST response
still held December 3 quotes. The December 4 release-window observer
will count arrivals by each minute's end. The fixture showed how a
quote can fall in the right event minute and still arrive too late.
[Live IEX receipt preflight](reviews/2026-12-04-employment-quote-window.md#live-iex-receipt-observation)

### E85. Two payroll feeds can receive the same release on different clocks

The BLS public data API and FRED returned October before the scheduled
release. The audit follows the first November observation and later
versions separately on each endpoint. The receiving clock gives an
upper bound for local availability, while the original news-release
receipt remains open.
[Payroll-series receipts](reviews/2026-12-04-employment-quote-window.md#payroll-series-publication-receipts)

### E86. A missed shutdown keeps its actual halt time

The December 24 rehearsal skipped new entries and used the 1:00 p.m.
Eastern close to set a 12:53 p.m. halt deadline. A fresh process
starting at 1:01 p.m. committed the halt at that time and recovered it
on retry. Account quantities stayed unknown when the order journal
was unavailable.
[Early-close shutdown rehearsal](reviews/2026-12-04-exchange-status-rehearsal.md#scheduled-shutdown-on-a-shortened-session)

### E87. A current market clock and a requested projection provide different evidence

Alpaca's paper calendar matched all 20 NYSE core sessions in the comparison.
The December 4 current response was received during premarket. The same API
projected core trading at 12:53 p.m. Eastern on December 24, postmarket at
1:00 p.m., and a December 25 closure. The verifier checks a current timestamp
against its request window and a projected timestamp against the requested time.
[Paper market calendar evidence](reviews/2026-12-04-exchange-status-rehearsal.md#comparison-with-alpacas-paper-market-calendar)

### E88. The close can be a reference price or a separate execution event

The June 2017 manuscript checks its 3:30 p.m. Eastern entry using the
median quote in that second, or the nearest previous quote second if
none exists. A point-in-time reconstruction has to check when those
quotes reached the decision process as well as when they occurred. Its
end-of-day sample filter excludes sessions with fewer than 500 trades.
A complete-session trade count can describe a historical sample. Any
eligibility check made at 3:30 p.m. needs a rule based on the observations
available by then.
[June 2017 manuscript, sections 2 and 4](https://studylib.net/doc/29012270/ssrn-2440866)

XLF lists on NYSE Arca, where the regular closing freeze begins at 3:59 p.m.
Eastern, a minute before the auction. The closing print can identify an
evaluation price. Any simulated auction fill also needs timely order
eligibility and a separate fill rule. The existing XLF screen models an
exit during continuous trading using a pre-close bar.
[XLF listing](https://www.ssga.com/us/en/individual/etfs/state-street-financial-select-sector-spdr-etf-xlf) · [NYSE Arca auction rules](https://www.nyse.com/trade/auctions) · [Existing XLF screen](../reports/v1-fixed-window-research.md)

### E89. A responding feed can contain test publications

The production Employment Situation RSS request returned HTTP 403.
An alternate BLS host returned a valid feed with the same identifier,
but all 12 entries were labeled as tests. For release evidence, check
the actual issue in the feed before assigning it a receipt time.
[Employment Situation feed preflight](reviews/2026-12-04-employment-quote-window.md#employment-situation-feed-preflight)

### E90. A flat-account report depends on its order history

The restart test reproduced a false clear from a saved flat report after
the order journal was moved. The operator command now verifies the
fixture and the order receipts visible at the report cutoff. An absent
journal or an empty journal with the same run ID raises the operator flag.
Replaying an older receipt can add its missing evidence while preserving
the original receipt bytes.
[Shutdown restart evidence](reviews/2026-12-04-exchange-status-rehearsal.md#operator-status-after-restart)

### E91. The news clock and the entry clock ask different questions

The release-window capture measures quote activity around 8:30 a.m.
Eastern. The entry-clock capture asks what two-sided quotes reached the
receiver by 10:00 a.m. December 4 and the following full Friday use the
same IEX request and decision time. Both capture times were fixed before
the first regular-session observation.
[Regular-session quote receipts](reviews/2026-12-04-employment-quote-window.md#quote-receipts-at-the-regular-session-decision-clock)

### E92. An employment comparison can have its own announcement

The December 11 comparison date has Census Business Formation Statistics
at the 10:00 a.m. Eastern cutoff. On December 4, the Michigan survey and
the New York Fed supply-chain index are both scheduled for that time.
The Census release was visible on its publisher's calendar. If quotes
differ across the two Fridays, these schedules leave several plausible
explanations. Capture timing can be evaluated on both dates.
[Comparison calendar evidence](reviews/2026-12-04-employment-quote-window.md#other-scheduled-announcements-at-the-entry-cutoff)

### E93. One report can preserve several receipt clocks

The cutoff audit replays original live quote receipts, historical page
retrievals, and payroll series receipts. In the pre-release run, both
payroll sources still ended in October and the November 20 reference
already verified. The report withheld evidence for future market
captures. An archived stream handshake did not count as a market
observation.
[Cutoff replay evidence](reviews/2026-12-04-employment-quote-window.md#replaying-the-evidence-at-each-cutoff)

### E94. Two trade dates can share one settlement date

NSCC assigns the October 9 and October 12, 2026 trades to October 13,
and the November 10 and November 11 trades to November 12. The simulated
account kept both credits pending until their common settlement day. The
lookup uses explicit trade-date pairs. Annual closure schedules support
year-end planning, and the broker's receipt still governs actual cash
availability.
[2026 double settlement dates](reviews/2026-12-04-equity-settlement-calendar.md#2026-double-settlement-days)

### E95. Overnight reporting uses a trade date and an event date

A Sunday 9:00 p.m. Eastern event has a Sunday civil date, even though
the UTC timestamp is on Monday. FINRA's overnight reporting schedule
assigns that clock to Monday's trade date. The regular-session loader
uses the exchange calendar. In the prelaunch reference, Blue Ocean ATS
had Sunday quotes while consolidated SIP returned an empty window.
[Overnight quote review](reviews/2026-12-04-overnight-quote-rollout.md)

### E96. Effective date and receipt time both govern a holdings refresh

The newer issuer response supplied December 3 holdings and the matching
share count before the December 4 cutoff. The quote collector now ranks
eligible holdings by effective date, then by receipt time within each
date. The SEC filing list still showed only October money-market filings
at the check. Those filings describe market-based NAV and leave the
workbook's identifier and transaction NAV unresolved.
[Holdings and filing receipts](reviews/2026-12-04-xlf-basket-source.md#pre-cutoff-holdings-refresh-and-the-money-market-filing-clock)

### E97. The futures contract and its availability are separate evidence

The same December contract appears as `IXAZ6` in the issuer workbook
and `XAFZ6` on Globex. An exact raw symbol mapping establishes the
instrument in a live subscription. The event, vendor capture, local
receipt and availability clocks establish whether its top of book
could be used at a cutoff. The offline fixture verified those checks
at nanosecond resolution. A decision-time capture remains outstanding.
[Futures receipt verification](reviews/2026-12-04-xlf-basket-source.md#december-futures-receipt-verification)

### E98. The latest visible futures book can invalidate an earlier quote

Replay selects the latest quote record available by the cutoff and
checks the book after selection. A later one-sided update blocked an
earlier valid quote in the fixture. Frames available after the cutoff
left the selected receipt unchanged. The private recorder preserves
the SDK records and local clocks so the same selection can be checked
after an entitled capture.
[Stream capture and replay](reviews/2026-12-04-xlf-basket-source.md#exact-futures-stream-capture-and-replay)

### E99. Market context shares the minute clock across both approved splits

The raw SIP snapshots for SPY and XLF match on session date, event
time, bar end and historical availability for 161,730 paired minutes
across 417 sessions. Both symbols use the historical bar-end clock.
The fixture showed that a context row one microsecond late breaks the
pairing even when its minute label matches.
[Paired replay audit](../reports/phase-1-approved-replay-clock.md#full-spy-context-clock-and-paired-minute-grid)

### E100. A late middle minute can delay a breakout recovery label

The first close above the range, a later close back inside and a later
recovery are separate events. In the fixture, the recovery bar was
already visible while the inside-range close was missing. The path
became knowable at the receipt of the missing close. The earlier
decision retained its original incomplete view. A later comparison
can match clocks across arms once the range and entry policy are frozen.
[C2 path and prospective comparison](reviews/2026-12-04-failed-breakout-path.md)

### E101. A government index and its linked news release have separate receipt times

DOL's economic-data index linked to the October Employment Situation
edition in the pre-release sample. The observer checks the edition
inside the linked PDF and records both response clocks. In the test,
an index at the scheduled time and a PDF one second later only
established the copy once the PDF was received. The clock records
availability through the DOL copy service.
[DOL publication-copy observation](reviews/2026-12-04-employment-quote-window.md#department-of-labor-post-release-copy)

### E102. A successful response can contain no qualifying quotes

The original combined IEX audit verified a fixture with HTTP 200 and
an empty quote map. It now checks SPY and XLF separately and reports
the affected symbol when a quote is absent or unusable. Quote age is
reported independently. The real preflight still verified transport
and showed an unusable XLF quote.
[Regular-entry receipt checks](reviews/2026-12-04-employment-quote-window.md#quote-receipts-at-the-regular-session-decision-clock)

### E103. A paired quote comparison requires both dated receipts

The employment-date and comparison-date snapshots use the same
symbols, feed and local clock. A fixture with one late receipt left
the comparison incomplete. With both valid receipts, the audit
reported differences in quote age and spread for each symbol, tied
to their original receipt hashes.
[Paired cutoff comparison](reviews/2026-12-04-employment-quote-window.md#pairing-the-two-regular-session-observations)

### E104. A current halt board can contain older open notices

The December 4 Nasdaq snapshot contained 22 notices. The most recent
halt dates were December 3 and the oldest was in 2019. The current
and historical feeds use different field names for the listing venue.
The observer retains the local time of each snapshot and keeps prior
notices visible at the cutoffs where they were originally received.
[Public halt notice observations](reviews/2026-12-04-exchange-status-rehearsal.md#current-public-halt-notices-and-their-receipt-times)

### E105. A status announcement can arrive on the quote connection

The IEX preflight acknowledged quotes and trading statuses for SPY
and XLF on one connection. A mixed-frame fixture kept its simultaneous
quote in the quote counts. A resumption event stamped before the release
cutoff arrived just after it and only changed the later replay.
[Same-connection status evidence](reviews/2026-12-04-employment-quote-window.md#trading-status-receipts-on-the-quote-connection)

### E106. Opening status has a receipt clock and a commit clock

An IEX preflight acknowledged status, initial bars and updated bars
for both SPY and XLF. The synthetic run showed how a resumption can
be visible to the receiver at the model cutoff while its frame is
still outside the verified committed prefix. A new subscription also
needs its own status receipt.
[Opening status receipt evidence](../reports/v1-forward-observer-operations.md#direct-exchange-status-receipts-through-the-opening-cutoff)

### E107. A completed archive can establish what was missing at an earlier cutoff

The market-context report waits for the opening capture to finish and
then reconstructs the 10:00 a.m. view. The December 2 archive still
showed 29 bars per symbol at the cutoff. A synthetic resumption from
later in the same completed capture remained outside the 10:00 view.
[Market context at the cutoff](reviews/2026-12-04-employment-quote-window.md#market-context-at-the-publication-and-entry-cutoffs)

### E108. Publisher releases each have their own receipt clock

Publisher preflights retained prior Michigan, New York Fed and Census
issues. Each archive can now replay what was available by the publisher's
scheduled release time and by the study's quote cutoff. The December 11
DSGE schedule is one hour earlier than the Census release, so their
cutoffs are checked independently.
[December 4 publisher receipts](reviews/2026-12-04-employment-quote-window.md#december-4-publisher-receipts-around-1000-am) · [December 11 publisher receipts](reviews/2026-12-04-employment-quote-window.md#december-11-publisher-receipts)

### E109. A rolling reference can cross a falling close

One synthetic pair had a lower second close and an even lower rolling
reference. It crossed the rolling reference and stayed below the fixed
reference. Both arms waited for the full lookback to be received.
[Trailing-average crossing rehearsal](reviews/2026-12-04-trailing-average-crossing.md)

### E110. The news link, document and series arrived on separate clocks

During the December 4 collection, DOL's index listed the new issue
within seven seconds of the embargo time. The linked PDF initially
returned 404. The PDF and the BLS payroll series were both first
verified after the 8:31 a.m. Eastern quote boundary. The verified IEX
capture for XLF supplied two usable updates within a single second
of the after minute. This observation records source availability and
quote coverage across the clock boundary.
[December 4 employment evidence](reviews/2026-12-04-employment-quote-window.md#replaying-the-evidence-at-each-cutoff)

FRED still showed October at 8:45 a.m. Eastern. At 9:30 it
first supplied the November point, which matched the first BLS
API response. [Payroll-series receipts](reviews/2026-12-04-employment-quote-window.md#payroll-series-publication-receipts)

### E111. The SIP archive and IEX stream have different clocks

The delayed December 4 SIP archive recorded usable XLF quote events
in 6 of 60 seconds in the before minute and 43 of 60 seconds in the
after minute. The separate IEX stream received usable XLF updates
in 0 and 1 seconds respectively. The two feeds support different
coverage descriptions. The SIP download preserves event timestamps
and the IEX archive preserves when this collector received each frame.
[Delayed SIP observations](reviews/2026-12-04-employment-quote-window.md#observed-december-4-delayed-sip-quotes) · [IEX receipt observations](reviews/2026-12-04-employment-quote-window.md#observed-december-4-premarket-iex-quotes)

### E112. Opening imbalance quantities depend on their price basis

In Databento's Arca history, paired shares and both imbalance quantities
switched from the indicative match price to the reference price on
November 13, 2025. C8 asks whether the observable core opening imbalance
adds information to a price-only comparator. The fixture keeps the two
bases and the vendor and local clocks distinct. Actual local Arca receipt
and feed continuity remain unverified.
[Opening auction source and comparison design](reviews/2026-12-04-arca-opening-imbalance.md)

An official 2018 packet sample covered one Arca channel and mapped
both SPY and XLF, while supplying no core opening imbalance messages.
The archive verified the older message layout and makes the sample's
coverage limit explicit.
[Public packet sample](reviews/2026-12-04-arca-opening-imbalance.md#public-packet-sample-from-june-2018)

### E113. An opening print and its independent auction confirmation arrive separately

On December 4 the first successful auction poll followed the matching
Arca prints in the delayed SIP stream. The later replay matched both
ETF auction prints at both delayed checkpoints. The original
9:32 a.m. Eastern cutoff still had no verified auction evidence.
The historical reconciliation matched all trades by the capture
deadline. One SPY trade arrived 27.641 ms past the local delayed cutoff
and appeared only in the later receipt-time view.
[December 4 delayed auction observations](reviews/2026-12-04-opening-vwap-definition.md#december-4-delayed-observations)

### E114. A current ETF quote can coexist with incomplete inputs at the same cutoff

Two December 4 IEX requests returned the same XLF quote before 10:00
a.m. Eastern. Only 44 of 77 constituent quotes passed the basket's
five-second diagnostic. The 30-minute opening grid had 29 bars per
symbol, and its last bars arrived 225 ms after the cutoff. Michigan's
December preliminary release and the New York Fed's November index
observations also arrived after 10:00 on the collector's clock.
[Basket cutoff](reviews/2026-12-04-xlf-basket-source.md#observed-december-4-cutoff) · [Employment quote receipt](reviews/2026-12-04-employment-quote-window.md#december-4-regular-session-quote-receipt) · [Opening receipt](../reports/v1-forward-observer-operations.md#full-opening-abstentions-when-evidence-is-missing)

### E115. Historical event coverage can exceed the quote snapshot received before cutoff

The December 4 XLF basket's live IEX receipt had 44 qualifying
constituent quotes. Later IEX history had 49 qualifying latest
events in the same five-second window. Five names updated between
the live response and cutoff on the vendor event clock. The exact
snapshot book matched for 75 of 77 constituents. Two historical
timestamps carried competing books.
[Same-feed basket comparison](reviews/2026-12-04-xlf-basket-source.md#matching-the-live-snapshot-to-later-iex-history)

### E116. A later historical bar can match the observed revision

The December 4 historical IEX snapshot matched 59 original stream
bars across all seven fields. The remaining bar matched the XLF
revision the collector had received by the decision cutoff. The
initial and revised frames retain their own availability times.
[IEX updated-bar comparison](../reports/v1-forward-observer-operations.md#receipt-timing-for-updated-iex-bars)

### E117. Delayed quote receipts carry a measurable arrival clock

The December 4 daytime check received the first SPY and XLF quotes
about 900 seconds after their event timestamps. Historical SIP
matched all eight captured quotes. The Sunday overnight study
will measure the first post-boundary quote on the same receipt clock.
[Delayed quote transport check](reviews/2026-12-04-overnight-quote-rollout.md#december-4-daytime-transport-check)

### E118. Verify the data bytes that replay actually consumes

A synthetic page replacement after checksum verification reached the
archived loader. The current approved loader checks the exact bytes it
passes to Parquet and rejects that replacement. Approval now also
hashes the bytes used to parse the frozen experiment and risk files.
[Replay input binding](../reports/phase-1-approved-replay-clock.md#binding-the-bytes-used-in-replay)

### E119. Opening coverage and full-session coverage can differ on the same feed

On the approved exploration dates, IEX supplied both ETFs' first 30
minutes on 290 of 334 sessions and both full sessions on 15 dates.
SIP supplied both full sessions on all 334 dates. Later strategies
that need an opening signal and a timely exit have separate input
requirements.
[Same-calendar feed coverage](../reports/phase-1-approved-replay-clock.md#iex-coverage-on-the-approved-sip-calendar)

### E120. The historical trades and bars endpoints can disagree

Among 53 first missing IEX opening minutes, 41 contained only odd-lot
trades and 10 returned no trades. Both exceptions came from the
March 10, 2025, open. Historical IEX trades included regular sales
for both XLF and SPY. The bar endpoint returned zero bars for the
entire regular session for either ETF on recheck. The adjacent
sessions reproduced the original counts. The cause remains open.
[Opening minute trade and bar evidence](../reports/phase-1-approved-replay-clock.md#trade-evidence-at-missing-iex-opening-minutes)

### E121. Two-sided quotes can remain available in a missing-bar minute

All 53 selected IEX bar gaps had at least one unambiguous two-sided
quote on the historical event clock. This includes both March 10
opening minutes and all ten minutes with no returned trades. The
latest qualifying event could still precede the minute boundary by
3.844 seconds. A quote-sampled failed-breakout path needs its own
full-range coverage checks and local receipt clock.
[Historical quote coverage](../reports/phase-1-approved-replay-clock.md#quote-coverage-in-the-same-iex-bar-gaps) · [Quote-sampled comparison](reviews/2026-12-04-failed-breakout-path.md#quote-sampled-comparison)

### E122. Quote event clocks and receipt clocks can be verified together

The existing IEX opening connection acknowledged quotes alongside
initial bars, updated bars and exchange statuses for XLF and SPY.
In a December 4 regular-session check, both ETFs had a two-sided
book received by 11:11 a.m. Eastern. The books' event timestamps
were 88.052 ms and 75.851 ms before the boundary, respectively.
The scheduled December 7–10 captures extend this check to all 30
opening minute boundaries.
[IEX quote receipt verification](../reports/v1-forward-observer-operations.md#iex-quote-receipts-at-opening-minute-boundaries)

### E123. Historical quote agreement can coexist with repeated stream messages

The later IEX archive reproduced the receipt-visible quote for each
ETF at 11:11 a.m. Eastern. It matched 11,527 records across the two
symbols. The 47 extra stream messages repeated identities already
present in history. The synthetic comparison separately identified
a late receipt and a historical book absent from the capture. The
December 7–10 follow-up will compare all 30 opening boundaries.
[Same-feed reconciliation](../reports/v1-forward-observer-operations.md#comparing-original-receipts-with-later-iex-quote-history)

### E124. A clean 10:00 quote can follow an ambiguous opening quote

On March 10, 2025, both ETFs had IEX quotes in every opening minute
despite the full-session bar gap. The latest XLF book before 9:59
a.m. Eastern had two reported bid sizes at the same timestamp.
Its bid and ask prices agreed across both records. Both books at
10:00 were unambiguous. The observation distinguishes a price
sample from a full-book sample and leaves the local receipt clock
unverified.
[Three-session opening quote audit](../reports/phase-1-approved-replay-clock.md#opening-quote-coverage-on-the-full-session-iex-bar-gap)

### E125. Agreeing prices can support a research sample while size stays ambiguous

A synthetic failed-breakout path let both versions see the same
initial crossing. Conflicting quoted sizes blocked the full-book
version at the return. The price-only version could record the
return because both books agreed on bid and ask prices and both
displayed positive size. Different prices with an equal midpoint
blocked both versions. A size update received after the boundary
left the earlier sample intact.
[Synthetic agreement-rule comparison](reviews/2026-12-04-failed-breakout-path.md#synthetic-comparison-of-quote-agreement-rules)

### E126. Daily bars can be present during a complete intraday bar gap

On March 10, 2025, Alpaca returned an IEX daily bar for XLF and
SPY. It returned zero IEX one-minute bars across the entire
Eastern date and zero regular-session five-minute bars. SIP had
the full regular-session five-minute grid for both ETFs. Daily
coverage and intraday coverage require separate evidence.
[Bar timeframe comparison](../reports/phase-1-approved-replay-clock.md#which-bar-timeframes-had-the-march-10-gap)

### E127. The March 10 intraday gap spans all seven surveyed symbols

The original six screen ETFs and SPY each had a positive-volume
daily IEX bar on March 10, 2025. All seven had empty IEX intraday
bar responses for the requested windows, while SIP returned the
complete regular minute and five-minute grids. Adjacent IEX
sessions had 545 and 544 out of 546 regular five-minute slots.
[Frozen ETF screen timeframe audit](../reports/phase-1-approved-replay-clock.md#the-intraday-gap-across-the-frozen-etf-screen)

### E128. Both historical feeds retain IEX trades from the missing-bar opening

Separate IEX and consolidated SIP responses matched 560 IEX-venue
trades during the March 10, 2025, opening minute. All seven surveyed
symbols had records carrying the regular-sale code without an
odd-lot code. The IEX intraday bar responses were empty for the
same symbols and date.
[Opening trade records by symbol](../reports/phase-1-approved-replay-clock.md#iex-trades-reported-by-both-historical-feeds-during-the-gap)

### E129. A VWAP definition and wick geometry can be varied on the same clocks

In the synthetic C1 rehearsal, two closes crossed the VWAP that
included the opening auction. They stayed below the version that
excluded it. Changing only the later candle's low changed the wick
geometry and left both recovery checks the same. Each reference
froze at its own bar's start. A trade correction received one
nanosecond later left that reference intact.
[Synthetic recovery and wick comparison](reviews/2026-12-04-opening-vwap-definition.md#synthetic-recovery-and-wick-comparison)

### E130. The five-minute VWAP references need independent receipt clocks

The original December 4 archive verified the auction match at
the delayed two-minute cutoff. The December 7–10 observer will
measure the first five- and ten-minute trade windows separately.
The synthetic fixture kept an XLF trade arriving one microsecond
late out of the earlier count and admitted it at the next cutoff.
The auction poll remains a separate receipt.
[Five-minute reference receipt coverage](reviews/2026-12-04-opening-vwap-definition.md#receipt-coverage-at-two-five-minute-reference-boundaries)

### E131. Both breakout comparisons can share one later receipt cutoff

The synthetic initial-breakout control qualified before the
recovery occurred. The later recovery left that earlier result
intact. At a common later cutoff with a stale quote, both arms
were unavailable even though the recorded path showed a completed
recovery. This keeps earlier path evidence and current input
eligibility distinct.
[Common-clock control rehearsal](reviews/2026-12-04-failed-breakout-path.md#common-clock-control-rehearsal)

### E132. A receipt can verify while an input remains unavailable

The December 7–10 status check tracks the delayed SIP reference,
opening IEX quotes, and same-feed historical comparison on their
own schedules. In the fixture, IEX quote receipts verified at the
same opening where two final bars arrived after cutoff. A separate
fixture verified a comparison that contained a historical quote
received after its minute boundary. The December 4 archive check
showed all three records pending for each of the four future sessions.
[Scheduled observation receipts](../reports/v1-forward-observer-operations.md#scheduled-observation-receipts)

### E133. A bar update can change which breakout stages are knowable

A synthetic opening-bar update raised the range high to the same
price as the later closes. The revised view had no breakout while
the earlier cutoff still showed the first-published recovery. A
separate update supplied an inside-range close. The return and
recovery both became knowable at the update's receipt time. The
shared receipt selection code reproduced the retained December 4
IEX verification exactly. [Bar revision rehearsal](reviews/2026-12-04-failed-breakout-path.md#first-published-versus-updated-minute-bars)

### E134. A falling close can cross the updated VWAP

In the synthetic VWAP comparison, a close of 100 followed a close
of 101. The updated references had fallen below 100, while both
frozen references stayed above it. A second pair rose to 104 and
crossed both frozen references, while the updated references had
risen above 104. The distinction held on one- and five-minute
fixtures with and without the auction print.
[Frozen and updated VWAP comparison](reviews/2026-12-04-opening-vwap-definition.md#frozen-and-updated-references-on-the-same-closes)

### E135. An opening range needs later receipts to show recovery

The 30-minute IEX capture ends before the first minute boundary
after the range. A separate December 11 capture is scheduled to
record 15 more boundaries on the same connection. In the synthetic
check, a SPY quote showed up in the later IEX history for 10:01 but
its original receipt arrived one microsecond after that cutoff.
[Post-range observation](reviews/2026-12-04-failed-breakout-path.md#post-range-quote-observation)

### E136. A VWAP reference and a candidate close have separate receipt clocks

The delayed VWAP references use trade cutoffs at 9:50 and 9:55
a.m. Eastern. The candidate closes use nominal delayed cutoffs at
9:55 and 10:00 a.m. The December 4 preflight received XLF and SPY
bars 11.829 ms and 21.686 ms after nominal delayed completion.
The December 11 capture will track both clocks on the same feed.
[Delayed close receipts](reviews/2026-12-04-opening-vwap-definition.md#completed-closes-on-the-delayed-clock)

### E137. A delayed close does not move the VWAP reference cutoff

In the synthetic replay, a trade received after 9:55 stayed
outside both reference windows, even though it was visible by
10:00. A close available one microsecond after 10:00 completed the
comparison at its receipt time. The reference windows retained
their original event and receipt cutoffs.
[Reference and close checks](reviews/2026-12-04-opening-vwap-definition.md#rehearsing-the-reference-and-close-cutoffs-together)

### E138. A five-minute candle inherits its last component receipt

The December 4 delayed SIP replay found four of five usable
minutes for both symbols at the nominal 12:35 p.m. Eastern cutoff.
The last minute completed the SPY candle 18.767 ms later and the
XLF candle 21.299 ms later. The replay retained the original
12:15–12:20 p.m. exchange interval for both candles.
[Five-minute receipt replay](reviews/2026-12-04-opening-vwap-definition.md#building-the-completed-candle-from-its-minute-receipts)

### E139. Two receipt reports must identify the same capture

The December 11 summary binds the delayed SIP auction and candle
reports to the same capture checksum when both are present. It
reports nominal and later candle availability and counts IEX
reconciliation outcomes separately before and after the opening
range. The December 4 preflight showed all four December 11
receipts pending.
[December 11 opening research summary](../reports/v1-forward-observer-operations.md#december-11-opening-research-summary)

### E140. Price agreement added two historical quote boundaries

Price-only agreement admitted one extra XLF quote boundary on
March 7 and one on March 10, 2025. Both rules admitted all 30
boundaries on March 11. Those historical counts use event times.
Both rules admitted all five boundaries in the December 4
regular-session capture with original receipt times.
[Recorded quote agreement](reviews/2026-12-04-failed-breakout-path.md#quote-agreement-in-recorded-data)

### E141. Recovery history can outlast the move above the range

In the synthetic common-cutoff check, a midpoint equal to the
range high failed the strict above-range requirement for both the
initial-breakout control and the recovery arm. The earlier recovery
remained in the path. A later midpoint above the high passed the
current-price check again. The check that required the recovery to
hold at every scheduled sample still recorded the earlier break.
[Recovery at the comparison cutoff](reviews/2026-12-04-failed-breakout-path.md#recovery-history-and-price-at-the-comparison-cutoff)

### E142. A dated prior close, a minute bar and a quote have their own receipts

The December 3 official SPY close was in the archive before the
December 4 opening checkpoint. The 10:00 a.m. IEX minute bar
arrived 224.659 ms after cutoff. The separate IEX quote response
was received at 9:59:58.433422 a.m. Eastern. The first C3 audit
preserves each source and clock. The afternoon quote and the
current official close were still pending.
[C3 price mark receipts](reviews/2026-12-04-c3-price-mark-receipts.md)

### E143. Corporate-action processing and effective dates have different roles

The December 4 issuer response arrived before the opening cutoff
and had no matching distribution record. The Alpaca response was
received after cutoff and stayed in the later evidence view. The
audit queries by processing date and checks the returned ex-dates
and effective dates for the interval between sessions. It keeps
the price-normalization policy open.
[Corporate-action receipt check](reviews/2026-12-04-c3-price-mark-receipts.md#corporate-action-evidence-by-the-opening-cutoff)

### E144. An opening trade subtotal has a receipt clock

IEX's published SPY minute bars supplied counts for 29 minutes at
10:00 a.m. Eastern on December 4, totaling 2,182 reported trades.
At the capture deadline the final minute brought the subtotal to
2,210. A synthetic later revision showed why a revised subtotal
can fall while the original cutoff retains its earlier evidence.
[Trade count at the opening cutoff](reviews/2026-12-04-c3-price-mark-receipts.md#trade-count-at-the-opening-cutoff)

### E145. The broker's cutoff comes before the exchange freeze

On a regular SPY session, Alpaca's documented closing-order boundary
is 3:50 p.m. Eastern. NYSE Arca starts its freeze at 3:59 and schedules
the auction for 4:00. The current official close is therefore too late
to inform a submission before the broker boundary. The C3 receipt
audit now places those clocks on the same timeline. It leaves Alpaca's
early-close cutoff and account-level auction eligibility open.
[Closing auction clocks](reviews/2026-12-04-c3-price-mark-receipts.md#closing-auction-clocks)

### E146. Quote age grows between arrival and the decision

The December 4 SPY IEX quote was about 60 ms old on arrival and
1.626 seconds old at the 10:00 a.m. Eastern checkpoint. The C3
audit now shows both ages and the receipt margin. It uses the
scheduled open for both checkpoints, so an older afternoon quote
keeps its session label and its age. The cutoff age limit is open.
[Quote age and receipt margin](reviews/2026-12-04-c3-price-mark-receipts.md#quote-age-and-receipt-margin)

### E147. Historical quote cadence differed between the two checkpoints

Seven SPY IEX minutes supplied 34,083 historical quote records.
On December 1–3, each afternoon minute had a longer gap between
unambiguous two-sided updates than the same morning. The latest
December 3 afternoon records agreed on bid and ask while their full
books differed. December 4's latest historical opening event occurred
after the original snapshot had already arrived. The historical archive
leaves that event's live receipt time unknown.
[Historical quote cadence](reviews/2026-12-04-c3-price-mark-receipts.md#historical-quote-cadence-before-both-checkpoints)

### E148. A live stream can record what arrived by 3:30

The December 4 pilot is timed for 3:29–3:30 p.m. Eastern, with
ten seconds afterward to count late arrivals. The separate REST
snapshot remains useful as a single real observation. Synthetic
frames verified that a late receipt cannot replace the latest quote
visible by the cutoff. The provider run recorded 18,055 SPY quote
receipts by 3:30 p.m. and 27 during the grace period.
[Live receipt pilot](reviews/2026-12-04-c3-price-mark-receipts.md#live-receipt-pilot-at-the-late-checkpoint)

### E149. An identical quote can arrive at different times on two transports

The December 4 follow-up matches exact quote records across the
IEX stream, REST snapshot and historical pages for the same minute.
Synthetic replay confirmed that a quote matched in history and the
stream can still have reached the stream after the REST response.
The provider run matched all 18,024 historical records to the stream.
Twenty-seven first matched after 3:30 p.m. Eastern. The quote with the
latest historical event arrived 40.659 ms after the cutoff.
[Quote reconciliation](reviews/2026-12-04-c3-price-mark-receipts.md#reconciliation-across-stream-snapshot-and-history)

### E150. A conference needs its own clock after the statement

The Fed lists December 9 slots at 2:00 and 2:30 p.m. Eastern and
flags the meeting for economic projections. The calendar's link
to the broadcast page still showed October 28 at the December 4
receipt. C9 asks whether quote liquidity needs a second check at
the conference. The scheduled slots are supported by the archived
calendar. The actual statement receipt and conference start remain
open.
[FOMC quote calendar](reviews/2026-12-04-fomc-quote-calendar.md)

### E151. A scheduled window can retain both event time and receipt time

The December 9 FOMC captures are scheduled for one minute before
and after each Fed slot, using IEX quotes for SPY and XLF. Each
launch refreshes and records its calendar evidence. Synthetic
replay retained an older event received after the cutoff in the
later view, and a calendar change stopped a scheduled capture.
The live runs are pending.
[FOMC quote capture](reviews/2026-12-04-fomc-quote-calendar.md#december-9-iex-quote-capture)

### E152. A printed release time and a local page receipt are separate

The October 28 Fed statement has a printed 2:00 p.m. Eastern
release label. The readiness check retrieved that copy on
December 4. The December 9 observer will record the first local
receipt of a validated statement and a separate target-dated
broadcast page. The upcoming poll can narrow the local publication
window. The actual conference start remains open.
[Public statement and broadcast receipts](reviews/2026-12-04-fomc-quote-calendar.md#public-statement-and-broadcast-receipts)

### E153. Spread and update gaps can tell different stories

The three-meeting FOMC context sample covered 114,512 SPY and XLF
IEX quote records. SPY's median spread widened after all three
statement slots. It also widened on the March comparison day.
During the March conference window, XLF's spread held near 2.03 bp
while the longest gap between unambiguous updates roughly doubled.
The historical records establish exchange event times. The December
9 capture will supply a separate view of original receipts.
[FOMC historical quote context](reviews/2026-12-04-fomc-quote-calendar.md#historical-quote-context-for-the-two-clocks)

### E154. The same quote window can have different gaps by feed

The consolidated SIP archive supplied 200,952 quote records for
the same 24 windows. SPY's median spread widened after all three
statement slots in both feeds. During the March 18 conference
window, XLF's longest IEX gap grew while its longest SIP gap
shrank. These are historical event-time observations. December 9's
scheduled collection will observe live IEX receipts.
[SIP and IEX historical quote context](reviews/2026-12-04-fomc-quote-calendar.md#the-same-windows-in-consolidated-sip-data)

### E155. Equal weighting by second can change the spread estimate

After the October 28 statement, SPY's IEX median spread was
1.946 bp by provider record, 2.075 bp by unambiguous quote
timestamp and 6.481 bp with one quote per eligible second. The
statement-window widening persisted in both feeds across all
three dates. Seconds without an update or with an unusable
latest book remain blank.
[Spread sampling by second](reviews/2026-12-04-fomc-quote-calendar.md#equal-weighting-by-observed-second)

### E156. A prospective comparison needs original receipts at the same clocks

The December 16 comparison uses the Wednesday one week after the
FOMC meeting. Its IEX capture uses the same 2:00 and 2:30 p.m.
Eastern clocks, SPY and XLF and per-minute receipt rules. The
calendar separately identifies morning releases on the comparison
date. The records will support a same-clock description, and the
live comparison is pending.
[December 16 comparison](reviews/2026-12-04-fomc-quote-calendar.md#december-16-prospective-comparison)

### E157. A late copy cannot change the spread for its event second

The two live FOMC dates will report spreads using receipts known
by the end of each event second. Replaying the December 4
employment stream gave 50 eligible SPY samples in the minute after
the checkpoint and identified 44 SPY records that arrived after
their own second ended. XLF had no eligible second samples in
that minute. The report preserves these missing samples.
[Live spread samples](reviews/2026-12-04-fomc-quote-calendar.md#live-spread-samples-at-each-seconds-cutoff)

### E158. A same-clock spread comparison needs two completed captures

The live FOMC readout verifies each quote archive and keeps the
first target-dated public response alongside the scheduled clock.
It reports eligible seconds, receipt gaps and quote age for each
verified window. It can compute a meeting-day versus comparison-day
spread change at either clock once both captures at that clock
verify and all four minute medians exist for the symbol. The
December 9 and December 16 captures are pending.
[Live comparison readout](reviews/2026-12-04-fomc-quote-calendar.md#live-comparison-readout)

### E159. An on-time snapshot can be wider than most of its minute

Both December 4 IEX snapshot spreads exceeded the preceding
minute's median across eligible seconds. SPY's historical median
rose from 2.32 to 4.03 bp across 10:00 a.m. Eastern. XLF's stayed
near 1.76 bp even as eligible seconds increased from 53 to 59.
The snapshot keeps its original receipt clock. The surrounding
history has exchange event times and later retrieval receipts.
The December 11 comparison is pending.
[Entry quote context](reviews/2026-12-04-employment-quote-window.md#event-time-quote-context-around-the-entry-cutoff)

### E160. An original quote can reach the stream exactly at the cutoff

The December 11 audit will compare the observed 10:00 IEX
snapshot with the already scheduled opening stream and count
the seconds that supplied a usable book by their own cutoff.
The synthetic fixture received the matching SPY book on the
stream after REST returned and exactly at 10:00. It also confirmed
that different size at the same timestamp does not qualify as a
match. The December 4 live preflight supplied eligible spreads
on both sides of its afternoon checkpoint. December 11 remains
pending.
[Original stream context](reviews/2026-12-04-employment-quote-window.md#december-11-original-stream-at-the-entry-cutoff)

### E161. History can place newer quotes after a REST response

The December 4 snapshot book for each ETF matched one exact
IEX historical record. The completed history shows zero newer
quote timestamps by the REST response and 33 SPY and 19 XLF
timestamps afterward, before 10:00 a.m. Eastern. The original
local receipt times of those later quotes remain unobserved.
The December 11 readout will also have an original stream to
check when matching books reached the receiver.
[Exact snapshot reconciliation](reviews/2026-12-04-employment-quote-window.md#exact-matches-between-the-rest-snapshot-and-iex-history)

### E162. A verified futures quote fills one basket input

The combined XLF audit now checks a selected exact-contract stream
against the same market cutoff as the other inputs. A synthetic
CLI run decoded the mapping and book and cleared the quote alone.
The actual December 4 replay still has incomplete equity coverage
and missing futures, fund position, money-market NAV, and cash and
margin evidence. A futures quote supplies separate evidence from
the fund's position and balances.
[Combined futures audit](reviews/2026-12-04-xlf-basket-source.md#futures-evidence-in-the-combined-audit)

### E163. Fresh SIP history reproduced the frozen minute bars

An independent historical SIP retrieval matched all 323,460
regular-session XLF and SPY bars on the approved exploration and
validation dates, with zero missing minutes and zero differences
in open, high, low, close, or volume. The audit rebuilt the
normalized data from all 59 retained response pages. The
agreement verifies historical reproducibility. The original
market receipt clocks remain unknown.
[SIP replay data recheck](../reports/phase-1-approved-replay-clock.md#independent-sip-retrieval-on-the-approved-replay-dates)

### E164. The frozen bars carry their original response receipts

The approved dataset's 323,460 SIP bars matched their original
page hashes and retrieval clocks. The audit rebuilt 318,579 bars
from 57 original pages. The final referenced page for each ETF
stayed unopened and supplied manifest linkage for the remaining
4,881 approved bars. The separate, date-bounded SIP recheck
matched those minutes as well.
[Original page lineage](../reports/phase-1-approved-replay-clock.md#original-source-page-lineage)

### E165. The final minute determined when each five-minute candle was usable

Across the December 2 and December 4 IEX openings, all 24
five-minute SPY and XLF candles lacked their last minute at
the nominal close. The complete input arrived 52.585 to
228.635 ms later. On December 4, the eligible revision changed
the volume of XLF's 9:35–9:40 Eastern candle. Its open, high,
low, and close stayed equal across the two versions.
[Five-minute IEX receipts](../reports/v1-forward-observer-operations.md#receipt-timing-for-five-minute-iex-candles)

### E166. Receipt and disk commit have separate cutoff clocks

The opening collector can record the sync return time and byte
boundary of each raw frame. In the test, the last minute arrived
at the candle close and its sync returned one microsecond later.
The disk-clock view delayed the complete candle until that
later time. The December 7–11 IEX captures will record this
clock alongside the original receipt times. A December 4
live minute verified both frame commit receipts, with sync
returns 0.485 ms and 3.913 ms after receipt.
[Frame commit receipts](../reports/v1-forward-observer-operations.md#frame-commit-receipts-for-opening-candles)

### E167. The last equity minute behaved differently across two monthly expirations

C10 asks whether a later closing quote check adds information
on monthly expiration Fridays. The October and November pairs
covered 372,792 archived quote records. SPY's final-minute spread
change relative to the comparison Friday was higher in October
and lower in November on both IEX and SIP. XLF's median shifted
by less than 0.02 bp between the two windows on all four dates
in both feeds. The December 18 calendar also lists the SPY ex-date
and quarterly Select Sector reweighting.
[Expiration close study](reviews/2026-12-04-expiration-close-quotes.md)

### E168. The expiration comparison needs original receipt clocks

The December 11 and December 18 IEX observers will record SPY
and XLF around the same 3:49–3:50 and 3:59–4:00 p.m. Eastern
windows used in the historical study. The replay samples books
that arrived by their event-second cutoff and excludes quotes
stamped exactly at the equity close. The scheduled readouts
remain pending.
[Original IEX collection](reviews/2026-12-04-expiration-close-quotes.md#original-iex-receipt-collection)

### E169. Both SIP endpoints identified the same eight Arca closing prints

The historical auction and trade endpoints agreed on the event
timestamp, share count, and price for both ETFs on all four C10
Fridays. The print timestamps fell 19.628–337.181 ms after the
scheduled close. SPY auction share counts were higher on both
monthly expiration dates than on their comparison Fridays. XLF
share counts declined in the October pair and rose in the
November pair. These are completed auction observations from
later API retrievals. Pre-close quote observations retain their
own event and receipt clocks.
[Arca closing auction records](reviews/2026-12-04-expiration-close-quotes.md#nyse-arca-closing-auction-prints)

The December comparison now has a scheduled 4:25 p.m. Eastern
historical SIP retrieval on each Friday. The two scheduled
retrievals are pending.
[Delayed SIP collection](reviews/2026-12-04-expiration-close-quotes.md#delayed-sip-auction-collection)

### E170. The comparison Friday also has expiring option series

OCC's December 4 series snapshot listed 193 calls and 193 puts
under the SPY root for December 11. XLF had 38 of each. For
December 18 the corresponding counts were 262 and 64 per side.
The local receipt clock establishes when these reports were
available. The public file lacks an effective date for the
reported open interest, so the comparison records only listed
series coverage.
[OCC series evidence](reviews/2026-12-04-expiration-close-quotes.md#listed-option-series)

### E171. Dated open interest covered 1,645 of 2,008 expired contracts

Alpaca returned contracts for both ETFs on all four historical
C10 Fridays, including both comparisons. Every populated
open-interest field was dated to the preceding exchange
session. The other 363 contracts had missing fields. The
historical request receipts establish when this audit could
first use the catalog. Original publication times remain
unknown.
[Historical option catalog coverage](reviews/2026-12-04-expiration-close-quotes.md#historical-option-catalog-coverage)

### E172. The latest retrievable open interest can lag a session

Alpaca and OCC agreed on the 1,114 listed contracts in the four
December 4 snapshot comparisons. Alpaca supplied 925 dated
open-interest values. Every one carried December 2, even though
December 3 was the latest completed session. The catalog's
receipt clock and the vendor's effective date are both needed
to tell when a particular value was observable and how old it was.
[Prospective dated coverage](reviews/2026-12-04-expiration-close-quotes.md#dated-open-interest-before-the-quote-window)

### E173. Matching historical bars can still have been late at the cutoff

The December 4 five-minute preflight matched all ten original
delayed SIP bars against a later historical SIP request. All
70 bar fields agreed. Every original bar arrived 17.380–27.605 ms
after its own nominal delayed cutoff. The historical copy
reproduced the values, and the earlier frame journal supplied
their availability times.
[Same-feed minute comparison](reviews/2026-12-04-opening-vwap-definition.md#same-feed-historical-minute-comparison)

### E174. The same quote reached the stream before the REST response

The December 4 SPY stream contained the exact REST snapshot
quote 35.474 ms before the REST response arrived. By the
3:30 p.m. Eastern cutoff, the stream had received 18,055
records from the observed minute. The next ten seconds supplied
27 more. The stream's latest eligible SPY quote event was
93.393 ms old at cutoff. The REST snapshot's was 1,681.671 ms
old. The recorded arrival times preserve that distinction.
[Original late-window receipts](reviews/2026-12-04-c3-price-mark-receipts.md#december-4-original-receipts)

### E175. Historical SIP counts have their own archive clock

SPY's December 1–3 forward SIP snapshots had valid counts for
every regular-session minute. The opening half-hours reported
55,551–71,989 trades under Alpaca's bar rules. Every source page
arrived after its session close. This establishes historical
coverage for the sampled clocks while preserving the separate
IEX receipt evidence for the live opening count.
[SIP count coverage](reviews/2026-12-04-c3-price-mark-receipts.md#historical-sip-trade-count-coverage)

### E176. The December 1 opening subtotal was available before 3:30

The 10:17 a.m. Eastern opening SIP response carried 71,989
reported SPY trades across 30 minutes. The full-session archive
later matched each minute. Rechecking at the 3:30 p.m. cutoff
exposed the original opening count while the later snapshot
remained pending.
[December 1 comparison](reviews/2026-12-04-c3-price-mark-receipts.md#december-1-opening-snapshot-before-the-late-cutoff)

### E177. Exchange codes need the context of their feed

The prelaunch BOATS archives carried `B` on both sides of all
6,703 usable quotes. Alpaca's stock-exchange table labels `B`
as Nasdaq BX. The overnight audit retains raw BOATS codes and
scopes the table to SIP. The launch readout will count each
displayed quote side at its own event and receipt clocks.
[Overnight venue observations](reviews/2026-12-04-overnight-quote-rollout.md#exchange-codes-on-the-bid-and-ask)

### E178. Overnight event, trade and settlement dates can differ

Under NYSE Arca's published schedule, a hypothetical Sunday
December 6 execution at 9:00 p.m. Eastern has a Sunday event
date and a Monday trade date. The broker calendar gives that
trade date Tuesday settlement. The Christmas Eve overnight
example settles on December 28. The quote archive keeps the
actual timestamps and civil dates for its records.
[Overnight calendar audit](reviews/2026-12-04-overnight-quote-rollout.md#nyse-arca-trade-date-and-settlement-calendar)

### E179. Overnight price bands can arrive before the first quote window

CTA schedules overnight band and status publication before
the 9:00 p.m. Eastern trading start. The December 4 preflight
confirmed both subscriptions for SPY and XLF. The Sunday
capture starts at 9:08 p.m. on the delayed feed, recording
the reference messages alongside quotes on the same connection.
Launch receipt evidence is pending.
[Price-band and status receipts](reviews/2026-12-04-overnight-quote-rollout.md#price-bands-and-trading-status-receipts)

### E180. SPY’s issuer close still showed the prior session just after the bell

The State Street SPY page still showed the December 3 official close
at 4:10:06.334818 p.m. Eastern on December 4. The response body matched
the ones received just before and just after the bell. Five supplemental
samples through 6:00 p.m. add checkpoints before the regular 6:25 p.m.
capture. The audit records the last earlier-date receipt and the first
verified receipt for December 4, when available.
[SPY close receipt review](reviews/2026-12-04-c3-price-mark-receipts.md#timing-of-the-dated-issuer-close)

### E181. Three December 3 SPY closing prices agreed

The Arca closing trade and official-close record arrived in the same
historical SIP response as distinct events. Their exchange timestamps
were 89.256 ms apart, and their prices matched each other and State
Street's dated closing price. The SIP request happened the next day,
so original exchange-feed delivery times remain unknown.
[SPY exchange and issuer close comparison](reviews/2026-12-04-c3-price-mark-receipts.md#exchange-close-messages-and-the-issuer-field)

### E182. Matching quote prices can conceal a size conflict

C11 asks whether the balance of displayed bid and ask size on one
venue adds information about the next midquote move there. The IEX
SPY receipt pilot found an unambiguous book at 59 of 60 one-second
boundaries. At 3:29:25 p.m. Eastern, two quotes at the latest visible
event time had matching prices and different size pairs. A price-only
input had agreement at that boundary. The proposed size input was
unresolved. [Displayed-size receipt pilot](reviews/2026-12-04-iex-displayed-size.md)

### E183. The December 4 Arca closing trade and official-close record matched

The December 4 SIP page received at 4:20:05 p.m. Eastern showed a
closing trade and an official-close record with the same price. Their
exchange event clocks were about 100 ms apart. The replay withheld
both until the page arrived. At that check, the archive was still
awaiting a State Street receipt dated December 4.
[SPY exchange close check](reviews/2026-12-04-c3-price-mark-receipts.md#exchange-close-messages-and-the-issuer-field)

### E184. Later quote history changed the visible book at most second boundaries

The historical event-time grid and receipt-time stream agreed on the
latest event and quote terms at nine of 60 second boundaries. The
historical grid selected a newer event with the same availability
status at 49 boundaries. Two other boundaries showed conflicting
historical books while the live stream had usable books at the time.
[One-second history comparison](reviews/2026-12-04-iex-displayed-size.md#what-later-iex-history-can-reconstruct)

### E185. Recovery completed the archive several hours after the session

After the December 4 network failure, the five missing bar and quote
files had page receipts around 7:05 p.m. Eastern. The verifier now
checks those clocks against the normalized quote rows and requires
those rows to leave original receipt and replay availability fields
empty. The active-interval manifest proves coverage by the recovery
check, with individual page receipt times unknown.
[Recovery clocks](../reports/v1-forward-observer-operations.md#historical-quote-retrieval-and-replay-clocks)

### E186. Byte-identical tapes can have different retrieval histories

A separate December 4 retrieval reproduced all eight pages of the XLF
active-interval tape. The new receipt records give the exact local HTTP
clock for each page of that retrieval. The existing archive still has
unknown page clocks. The collector ties each receipt to its own request
and response bytes, so a retry retains its own chronology.
[Active-interval receipt drill](../reports/v1-forward-observer-operations.md#active-interval-page-receipt-records)

### E187. History can hide conflicts in the live displayed book

At 11:10 a.m. Eastern the original IEX minute showed one SPY and two
XLF boundaries with conflicting latest books. At one boundary per
symbol, the latest live quotes agreed on prices and differed in size.
Later history selected a newer usable book at both boundaries. The
afternoon pilot also showed the reverse, when the later historical
book conflicted and the stream had been usable.
[Late-morning replication](reviews/2026-12-04-iex-displayed-size.md#december-4-late-morning-replication)

### E188. The opening study fixes its boundaries before the next captures

The December 7–10 opening study uses the existing IEX quotes for
XLF and SPY. It checks every second from the opening through 10:00
a.m. Eastern, using local receipt time for visibility. Each later
historical comparison waits for that ETF's last page. The December 4
opening capture had a bar subscription, so the audit recorded a missing
quote subscription for that session.
[Full opening receipt study](reviews/2026-12-04-iex-displayed-size.md#december-7-to-10-opening-observations)

### E189. A historical bar download needs a plausible retrieval clock

A synthetic approved page carried a retrieval clock before the first
bar ended. The Phase 1 replay loader now rejects that page before
constructing observations. The observed historical API retrieval clock
and the assumed bar-end replay clock remain separate fields.
[Historical bar retrieval check](../reports/phase-1-approved-replay-clock.md#historical-bar-retrieval-can-only-follow-completion)

### E190. A session date can be present while the closing minute is missing

A synthetic shortened session kept its date and valid snapshot hashes
after losing its final minute. The approved split loader now checks the
entire exchange minute grid and rejects that case before returning the
data. The complete 210-minute session passed the same check.
[Approved split minute-grid check](../reports/phase-1-approved-replay-clock.md#the-approved-split-requires-the-full-scheduled-minute-grid)

### E191. A spread can rank differently in cents and basis points

At 11:10 a.m. Eastern on December 4, XLF's median IEX spread was 1 cent
and 1.762580 basis points. SPY's was 5 cents and 0.684397 basis points
on the same receipt grid. C12 records a future comparison using the
effective tick for each symbol and date. That input remains unresolved.
[Spread-unit receipt pilot](reviews/2026-12-04-iex-spread-units.md)

### E192. A repeated configuration key can hide an open decision

A synthetic configuration set the same hypothesis horizon to `null` and
then `5`. The YAML reader kept `5`, so the review listed no open decision.
Configuration loading now rejects repeated explicit keys and points to
the repeated definition. Explicit overrides of inherited YAML defaults
still work. [Configuration checks](../tests/test_config.py)

### E193. A per-sale cost assumption and a daily broker fee can differ

Alpaca's September schedule adds a buy- and sell-side CAT fee and rounds
each fee type once per account day. Buying and selling one share in the
synthetic check produced 3 cents under the published schedule and 2 cents
under the frozen replay rules. Two buys and two sells on the same day
produced 3 cents and 4 cents respectively. Actual statement charges remain open.
[Fee arithmetic and broker source](../reports/phase-2-replay-protocol-draft.md#december-4-check-of-the-published-fee-schedule)

### E194. Replay configuration paths share the holdout boundary

The approved split loader now checks the experiment, risk, and approval
paths before opening any of them. Scratch fixtures confirmed that a
symlink from each configuration file into holdout stops at intake.
[Phase 1 replay entry-point checks](../reports/phase-1-approved-replay-clock.md#checks-at-the-replay-entry-point)

### E195. The spread ranking reversed at 54 of 60 matched seconds

At 11:10 a.m. Eastern on December 4, XLF was narrower in cents at every
matched IEX boundary. SPY was narrower in midpoint basis points at 54.
The opening follow-up fixes 1,800 boundaries per session on December 7–10
and counts only seconds where both ETFs have a usable quote when comparing
their widths. [Spread-unit opening study](reviews/2026-12-04-iex-spread-units.md#december-7-to-10-opening-study)

### E196. The latest issuer page can go stale after the target first appears

The SPY close publication audit now records the first receipt for each
observed price version and the latest verified page. A synthetic sequence
showed the prior session again after the expected date had arrived. The
sequence kept the first receipt and separately recorded the stale page.
The 8:05 p.m. Eastern check on December 4 still showed December 3,
with the same body as the 7:05 p.m. receipt.
[SPY close publication check](reviews/2026-12-04-c3-price-mark-receipts.md#timing-of-the-dated-issuer-close)

### E197. The best odd-lot offer needs its own receipt and update state

C13 compares an entry price check using the national best offer with one
that also considers a better odd-lot offer with sufficient displayed size.
The archived Alpaca quotes supplied one price per side. A 64 KiB slice of
NYSE's public sample supplied distinct odd-lot fields with blank, zero,
and positive side values. A live odd-lot receipt source remains open.
[Odd-lot source and field audit](reviews/2026-12-04-odd-lot-quote-fields.md)

### E198. Equal-time CTA updates need per-symbol sequence checks

The public BOLO prefix had 161 sequence reversals between symbols at the
same SIP publication time. Sequences increased within each symbol. The
decoder applies each complete publication group and preserves the difference
between an unchanged side, a clear and a replacement. It reconstructed
6,412 rows and withheld the final group at the byte boundary.
Targeted follow-ups confirmed SPY on channel 20 and XLF on channel 24.
Matching national best offers and original local receipt times remain open.
[CTA book reconstruction](reviews/2026-12-04-odd-lot-quote-fields.md#reconstructing-cta-updates-in-publication-order)

### E199. The CTA reference file distinguishes a share count from its receipt clock

The first CTA file observed for December 7 assigned a 40-share round lot
to SPY, 100 shares to XLF, and a one-cent quote increment to each. The
filename time and local body receipt differed by more than four minutes.
The file's SPY closing-price fields both agreed with the December 4 Arca
record. [Dated CTA symbol reference](reviews/2026-12-04-odd-lot-quote-fields.md#dated-lot-sizes-and-quote-increments)

### E200. Historical SIP clocks can align the odd-lot and round-lot offers

Two exact clock matches in the ticker A control agreed with the native
national offer and bid fields. In the same six-second premarket window,
18 SPY and 51 XLF clocks paired a positive-size odd-lot offer with a
unique two-sided Alpaca SIP quote. The raw ETF national messages and
original local receipt times remain unverified.
[Historical offer clock comparison](reviews/2026-12-04-odd-lot-quote-fields.md#matching-historical-offer-clocks)

### E201. CTA's odd-lot playback fixture has two checksum mismatches

All seven blocks in the legacy CQS fixture passed CTA's checksum. Two
blocks in the odd-lot fixture failed. The test still locates the two
positive odd-lot sides inside the participant quote and the explicit
absence markers in the round-lot block. Production capture remains a
separate evidence requirement.
[Public CQS wire playback](reviews/2026-12-04-odd-lot-quote-fields.md#public-cqs-wire-playback)

### E202. Six production SPY messages carried both offers

All 72,419 complete blocks in a bounded September 21 vendor capture
passed CTA's checksum. During the first 92 milliseconds after the
regular open, six SPY messages paired a four-share odd-lot offer with
a national offer one cent higher. All 153 XLF quote messages marked
both odd-lot sides absent at those updates. The vendor capture clock
and the project's later HTTP receipt are both retained.
[Production CQS packet sample](reviews/2026-12-04-odd-lot-quote-fields.md#a-production-cqs-packet-sample)

### E203. The second December 7 CTA reference edition arrived at 8:42 p.m.

The scheduled December 4 probe verified the 8:34:25 p.m. Eastern edition
at 8:42:05.716616 p.m. Eastern. Its 7,732-row body matched the 8:13:25
p.m. edition byte for byte. Both list a 40-share round lot for SPY, a
100-share lot for XLF, and a one-cent price increment for each.
[Dated CTA symbol reference](reviews/2026-12-04-odd-lot-quote-fields.md#dated-lot-sizes-and-quote-increments)

### E204. Calendar quote fields can be bound to the archived response

The forward verifier now regenerates normalized quotes from the preserved
provider response. A fixture with matching file hashes and a changed ask
failed, as did one with a changed quote condition. The deployed recovery
job verified 13,055 XLF rows across all 15 due windows. Those rows retain
their historical retrieval clocks and leave replay availability empty.
[Forward calendar quote integrity](../reports/v1-forward-observer-operations.md#calendar-quote-fields-checked-against-the-original-response)

### E205. Bar values need their own integrity check

The registered minute-grid check passed scratch data with a changed
normalized volume and a separate fixture with invalid OHLC values.
The recovery checker now detects both by comparing the archive to its
original response and applying the standard bar quality rules. The
deployed job verified all 3,900 archived XLF and SPY minute bars.
[Forward minute-bar integrity](../reports/v1-forward-observer-operations.md#forward-minute-bars-checked-against-original-responses)

### E206. Effective tick widths use the CTA edition received by the open

The opening spread audit now joins each IEX sample to the latest CTA
edition listed and received by the opening bell. A preflight verified
the December 7 reference at one cent per tick for SPY and XLF. The
December 7 quote capture is pending. The next three CTA captures
are scheduled for the December 8–10 openings.
[Opening spread study](reviews/2026-12-04-iex-spread-units.md#december-7-to-10-opening-study)

### E207. One quote timestamp can carry multiple top-of-book states

C14 compares lagged changes in the displayed book with its latest size
snapshot. The December 4 IEX capture had 281 SPY and 67 XLF timestamps
with conflicting books. Three SPY conflicts became visible after the
first book's local receipt. The study needs a source sequence for
equal-time updates and preserves the original cutoff at each decision.
[IEX quote-order audit and research proposal](reviews/2026-12-04-iex-quote-order.md)

### E208. Native IEX packets carry a separate message sequence

All 144,585 complete segments in a bounded August 2023 IEX TOPS capture
advanced consistently in sequence number and byte offset. Its 147,213
quotes had no repeated event timestamp within a symbol. A fixture
verified that different books at one event time retain their native
order. The December 2026 Alpaca conflicts still lack a native match.
[Native IEX sequence check](reviews/2026-12-04-iex-quote-order.md#native-iex-sequence-check)

### E209. Native and historical IEX prices can align on different clocks

The August 2023 native and Alpaca IEX quotes shared no exact event-clock
matches in the first 11 seconds. All 1,051 Alpaca rows aligned uniquely
by the ordered bid and ask prices. At each aligned row, both reported
Alpaca sizes equaled native shares rounded down to 100-share lots.
That confirms the size representation for this historical sample.
[Historical IEX quote clock and size comparison](reviews/2026-12-04-iex-quote-order.md#same-session-alpaca-clock-and-size-comparison)

### E210. The IEX endpoints agree on sizes and can reorder tied quote updates

In the December 4 windows, all 26,852 eligible bid and ask size pairs
agreed as recorded. None matched after multiplying stream sizes by
the dated CTA round lots. Both endpoints supplied the same set of
distinct books at every shared timestamp, and 677 tied timestamps
listed those books in a different order. The sizes support the
historical REST share convention for these samples.
[Same-event IEX size and order audit](reviews/2026-12-04-iex-displayed-size.md#size-values-and-book-order-at-exact-event-times)

### E211. One-second IEX paths were much scarcer than latest books

The December 4 morning stream supplied a usable latest book at 59 of
60 SPY cutoffs and 58 of 60 XLF cutoffs. Requiring an unambiguous
carry-in and every visible update reduced those counts to 4 and 29.
Afternoon SPY supplied 59 latest books and zero unambiguous paths.
Each cutoff uses only the frames received by that time.
[Receipt-visible quote path coverage](reviews/2026-12-04-iex-quote-order.md#one-second-quote-paths-at-their-receipt-cutoffs)

### E212. Some tied size changes cancel when bid and ask prices stay fixed

For the proposed flow sum, intermediate sizes cancel when each tied
book and its visible neighbors have the same prices. With unambiguous
window endpoints, applying that sufficient condition covered 9 of
60 morning SPY seconds and 54 of 60 morning XLF seconds. No afternoon
SPY second qualified. Native exchange completeness remains open.
[Fixed-price tie coverage](reviews/2026-12-04-iex-quote-order.md#competing-sizes-between-unchanged-quotes)

### E213. Forward quote integrity and retrieval clocks have separate evidence

The health check verified all four due XLF active tapes. The collection
archive had no matching original HTTP receipt clocks for those tapes.
A separate December 4 request reproduced the archived bytes and
verified eight later HTTP receipts. Original market reception remains
unknown in both checks.
[Active-interval receipt coverage](../reports/v1-forward-observer-operations.md#active-interval-page-receipt-records)

### E214. Size ties can also cancel across a change in price

When a tied price is at least as competitive as its neighbors, the
first and last sizes cancel on that side in the proposed flow sum.
This widened December 4 coverage from 9 to 12 morning SPY seconds,
54 to 55 morning XLF seconds, and zero to two afternoon SPY seconds.
The archived evidence counts quote intervals whose visible sum is
independent of tie order under this condition.
[Size-only tie coverage](reviews/2026-12-04-iex-quote-order.md#size-ties-at-a-better-price-than-their-neighbors)

### E215. CTA lists real same-day trade revisions with its own identifiers

The December 3 CXE file listed 839 cancellations and 17 corrections.
Three SPY cancellations and one XLF cancellation came from FINRA.
The date-specific file retains CTA reference numbers and reported
clocks alongside the complete HTTP retrieval time. Projected trade
versions now expose their own local availability times alongside
the provider clocks.
[CTA revision evidence](reviews/2026-12-04-opening-vwap-definition.md#cta-same-day-correction-and-cancellation-files)

### E216. A native cancellation kept the trade clock and arrived 78 seconds later

The September 21 CTS capture linked a VST cancellation to its
original FINRA trade by the native reference. Both carried the same
original timestamp. The vendor received the cancellation 78 seconds
after the original. The end-of-day CXE row corroborated the revision
clock and terms and carried different identifiers. The December 4
CXE file later supplied six SPY revisions and one XLF cancellation.
[Native CTS revision evidence](reviews/2026-12-04-opening-vwap-definition.md#native-cts-cancellation-with-its-earlier-trade)

### E217. A post-close capture will check whether Alpaca delivers trade revisions

The December 3 and 4 CTA files put ETF cancellations shortly after
4:15 p.m. Eastern. The December 7–10 delayed-SIP observations use a
fixed 4:04–4:18 p.m. exchange-time window and a separate nightly CTA
file. The live preflight acknowledged both trade symbols and omitted
both revision channel fields. The capture will record the messages
that actually arrive and match any earlier trade it received.
[Prospective post-close revision observation](reviews/2026-12-04-opening-vwap-definition.md#prospective-delayed-sip-revision-observation-after-the-close)

### E218. The post-close CTA window contained revisions on both reference days

The 4:04–4:18 p.m. Eastern CTA window contained two SPY cancellations
and one XLF cancellation on each of December 3 and 4. December 4 also
contained a SPY correction. The delayed-SIP comparison now runs after
the nightly CTA retrieval and requires receipt evidence from both
sources before it records a dated comparison.
[CTA and delayed-SIP coverage](reviews/2026-12-04-opening-vwap-definition.md#prospective-delayed-sip-revision-observation-after-the-close)

### E219. Arca's close-correction records repeated the original price

The wider historical SIP request found two Arca SPY condition `9`
records each on December 3 and 4, around 4:10 and 6:30 p.m. Eastern.
Each record repeated its day's official closing price. Both fell
beyond the one-minute auction sample. The audit can reproduce the
event timestamps and the later HTTP receipt for every page. The
original delivery times remain unknown.
[Arca close correction evidence](reviews/2026-12-04-c3-price-mark-receipts.md#arca-close-corrections-through-8-pm-eastern)

State Street's fund market price section still showed December 3
at the scheduled 10:05 p.m. Eastern check on December 4. The latest
verified response repeated the 8:05 p.m. body, and the archive still
has zero verified issuer close versions for December 4.
[Issuer close receipt evidence](reviews/2026-12-04-c3-price-mark-receipts.md#timing-of-the-dated-issuer-close)

### E220. The issuer collector missed its slot during battery sleep

The December 4 after-close collector started during a maintenance
wake, 22 minutes past its scheduled time. All twelve issuer requests
failed. Later successful requests still showed December 3. The deployed
collector now retries transient failures once and keeps the receipt for
each attempt. A recovery therefore carries the time it actually arrived.
[Issuer collector recovery](reviews/2026-12-03-sector-official-close-source.md#december-4-late-launch-and-recovery)

### E221. Historical SIP broadened XLF basket quote coverage at 10 a.m.

The two historical feeds covered different XLF constituents in the
same five-second window. At the December 4 cutoff, SIP covered 74 of
77 equities and 99.005113 published fund-weight points. IEX covered
49 and 75.528252 points. Two constituents qualified only on IEX and
one on neither feed. The live IEX receipt covered 44 equities. Later
IEX history recovered the same 44 at that receipt's event-time limit.
The paired comparison became available at 10:16:48 a.m. Eastern.
Original delivery times for the historical events remain unknown.
[Paired XLF basket quote evidence](reviews/2026-12-04-xlf-basket-source.md#comparing-constituent-coverage-at-the-two-clocks)

### E222. A trailing reference and an opening range can admit different sessions

At 10:01 a.m. Eastern on the approved exploration dates, 326 of
334 XLF IEX sessions supported some positive C5 lookback. Only
298 also had the full H1 opening range and its test pair. The audit
measures the maximum contiguous trailing window at each of the
first five post-range cutoffs. A future comparison can use the
recorded common cohort for its chosen lookback. The historical
bars use their bar-end availability assumption.
[C5 common-cohort coverage](reviews/2026-12-04-trailing-average-crossing.md#input-coverage-on-the-approved-exploration-and-validation-dates)

### E223. A received bar can still be missing from the committed view

The December 11 IEX follow-up now reports H1 and C5 input coverage
at each minute boundary from 10:01 to 10:15 a.m. Eastern, using both
local receipt and disk commit times. A fixture kept a bar out of the
committed view when its sync finished one microsecond after the
cutoff. The deployed verification and reconciliation scripts replayed
the synthetic capture. The market observation is still pending.
[December 11 bar coverage](../reports/v1-forward-observer-operations.md#post-range-h1-and-c5-bar-coverage-on-december-11)

### E224. The distribution processing date followed the ex-date

State Street and Alpaca agreed on the record date, payment date and
per-share amount for all twelve XLF and SPY distributions in the
approved periods. Alpaca's processing date equaled the payable date
in each case. It fell 2–3 calendar days after the ex-date for XLF and
40–42 days afterward for SPY. These histories establish the terms.
Original publication and account credit times remain unobserved.
[Approved-date distribution audit](../reports/phase-1-next-steps.md#cash-distributions-on-approved-dates)

### E225. The historical dividend adjustment still scaled the last validation day

Fresh raw SIP bars matched all 323,460 approved XLF and SPY
symbol-minutes. Split-only prices agreed with raw prices. Both
dividend-adjusted modes changed prices in every paired minute and
preserved volume. A dated symbol-mapping request on the last
validation day reproduced the same adjusted bars as skipping
mapping. The archived adjustment factors describe values retrieved
in December. Their original publication times remain unknown.
[Approved SIP adjustment audit](../reports/phase-1-next-steps.md#raw-and-adjusted-sip-bars-on-approved-dates)

### E226. A verifier can import and still reject another job's receipt

The December 6–11 preflight successfully imported all 55 Python
entry points checked. A replay then exposed an old quote-agreement
reader that rejected the newer 45-minute verification. The deployed
quote-agreement and C3 mark readers now use the producer's verifier.
They accepted the same synthetic receipt and replayed their
respective December 4 evidence.
[Scheduled deployment preflight](../reports/v1-forward-observer-operations.md#deployment-preflight-for-december-611)

### E227. Clearing can stay open when the exchange closes

Both Alpaca calendar endpoints agreed with the local NYSE trading
calendar for all 417 approved sessions. Settlement differed from the
next trading day on five dates. Four bank holidays delayed settlement
past the next trading session. The January 9, 2025 day of mourning
settled January 8 trades one day before the next trading session. The
published-date lookup and synthetic cash test now cover that case.
[Approved settlement dates](reviews/2026-12-04-equity-settlement-calendar.md#trading-and-settlement-on-the-approved-dates)

### E228. The synthetic order journal recovers published settlement dates

The journal can freeze a published settlement date at the opening
decision. After reopening, the October 11, 2024 fixture recovered a
credit due October 15 and the January 8, 2025 fixture recovered one due
January 9. Evidence arriving one microsecond after the opening decision
blocked journal creation. Evidence at the cutoff was accepted.
[Published dates in the synthetic order journal](reviews/2026-12-04-equity-settlement-calendar.md#published-dates-in-the-synthetic-order-journal)

### E229. A new HTTP response can still show the previous close

At 10:59 p.m. Eastern on December 4, State Street's SPY page still showed
the December 3 close. The body matched the prior sample. The HTTP date
was within the local receipt second and the response requested no cache
storage. The collector now retains these headers with its raw receipt.
The next-open audit still uses the actual receipt of the requested close.
[SPY issuer close receipts](reviews/2026-12-04-c3-price-mark-receipts.md#timing-of-the-dated-issuer-close)

### E230. A later missing minute can block H2 for the rest of the session

H2 needs the full session history through its current candle. H1 can
resume after a gap once its current pair is complete, provided its
opening range was complete. On the approved exploration dates, IEX XLF
bars supplied H1's inputs at 17,674 of the 21,385 scheduled H2 cutoffs
and supplied H2's inputs at 6,385. SIP covered all those cutoffs for both
rules. These counts describe completed-bar coverage under the historical
clock. The original delivery times remain unknown.
[Full-window input audit](../reports/phase-1-approved-replay-clock.md#h1-and-h2-input-coverage-through-the-entry-window)

### E231. Exchange resumption and wick-rule warmup have different clocks

The synthetic rehearsal starts a fresh candle window only after both
the halt and the trade resumption are visible. A one-nanosecond delay
past a five-minute boundary moved the warmup start to the next
boundary. Seven candles later, one missing minute still blocked
coverage until its receipt arrived. A repeat resume left the warmup
clock intact and a second halt invalidated it. A wick rule with a
post-resumption reference remains a research candidate.
[Wick-rule resumption rehearsal](reviews/2026-12-04-exchange-status-rehearsal.md#wick-rule-inputs-after-a-halt)

### E232. A scheduled reopening can leave too few usable bars

The two previously documented Arca trading pauses showed different limits
on a fresh seven-candle window. After DMXU's December 2 scheduled
resumption, the selected 35 minutes contained one usable SIP bar.
After DGZ's December 3 scheduled resumption, the session had just 25
whole minutes available for warmup and two usable bars in that span.
These are later historical bar counts from the scheduled resumption.
The original status and bar receipt times remain unknown.
[Arca halt coverage](reviews/2026-12-04-exchange-status-rehearsal.md#historical-coverage-on-the-two-nyse-arca-examples)

### E233. A missing minute bar can contain trade reports

In the two Arca warmup windows, 51 of 57 minutes without usable bars
also had no historical SIP trade reports. Five contained only odd lots.
The remaining minute contained odd lots and an official-open report.
Applying the provider's documented Tape B conditions found zero reports
that could update both minute-bar price and volume in those 57 minutes.
[Trade evidence from the missing-bar minutes](reviews/2026-12-04-exchange-status-rehearsal.md#trade-reports-in-minutes-without-a-usable-bar)

### E234. Overnight price bands have a separate clearing clock

CTA schedules the clearing of overnight price bands at 4:00 a.m.
Eastern. The December 7 delayed SIP job will record that boundary
separately from the Sunday night opening. The preflight acknowledged
both ETFs. The replay fixture kept a zero-price clearing message out
of the earlier cutoff when it arrived one microsecond late. Actual
clearing-message delivery remains to be observed.
[Early-session capture](reviews/2026-12-04-overnight-quote-rollout.md#the-400-am-eastern-transition)

### E235. The historical comparison can wait without moving the stream cutoff

The December 7 overnight comparison now waits up to 15 minutes for
the archived SIP pages. In the fixture the pages arrived after the
first check. The comparison still counted the same stream frames at
each original cutoff, including the late frame that was visible only
at the capture deadline. A provider refusal ended the wait.
[Overnight reconciliation](reviews/2026-12-04-overnight-quote-rollout.md#comparison-against-the-later-sip-pages)

### E236. The archived screen reproduces the frozen input selection

The screen rerun recovered XLF from the archived quote and listing
inputs. The calendar reproduced the approved date splits, and the
prepared XLF and SPY bars linked back to their original SIP manifests.
Their approved data matched on 161,730 minute and availability rows.
The holdout session count came from the exchange calendar.
[Phase 1 handoff audit](../reports/phase-1-next-steps.md#reproducing-the-phase-1-handoff)

### E237. Archived receipts connect the IEX validation to its original fit

The registry audit verified five registrations. It matched the initial
and prior binding receipts for Huber and Monthly Trend and checked the
deployed Huber files against the checkout. The archived IEX validation
receipt pointed to the verified fit, whose fitter and coverage hashes
still matched. These are provenance checks. The Huber forward outcome
remains pending its observation window.
[Registration audit](experiment-ledger.md#registration-and-receipt-audit)

### E238. The order timeline shows when a fill changed the account

A fresh process reconstructed a synthetic order journal. At the buy's
event time the order still reserved $404. The fill and cancellation
receipts became visible together, releasing the remaining reservation.
The later sale left $100 pending and zero shares. The timeline ties
these checkpoints to the same journal hash used for shutdown checks.
[Synthetic fill timeline](reviews/2026-12-04-exchange-status-rehearsal.md#inspecting-a-synthetic-fill-timeline)

### E239. Matching a fill quote requires both the book and its receipt clock

The timeline can check fill quote fields against a separate synthetic
tape. The decision quote matched by its decision time. The submission
quote matched after the activation event. A book at the fill timestamp
had a different bid size, so the exact fill quote matched only after
its later receipt. An earlier audit cutoff kept that match hidden.
[Quote receipts in the fill timeline](reviews/2026-12-04-exchange-status-rehearsal.md#inspecting-a-synthetic-fill-timeline)

### E240. The local timeline exposes both clocks in one view

The HTML export uses the same synthetic journal snapshot as the JSON
report. In the browser, moving from the fill back to activation removed
the fill from the checkpoint and showed the original $404 reserve. At
the fill checkpoint, the quote table showed two receipts that arrived
after their corresponding stages and within the report cutoff.
[Local fill timeline](reviews/2026-12-04-exchange-status-rehearsal.md#inspecting-a-synthetic-fill-timeline)

### E241. A separate hash binds the visible quote tape

The synthetic timeline records the quote tape hash and visible receipt
count alongside the journal hash. Reordering the tape preserved both
hashes and the matched receipts. Revising an unmatched book's source
identifier changed only the tape hash. The tape grew from five to six
visible receipts when the cutoff reached the late fill quote.
[Quote tape fingerprint](reviews/2026-12-04-exchange-status-rehearsal.md#inspecting-a-synthetic-fill-timeline)

### E242. The issuer close and cash benchmark have different receipt clocks

The December 3 SPY close was in the archive overnight. The December 3
EFFR observation arrived at 9:27:04 a.m. Eastern on December 4. Both
were visible at the 9:32 opening check. One microsecond before the later
receipt, December 2 was still the newest effective EFFR date in the
archive. The February 1 formation check remains pending.
[SPY and EFFR cutoff audit](reviews/2026-12-03-spy-issuer-availability.md#official-close-and-effr-at-the-same-cutoff)

### E243. Daily cash benchmark coverage includes weekends

All 335 dates between the first and last 2019 opening checks had an
EFFR observation in the prior-date vintage. The newest effective date
was two to five days old, and every newest observation matched the
separate New York Fed archive. All twelve previously downloaded monthly
vintages agreed across their full lookbacks. The data supports a daily
coverage check. Cash terms and a maximum usable age remain open.
[Daily EFFR input coverage](reviews/2026-12-03-spy-cash-rate-coverage.md#every-calendar-day-between-the-monthly-openings)

### E244. Daily bar coverage leaves the SPY close definition unresolved

All 251 sessions had an Arca closing trade in the SIP auction archive.
The raw daily bar matched that trade on 22 dates. Twelve first-minute
checks from the separate trade endpoint reproduced the closing-trade
prices and returned zero official-close messages. The auction archive
had one official-close message, with an event time more than four hours
after the August 12 close. The corresponding minute in trade history
also lacked that message.
[SPY close provenance](reviews/2026-12-03-spy-volatility-inputs.md#historical-exchange-close-evidence)

### E245. Two exchange reports confirm the Arca close price

NYSE's October 7 and 8, 2019 EOD report samples agree across text and
XML. Each primary-exchange close matches the Arca closing trade and
differs from the raw SIP daily bar. The October 8 bar close equals a
different venue's closing trade. The four downloads preserve the HTTP
receipt clock. The public samples leave full historical coverage and
original publication times unverified.
[Public NYSE EOD report samples](reviews/2026-12-03-spy-volatility-inputs.md#public-nyse-eod-report-samples)

### E246. The sector reports separate the closing price from the midpoint

The two public NYSE dates covered all eleven sector funds. All 22
exchange closes agreed with the Arca closing trade. The raw SIP daily
bars agreed on 21. For XLV on October 7 the daily close equaled the two
exchange midpoint fields. The exchange close and closing trade agreed
at a different price. No original delivery clocks were recovered.
[Sector close and midpoint comparison](reviews/2026-12-03-sector-close-auctions.md#public-nyse-reports-for-two-sector-sessions)

### E247. Later eligible SIP trades reproduce three daily bar differences

The two SPY and one XLV daily closes that differed from the exchange
samples all match the last trade that can update the daily close under
Alpaca's published Tape B conditions. In each case a venue `T` trade
followed the Arca closing trade. The XLV trade had an Intermarket Sweep
condition. The reconstruction uses historical event clocks and leaves
original delivery times and the 2019 rule version open.
[Daily close trace](reviews/2026-12-03-spy-volatility-inputs.md#sip-trade-records-behind-the-sample-differences)

### E248. Formation coverage needs the close versions actually visible

The SPY diagnostic now lists the eligible close version for each
required day, with its availability time and both source hashes.
A synthetic correction at the formation cutoff entered the snapshot.
The correction one microsecond later stayed outside it. The deployed
archive check recovered the original December 3 version at its exact
receipt. January formation requires twenty closes and remains pending.
[Issuer close versions](reviews/2026-12-03-spy-issuer-availability.md#close-versions-at-the-daily-and-formation-cutoffs)

### E249. The opening snapshot identifies the exact cash benchmark receipt

The December 4 opening audit selected the December 3 EFFR observation.
Its version appeared at 9:27:04.411232 a.m. Eastern, and both hashes
matched the archived response. The previous effective date remained
selected a microsecond earlier. In a fixture, a revision received after
the cutoff appeared in the version history and left the opening
observation and its receipt hash intact.
[Combined cutoff evidence](reviews/2026-12-03-spy-issuer-availability.md#official-close-and-effr-at-the-same-cutoff)

### E250. All five historical SPY distributions were public before the U.S. ex-date open

The ASX archive lists a release minute for each fixed distribution.
The issuer notices match the frozen U.S. ex-dates, exact USD amounts,
and payable dates. Using the end of each release minute, the shortest
lead time before the U.S. open was 14 hours and 5 minutes. The actual
account credit clock remains open.
[Historical distribution release audit](reviews/2026-12-03-spy-volatility-inputs.md#historical-asx-distribution-releases)

### E251. A December distribution cutoff can point to an unchanged issuer response

The latest December 4 issuer response listed neither tracked ex-date.
The cutoff audit now identifies its receipt even though the version
history is empty. In a fixture, an amount received exactly at the opening
cutoff was visible and its withdrawal a microsecond later was excluded.
The December 18 and 31 observations are still pending.
[December distribution receipt coverage](reviews/2026-12-03-spy-issuer-availability.md#december-distribution-receipts-at-the-ex-date-cutoffs)

### E252. A booked dividend still needs balance confirmation

Alpaca documents that activity delivery can precede the balance update.
A $20 booking in the synthetic allocation was visible by the opening
cutoff. Confirmation a microsecond later kept spendable cash at $81.
Confirmation at the cutoff funded the $101 share, and a repeated
confirmation left the account unchanged. The actual broker cash clock
remains unverified.
[Broker booking and balance confirmation](reviews/2026-12-04-spy-distribution-rehearsal.md#broker-booking-and-balance-confirmation)

### E253. CTA summaries corroborate the Arca close on the three fixed dates

The public CTA archive lists all 251 sessions in the SPY formation grid.
Across the nine summary iterations downloaded for the August 12 incident
and two October sample dates, both last-price fields agreed with the Arca
closing trade and differed from the raw daily bar. The August summary also
agreed with the late Arca official-close message. All 251 sessions had
round-lot Arca closing trades. Direct summary comparisons cover three dates.
[CTA closing summaries](reviews/2026-12-03-spy-volatility-inputs.md#cta-closing-summaries-and-the-round-lot-auction-rule)

### E254. Older CTA summaries can put the two close fields on separate clock ticks

The fixed-grid collection exposed an older CTA file layout. The consolidated
and Arca rows sometimes crossed a clock tick within the same summary
iteration. The audit preserves both clocks and pairs the rows in output order.
At the first expanded checkpoint, both fields agreed with the Arca auction
in all 260 iterations across 66 sessions. Collection for the remaining
dates was underway.
[Full-grid CTA collection](reviews/2026-12-03-spy-volatility-inputs.md#full-grid-collection)

### E255. A 100% SPY ceiling leaves only the high-volatility reduction

The published conditional-volatility rule raises exposure in low-volatility
states. A fully invested normal allocation and a 100% ceiling remove that
mechanism. A separate candidate would only reduce exposure in high-volatility
months. The public CTA file inventory supplies five calendar years of files
before the 2019 coverage grid, while the paper uses ten years to initialize
its target. The calibration period and high-state cutoff remain open.
[Conditional-volatility candidate](reviews/2026-12-03-spy-volatility-inputs.md#a-high-volatility-only-candidate)

### E256. CTA corroborates the Arca SPY auction price across the full grid

All 251 archived sessions passed the audit. The consolidated and Arca
participant CTA fields agreed with the auction price in all 998 summary
iterations. Each field differed from the raw Alpaca daily bar on 229
sessions. The first paired transmission preceded the opening cutoff for
every close needed in the twelve formation windows. Original local
receipt remains unverified.
[Completed CTA grid](reviews/2026-12-03-spy-volatility-inputs.md#completed-cta-grid)

### E257. The historical opening join preserves the quote event lag

All twelve openings had their full CTA formation windows and a prior-day
EFFR vintage. The four ex-dates in those windows had public ASX terms by
the cutoff. In each archived opening window the first usable SIP quote
was timestamped 0.736 to 150.079 milliseconds after the mark. Original
local receipt and account credit times remain open.
[Joined historical cutoffs](reviews/2026-12-03-spy-volatility-inputs.md#source-clock-evidence-at-the-twelve-historical-openings)

### E258. The opening quotes agreed on price and differed on size

Every last SIP event before the fixed mark was a two-sided quote. Each
matched the bid and ask prices of the first usable event after the mark.
The displayed size changed on eleven of twelve dates. The separate event
clocks allow a historical boundary comparison, with original local receipt
still unverified.
[SIP quote-boundary audit](reviews/2026-12-03-spy-volatility-inputs.md#sip-quotes-immediately-before-and-after-the-opening-marks)

### E259. The opening ask supported different share counts at $100,000

Both quotes supported every share affordable from $1,000 on all twelve
dates. At $100,000, the displayed quote supported 356 shares before the
March 1 cutoff and 200 immediately after. April 1 moved from 100 to
200 and August 1 moved from 300 to 200. At the same prices, the two event
clocks give different historical capacity checks. Local receipt of the
earlier event remains unverified.
[Displayed depth around the cutoff](reviews/2026-12-03-spy-whole-share-sizing.md#displayed-depth-around-the-cutoff)

### E260. The 2019 monthly dates settle before the following opening

Both paper calendar endpoints agreed on settlement across all 252 NYSE
sessions in 2019, including the 14 checked FINRA pairs. Four full-year
dates settled a day later than two exchange sessions would indicate.
Each of the twelve SPY monthly dates settled on the second exchange
session. The July 1 synthetic cash check kept sale proceeds pending on
July 2. Actual cash release times still require broker receipts.
[2019 SPY settlement audit](reviews/2026-12-04-equity-settlement-calendar.md#settlement-on-the-2019-monthly-spy-grid)

### E261. The issuer's long history is a separate NAV series

The official SPY workbook covers every exchange session from 2009
through 2018 and includes three closure dates. NAV rounded to cents
differed from the Arca closing price on 241 of the 251 checked overlap
dates. A NAV-based candidate would require its own availability and
distribution rules. The workbook leaves the earlier official-close
history unresolved.
[State Street NAV workbook audit](reviews/2026-12-03-spy-volatility-inputs.md#state-streets-historical-workbook-covers-nav)

### E262. Both SPY sale paths can require the same settlement notice

Both synthetic sale paths used the July 3 settlement date for a July 1,
2019 instruction. Proceeds remained pending on July 2. If one arm
proposes a sale and the notice is unavailable at the cutoff, the pair
stays blocked on replay. A buy-only fixture can proceed using its own
settled cash.
[SPY allocation settlement rehearsal](reviews/2026-12-04-spy-allocation-rehearsal.md#published-sale-settlement-dates)

### E263. WRDS lists the missing years of SPY trade history

Berkeley lists TAQ in its WRDS subscriptions, and WRDS lists the
2009–2013 millisecond datasets. The query and historical dictionaries
required sign-in. The dated NYSE layouts support looking for Arca
closing prints with their raw conditions and correction fields. Archive
access and actual coverage of the earlier SPY closes remain open.
[WRDS and dated tape layouts](reviews/2026-12-03-spy-volatility-inputs.md#wrds-access-and-the-historical-tape-format)

### E264. The order journal retains the settlement notice through restart

The stored opening record binds the settlement date, notice availability
time and source URL. After the source lookup entry was removed, the
reopened journal reproduced the same notice, pending credit and timeline
digest. A stored notice later than the decision failed validation even
with a matching record checksum. A previously saved timeline without a
notice exported byte for byte.
[Journal settlement evidence](reviews/2026-12-04-equity-settlement-calendar.md#published-dates-in-the-synthetic-order-journal)

### E265. The prior-day VIX vintages cover the fixed SPY openings

Cboe covers all 2,516 scheduled sessions from 2009 through 2018. The
exact previous-session close appears in all twelve earlier vintages
and agrees with Cboe. Every decision-date vintage also contains that
session's eventual close. The January 1, 2019 vintage covers the same
2,516 dates and preserves a different value on November 27, 2009 from
the current archive. Exact historical receipt times and strategy settings
remain open.
[VIX input audit](reviews/2026-12-03-spy-volatility-inputs.md#a-separate-vix-based-risk-candidate)

### E266. The first VIX receipt covers the next opening's required close

The public Cboe response received December 5 carried the December 4
VIX close. A scheduled-agent trial received the same bytes and the
audit preserved the manual receipt as the first observed version.
Replaying at the earlier December 4 opening still showed no eligible
receipt. Future captures are configured for the December 7 check and
the January and February monthly cutoffs.
[Prospective VIX receipts](reviews/2026-12-03-spy-volatility-inputs.md#prospective-vix-close-receipts)

### E267. The opening audit joins VIX, EFFR and IEX quote receipts

December 4 had an eligible EFFR observation. Its IEX opening archive
had no quote subscription, and its VIX receipt arrived after the
cutoff. The December 7 check already has its exact prior VIX close and
an EFFR observation. It still awaits the opening quote capture. The
January and February monthly quote jobs are configured, and the
December distribution snapshots remain available for separate checking.
[Common opening evidence](reviews/2026-12-03-spy-volatility-inputs.md#common-opening-evidence-for-the-vix-candidate)

### E268. Quote receipt and local write time can disagree at the opening cutoff

In the two-minute capture fixture, two competing SPY quotes reached the
subscriber by 9:32 a.m. Eastern. The local write for the first completed
at the cutoff. The second completed a microsecond later. The receipt
view saw both quotes and the committed prefix retained only the first.
The January 4 and February 1 observer now collects both clocks. Both
scheduled runs and downstream reader availability remain unverified.
[Monthly cutoff writes](reviews/2026-12-03-spy-volatility-inputs.md#local-quote-writes-at-the-monthly-cutoff)

### E269. A separate process verifies the opening quote tape it could read

The independent reader accepted two complete lines and excluded a line
finished after the cutoff in a local process fixture. The joined audit
uses the overlap of what the reader saw and what the collector finished
writing by 9:32 a.m. Eastern. It detects a changed reader receipt and
distinguishes an empty observed prefix from an absent receipt. January 4
and February 1 are the first scheduled market checks.
[Independent quote reads](reviews/2026-12-03-spy-volatility-inputs.md#independent-quote-reads-at-the-monthly-cutoff)

### E270. The full 2019 calendar exposes three prior-day VIX gaps

The prior-calendar-day ALFRED vintage contains the exact prior session's
VIX close on 249 of 252 SPY openings. April 22, April 23 and October 14
show their required closes in the vintage dated the day of the opening.
Those vintage dates leave availability at 9:32 a.m. Eastern
unknown. The November 2009 close revised from 24.74 to 24.85 between
ALFRED's June 2 and June 3, 2021 vintages.
[Daily vintage and revision evidence](reviews/2026-12-03-spy-volatility-inputs.md#daily-coverage-and-the-dated-vintage-revision)

### E271. Dated reports corroborate the VIX closes missing from three vintages

Market reports dated before the three SPY openings quote the same VIX
values as the current Cboe archive. The exchange tick sample uses a
numerical time-zone offset and ends in the overnight session. Its
daily-summary file matches Cboe's historical close for the sample date.
Original dissemination on the three 2019 dates and local receipt at the
opening cutoff still need dated evidence.
[Contemporary quotes and exchange clock](reviews/2026-12-03-spy-volatility-inputs.md#contemporary-quotes-and-the-exchange-dissemination-clock)

### E272. The boundary bars match two independently retrieved SIP pages

The 2,178 XLF and 2,703 SPY approved minutes on their original boundary
pages exactly match the corresponding raw sections of the independent
validation requests. The output binds each set of minutes to both
response hashes and retrieval clocks. The original boundary response
bodies and holdout paths were blocked during the rerun.
[Independent boundary evidence](../reports/phase-1-approved-replay-clock.md#independent-response-evidence-for-the-boundary-bars)

### E273. Active-interval SIP quotes cover the latest event in all 116 minutes

The four December 1–4 tapes contain 273,588 active quote records.
Each minute's latest archived timestamp carries a single two-sided
book. There are 8,237 conflicting timestamps elsewhere in those
minutes and 24 seconds without an unambiguous two-sided update.
This measures event coverage. Live quote receipt and resting order
execution remain unverified.
[Active-interval quote coverage](../reports/v1-forward-observer-operations.md#active-interval-sip-quote-coverage-by-event-time)

### E274. VIX1D as a possible opening risk input

**Candidate.** At the existing 10:00 a.m. Eastern opening cutoff, use
the latest VIX1D tick that has arrived to reduce hypothetical XLF
position sizes when short-horizon implied volatility is unusually
high. Define “high” relative to earlier readings taken at the same
clock time. Compare with the unchanged opening rule and with a constant
size control matched on intended exposure during development. Use the
same eligible days, quote rules, funding and costs in the comparisons.
Keep the percentile, lookback, freshness limit and size reduction open
until registration.

VIX1D uses business minutes and options with the nearest expirations.
VIX uses calendar minutes for its 30-day horizon. A raw ratio would
combine different horizons, annualization conventions and clock
effects. The proposed comparison uses VIX1D against its own earlier
10:00 readings. It would test whether the short-horizon input adds
information beyond a fixed exposure reduction.
[Cboe VIX1D methodology](https://cdn.cboe.com/api/global/us_indices/governance/Volatility_Index_Methodology_Cboe_1-Day_Volatility_Index.pdf) · [Cboe comparison of VIX and VIX1D](https://www.cboe.com/insights/posts/what-the-vix-and-vix-1-d-indices-attempt-to-measure-and-how-they-differ/)

| Calendar segment | Daily VIX1D rows | Sessions with identical open, high, low and close |
| --- | ---: | ---: |
| Reconstructed before the April 24, 2023 launch | 236 / 236 | 222 |
| From launch through the day before approved exploration | 361 / 361 | 0 |
| Approved exploration dates | 334 / 334 | 0 |
| Approved validation dates | 83 / 83 | 0 |

The 222 rows with identical OHLC span May 13, 2022 through March 31,
2023, exactly the range Cboe identified as revised. The other 14
prelaunch rows cover April 3–21, 2023. Cboe says the reconstructed
intraday history was made available after launch. Those rows therefore
cannot establish original market receipt. The public daily file covers
all 417 approved XLF dates, with no event or receipt clock at 10:00.
[Cboe history export](https://cdn-api.cboe.com/api/global/us_indices/daily_prices/VIX1D_History.csv) · [Launch announcement](https://ir.cboe.com/news/news-details/2023/Cboe-Global-Markets-Launches-1-Day-Volatility-Index-Designed-to-Measure-Volatility-Over-Current-Trading-Day-04-24-2023/default.aspx) · [History revision notice](https://cdn.cboe.com/resources/release_notes/2023/Enhancements-to-the-Cboe-1-Day-Volatility-Index-Back-tested-History.pdf)

Cboe identifies the Main channel as the launch feed. The public
September 3, 2024 Main-channel sample contains a VIX1D daily summary
row and zero VIX1D ticks. The current methodology lists first regular
dissemination at about 9:31 a.m. Eastern and updates about every 15
seconds. Cboe's delayed-data policy defines a 15-minute delay, which
would leave a reading at least that old at the opening cutoff. The
candidate still needs entitled intraday data and an observed receipt
clock. The paired comparison should record missing or late inputs
and withhold both arms on those days. The frozen opening rule remains
available as an independent baseline on its own calendar.
[Main-channel launch notice](https://cdn.cboe.com/resources/index_values/2020/04202023_CGIF_Index_Values_MainChannel_VIX1D.pdf) · [Main-channel sample](https://datashop.cboe.com/main-channel-tick-data) · [Cboe delayed-data policy](https://cdn.cboe.com/resources/membership/Market_Data_Policies.pdf#page=7) · [Source coverage audit](../scripts/audit_vix1d_source.py)

```sh
uv run --no-sync python scripts/audit_vix1d_source.py
```

The private `vix1d-source-coverage-v1/coverage.json` report has
SHA-256 `650f6cfcdc12072611ac4f7f58e6f9be450dc4a71b93b06c0b326041921898ab`.

### E275. VIX1D cutoff checks on a synthetic receipt tape

The receipt contract keeps the exchange dissemination time, local
receipt time and usable availability time in separate UTC nanosecond
fields. The session date remains Eastern. A reconstructed reading,
a daily summary or a delayed display cannot substitute for a live
index tick at the 10:00 cutoff. The check requires evidence of normal
index status. The Cboe feed distinguishes the index value, close and
settlement fields and separately identifies indicative values.
[Cboe feed specification](https://cdn.cboe.com/resources/membership/CBOEStreamingIndex-pdf.pdf#page=19)

A tick available exactly at the cutoff qualified in the fixture.
Adding a newer reading or a conflicting copy available one nanosecond
later did not change the earlier result. Conflicting levels or
unverified status on the latest visible tick blocked the input. The
test supplied a freshness limit to exercise the boundary. The
candidate still has no registered limit, and the audit withholds the
level when the limit is absent.

The command reads a normalized JSON Lines receipt tape. Each row
includes the original message's digest supplied by the recorder. The
audit reports the normalized receipt's own digest and availability
clock. Live capture, the recorder's provenance and a genuine market
receipt by the cutoff still need verification.
[Receipt contract](../src/tradingbuddy/research/vix1d_opening_input.py) · [Cutoff audit](../scripts/audit_vix1d_opening_input.py)

### E276. The March 2025 IEX gap stands out across four clock changes

The twelve-session check followed the same seven ETFs around all four
Eastern clock changes on the approved calendar. Only March 10, 2025
returned zero IEX minute bars for the full Eastern day across all
seven. The March 2026 shift to 13:30 UTC had IEX minute bars for all
seven. XLF and SPY had complete regular SIP grids on all twelve
dates. The isolated IEX gap still has no confirmed cause.
[Clock-transition audit](../reports/phase-1-approved-replay-clock.md#iex-minute-coverage-across-eastern-clock-changes)

### E277. All 26 missing SOXX SIP bars had volume-only trades

The November 1, 4, and 5, 2024 follow-up compared each regular
SOXX minute with Alpaca's historical SIP trades. The 26 missing
bars had 1,034 trade records with volume-only conditions under
Alpaca's Tape C minute rules. Every one of the 1,144 positive-volume
bars had at least one price-eligible trade. Alpaca requires prices
and volume to publish a bar. This explains the SOXX gaps in the
retained historical responses. The separate March 2025 IEX gap
still has no confirmed cause.
[SOXX evidence and reproduction](../reports/phase-1-approved-replay-clock.md#soxxs-november-2024-sip-minutes)

### E278. Public records narrow the March 10 IEX investigation

Cboe Exchange, Inc. reports more than 7 million trades on IEX
on March 10, 2025 across all three tapes. Tiingo's IEX REST notice
began 141 minutes after the first missing Alpaca bar's scheduled
minute and describes Tiingo's own service. The exchange activity
and the notice leave the cause of Alpaca's full-day gap unresolved.
[Public venue and vendor records](../reports/phase-1-approved-replay-clock.md#public-venue-and-vendor-records-for-march-10)

### E279. The March 10 IEX gap persists across request variants

A single date-spanning minute request per feed reproduced the
original day-by-day coverage across March 7, 10, and 11, 2025.
On March 10, the seven ETFs had zero IEX minute or hourly bars.
The SIP queries returned 4,012 minutes and 112 positive-volume
hourly bars. At the open, both timestamp offsets and date-specific
ticker mapping produced the same gap. These checks leave the
source of the missing historical IEX bars unresolved.
[Bar request comparison](../reports/phase-1-approved-replay-clock.md#combined-and-exact-opening-bar-requests)

### E280. Prior-session VIX9D and VIX as an opening risk input

**Candidate.** At the existing 10:00 a.m. Eastern XLF decision,
reduce hypothetical size when the prior VIX9D close exceeds the
prior VIX close by a preregistered amount. Both closes must come
from the same immediately preceding exchange session and be
locally available by the decision. A missing close leaves that
paired comparison unavailable for the day. Compare with the
unchanged opening rule, a VIX-only rule and a constant-size
control matched on intended development exposure. Keep the
threshold, development window and reduction size open until
registration.

VIX9D targets nine days of expected S&P 500 volatility and VIX
targets 30 days. The two indices use Cboe's VIX methodology with
different option maturities and contract selection. Cboe added
the VIX9D spot-value filter on June 21, 2022, before the approved
dates. The candidate uses closes from both histories and avoids
combining the 30-day VIX close with the different clock and
annualization of VIX1D.
[Cboe term-structure overview](https://www.cboe.com/tradable-products/vix/term-structure/) · [Methodology](https://cdn.cboe.com/api/global/us_indices/governance/Volatility_Index_Methodology_Selected_SPX_Target_Expected_Volatility_Term_Indices.pdf) · [2022 filter change](https://cdn.cboe.com/resources/index_values/2022/CGIF_Volatility_Indices_Threshold_Corrections.pdf)

Cboe's public histories have both required prior-session closes
for all 334 exploration decisions and all 83 validation decisions.
The September 3, 2024 Main-channel daily summary matches both
public closes, and the tick sample contains 59 VIX rows and zero
VIX9D rows. Cboe describes the summary file as arriving shortly
after the next trading day's open. The public sample and daily
histories leave the original receipt time at 10:00 unverified.
[Public history index](https://www.cboe.com/tradable-products/vix/vix-historical-data) · [Daily summary delivery](https://datashop.cboe.com/main-channel-end-of-day-summary) · [Tick sample](https://datashop.cboe.com/main-channel-tick-data)

One prospective check used the public exports directly. Both
December 4, 2026 close rows were saved and verified in the local
archive at 08:21:06 UTC on December 5, before the December 7
15:00 UTC decision cutoff. That verifies local availability for
one upcoming decision. Weekday coverage and the quality of the
candidate as a risk input remain open.

```sh
uv run --no-sync python scripts/audit_cboe_term_close_coverage.py
```

The private `cboe-term-close-coverage-v1/coverage.json` has SHA-256
`c5a4e5bbb0f9d25bb0100313586d3d2d9f8424417c5c62f0cccc877be8d3d3a4`.
The paired timing receipt `prospective-2026-12-07.json` has SHA-256
`dd8a7aa92f4686bc85f3e5ee751ceb61255dd14f212e39eb24545de5796365d1`.

### E281. Auditing when the two closes were locally available

The capture command keeps both public HTTP responses and their
receipt clocks. Once it has saved the original bytes, it records
the local commit time and checksum. The audit requires the exact
previous exchange date for both indices. It uses the commit time
to decide what was available at 10:00 a.m. Eastern and records
later evidence separately. A response that omits the required
date clears that input. A failed download is reported separately
from a successful response that omits the date.
[Capture and cutoff audit](../scripts/observe_cboe_term_closes.py)

The pilot opens the capture window at 4:16 p.m. Eastern on the
previous session, including on shortened days. This is the
regular VIX dissemination bound reported by Cboe DataShop. The
audit leaves the first publication time of each daily export
unknown.
[Cboe DataShop dissemination notice](https://datashop.cboe.com/faqs)

The repeatable command observed the December 4 pair committed
locally at 08:25:16.552667 UTC on December 5. The offline audit
found both closes at that exact instant and zero usable attempts
one microsecond earlier. This corroborates the earlier one-off
receipt for the same December 7 opening. A fixture also confirmed
that a response received before 10:00 and saved after 10:00 is
classified as late.

```sh
uv run --no-sync python scripts/observe_cboe_term_closes.py audit \
  --session 2026-12-07 --as-of 2026-12-05T08:25:16.552667Z
```

The private `cboe-term-close-observations-v1/2026-12-07/coverage-at-first-commit.json`
has SHA-256 `3d725ef7294fe3604989480979492b63a4db81ad9bfd37afb4d94ebcc9201348`.

### E282. Five-opening pilot for the prior-session close pair

The local pilot covers the December 7–11, 2026 exchange sessions.
It captures the public Cboe histories at 9:35 and 9:55 a.m.
Eastern to sample availability after the open and near the
10:00 cutoff. At 10:05 it audits what was locally committed by
10:00. If either close was missing then, it makes one more
request to distinguish late availability from a still-missing
input. The pilot keeps the before-cutoff result fixed when
later evidence arrives. The exact date guard limits collection
to these five sessions.
[Pilot command](../scripts/observe_cboe_term_close_week.py)

The private LaunchAgent loaded with all 15 calendar slots.
Its December 5 preflight exited successfully outside the pilot
window. The deployed status reader recovered the December 7
pair from the earlier manual capture. The other four openings
are pending, and the first scheduled capture remains unverified.

```sh
uv run --no-sync python scripts/observe_cboe_term_close_week.py status
```

The private `cboe-term-close-observations-v1/pilot-deployment-2026-12-05.json`
has SHA-256 `1c1f2937ae38432ecc54ee06929a6aaef5873c6afa053209ffb19ca8e79ea595`.

### E283. Synthetic replay rejects bars marked available before completion

A copied minute observation with an inconsistent clock could
previously enter the feature helper before its bar ended and
change the stop or fill path. The feature helper now checks
completion, the session runner rejects the bad clock, and the
standalone stop and fill checks require completion before
availability. The standalone H1 and H2 entry helper also rejects
a zero-volume decision minute, matching the existing runner.
[Replay boundary checks](../reports/phase-1-approved-replay-clock.md#completed-bars-at-feature-stop-and-fill-boundaries)

### E284. Opening decision traces use verified frame commits

An IEX capture can receive all 60 opening bars by 10:00 a.m.
Eastern and finish saving the last frame afterward. In the fixture,
the previous trace counted 60 received bars while the live prefix
showed 58 committed bars. The trace now uses verified per-frame
write times when available and the verified prefix at 10:00 when
only that proof exists. The December 4 archive reproduced 58 bars
from its commit prefix. December 2 reproduced 58 on its receive clock.
[Decision trace evidence](../reports/v1-forward-observer-operations.md#which-clock-the-opening-decision-trace-uses)

### E285. Reproducing the saved opening decision receipt

The verifier reproduced all four checkpoints in the saved December 4
status receipt, including the 58-bar commit-prefix decision at 10:00
and its abstention reason. It reloaded and checked the original frames
and verification receipts and bound the saved report by SHA-256.
A synthetic example reproduced an abstention for a missing capture
and rejected a changed decision input digest.
[Reproduction command and receipt evidence](../reports/v1-forward-observer-operations.md#which-clock-the-opening-decision-trace-uses)

### E286. A paired funding-rate input for the XLF open

**Candidate.** At 10:00 a.m. Eastern, test whether a high
SOFR-minus-EFFR funding basis warrants reducing hypothetical XLF
size. SOFR measures Treasury-backed overnight borrowing, and EFFR
measures unsecured federal funds transactions. Require both latest
locally visible rates to describe the same effective date. Withhold
the paired comparison when either receipt is late or the dates
differ. Compare against the unchanged opening rule and a fixed-size
control matched on intended development exposure. A calendar-only
control can test whether month- and quarter-end timing alone accounts
for any eventual result. Keep freshness, the threshold and the size
reduction open until registration.
[New York Fed reference rates](https://www.newyorkfed.org/markets/reference-rates) · [Repo market framework](https://tellerwindow.newyorkfed.org/2026/09/01/a-framework-for-understanding-the-u-s-treasury-repo-market/)

The NY Fed publishes SOFR around 8:00 a.m. and EFFR around
9:00 a.m. Eastern on their applicable schedules. The effective
date identifies the underlying borrowing day. The Fed can revise
both rates later that day. The audit compares the current historical
exports and leaves original morning receipt times unknown.
[Publication and revision rules](https://www.newyorkfed.org/markets/reference-rates/additional-information-about-reference-rates)

| Approved split | Opening sessions | Latest historical effective dates match | Both rates present for previous equity session |
| --- | ---: | ---: | ---: |
| Exploration | 334 | 333 | 330 |
| Validation | 83 | 82 | 83 |

The two mismatches follow Good Friday. At the April 21, 2025 and
April 6, 2026 openings, the latest EFFR effective date was Friday
and the latest SOFR effective date was Thursday. Four openings
following Columbus Day or Veterans Day had an older date than the
previous equity session because both rate calendars omitted that day.
The January 10, 2025 opening had both rates for January 9, when
the NYSE was closed for the national day of mourning. These cases
show why the two source dates need an explicit join.
[2025 Good Friday](https://www.newyorkfed.org/markets/opolicy/operating_policy_250328a) · [2026 Good Friday](https://www.newyorkfed.org/markets/opolicy/operating_policy_260312a) · [U.S. bond holiday archive](https://www.sifma.org/resources/general/us-holiday-archive) · [January 9 reference rates](https://www.newyorkfed.org/markets/opolicy/operating_policy_250102) · [January 9 NYSE closure](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx)

SOFR changed methodology on the November 25, 2024 publication
for November 22 transactions. Among the 415 openings with matching
latest dates, 40 use the original calculation and 375 use the updated
one. The NY Fed's indicative history applies the update to older
dates retrospectively. This audit uses the published reference-rate
exports. Neither archive carried a revision flag on the requested
effective dates.
[Implementation notice](https://www.newyorkfed.org/markets/opolicy/operating_policy_241125) · [Indicative history notice](https://www.newyorkfed.org/markets/opolicy/operating_policy_241126)

In the December 5 prospective precheck for Monday, December 7,
both sources still ended at December 3. The December 4 pair and
its availability by the Monday opening cutoff remain unverified.

The private observer is scheduled for December 7 at 9:40 and
9:57 a.m. Eastern, with a 10:08 a.m. review that requests both
sources only if the expected pair missed the 10:00 cutoff. This pilot
uses December 4 as the required effective date for this opening.
The wider freshness policy remains open.

The observer archives both HTTP response bodies and their request
and receipt clocks, then records when the archived bytes were
available and binds them to a checksum. The audit compares the
latest effective date from each source visible at the cutoff and
records the first matching December 4 pair separately from the
latest pair at the cutoff. An older matching date does not satisfy
the pilot. A later match cannot change the cutoff result.

On December 5, the macOS scheduler loaded the three slots and its
pre-window run exited successfully without making requests. The
status command showed zero visible pilot receipts and a pending
cutoff. From the checkout, inspect the private archive with
`uv run --no-sync python scripts/observe_opening_funding_rates.py status`.

```sh
uv run --no-sync python scripts/audit_opening_funding_basis.py
```

The private `opening-funding-basis-coverage-v1/coverage.json`
has SHA-256 `cf1715ae4d5a171f5e0c277246d8b9cbe3d6c0e4aff131f818f158e787ab8516`.
The precheck `before-december-7-opening-v1/coverage.json` has
SHA-256 `52630491a607dc1e277a5d6f660a438b44178bf38eb7166a90368206ef19cf7c`.

### E287. The prior Treasury curve as an XLF opening input

**Candidate.** Test whether reducing hypothetical XLF size when the
10-year minus 2-year nominal Treasury par yield is low improves on
the existing 10:00 a.m. Eastern opening rule. Require both maturities
from the same curve for the immediately preceding equity session
and evidence that the curve was locally available by the cutoff.
Use the same eligible days for the candidate, a 2-year-only control,
and a constant-size control matched on intended development exposure.
The threshold, development window and size reduction remain open.
Research on bank maturity transformation distinguishes changes in
expected short rates from changes in the term premium. The raw
curve slope alone cannot identify which moved.
[San Francisco Fed working paper](https://www.frbsf.org/research-and-insights/publications/working-papers/2022/10/banks-maturity-transformation-and-monetary-policy/)

Treasury estimates the nominal par curve from indicative bid quotes
obtained near 3:30 p.m. Eastern. That clock describes the quotes used
to build it. The original publication and local receipt clocks remain
unverified for the historical XML rows. The 21 archived XML months
cover the approved exploration and validation grid and its lead-in.
[Treasury curve methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology) · [Treasury XML feed](https://home.treasury.gov/treasury-daily-interest-rate-xml-feed)

| Approved split | Opening sessions | Both maturities for the previous equity session | An earlier complete Treasury pair exists |
| --- | ---: | ---: | ---: |
| Exploration | 334 | 330 | 334 |
| Validation | 83 | 83 | 83 |

The four missing prior-session pairs follow Columbus Day and
Veterans Day in 2024 and 2025. At the January 10, 2025 and April 6,
2026 openings, the archive also contained a more recent curve from
a date when the NYSE was closed. Those two rows are outside the
proposed previous-equity-session rule. Of the 413 exact-date pairs,
94 precede Treasury's addition of 6-week bill quotes to the curve
inputs on February 18, 2025, and 319 follow it.
[Treasury input change](https://home.treasury.gov/developer-notice-xml-changes) · [January 9 NYSE closure](https://ir.theice.com/press/news-details/2024/The-New-York-Stock-Exchange-Will-Close-Markets-on-January-9-to-Honor-the-Passing-of-Former-President-Jimmy-Carter-on-National-Day-of-Mourning/default.aspx)

For the December 7, 2026 opening, the Treasury website's current
JSON included both December 4 yields. Its publisher timestamp was
December 4 at 20:46:57.759 UTC. A local archive saved both that
response and the monthly XML at 09:03:49 UTC on December 5,
before the December 7 cutoff. The same check found the monthly XML
still ended at December 3. This verifies December 4 availability
through the current JSON for one upcoming opening. The monthly
XML's lag and typical weekday timing remain open.
[Treasury current JSON](https://home.treasury.gov/api/rates/daily_treasury_yield_curve/current.json) · [December monthly XML](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/pages/xml?data=daily_treasury_yield_curve&field_tdr_date_value_month=202612)

```sh
uv run --no-sync python scripts/audit_opening_treasury_curve.py
```

The private `opening-treasury-curve-coverage-v1/coverage.json` has
SHA-256 `0c699ce69a62ad129da2b8a37e26881288f36ee891573bc37f6e3325f684c64b`.
The December 5 `before-december-7-opening-v1/coverage.json` has
SHA-256 `c77c117c43967846cb340d812bfe9cb02d7b3a72a03d069a2c8c93af83dadcab`.

### E288. A publisher manifest identifies the current Treasury release

The Treasury site uses a separate current-month XML file alongside
its current JSON. A December 5 inspection found both files and the
site's current-month CSV matched their individual byte counts and
SHA-256 hashes in the Treasury publication manifest. All three
contained the December 4 maturities and agreed on the values. The
older XML query in E287 had ended on December 3 in the initial
check. The manifest timestamps the current bundle. It leaves the
first publication time of each historical row unresolved.
[Treasury manifest](https://home.treasury.gov/api/rates/manifest.json) · [Current JSON](https://home.treasury.gov/api/rates/daily_treasury_yield_curve/current.json) · [Current-month XML](https://home.treasury.gov/resource-center/data-chart-center/interest-rates/current-month/par-yield-curve/xml/current-month.xml)

The observer verifies the current JSON and current-month XML
against the manifest. It checks that the date and maturities agree,
then records when the raw responses had been saved and verified
locally. The first manual run established that both December 4
maturities were locally available by 09:09:09 UTC on December 5.
An offline read recovered the same result from the stored bytes.

The private scheduler loaded checks for December 7–11 at 9:45 a.m.
Eastern plus a 10:12 review. The review makes another request only
if the expected pair missed the 10:00 cutoff. The outside-window
preflight exited successfully. Scheduled observations remain pending.

```sh
uv run --no-sync python scripts/observe_opening_treasury_curve.py status
```

The private `opening-treasury-curve-observations-v1/2026-12-07/manual.committed.json`
has SHA-256 `b7d3e613158e942b893b466a693c8624470286505d3650f81b802132acf45666`.

### E289. ALFRED rarely shows the prior-session curve a day before the opening

The audit checked ALFRED's H.15 series `DGS2` and `DGS10` for the
same prior-equity-session dates as E287. For each opening it
compared the prior calendar day's vintage with the opening-date
vintage. The 86 archived CSV batches covered 512 vintage dates
per maturity. Separate single-vintage requests reproduced the
batch values and missing entries at both ends of the study grid.
[ALFRED vintage definitions](https://alfred.stlouisfed.org/help/downloaddata) · [2-year series](https://alfred.stlouisfed.org/series/downloaddata?seid=DGS2) · [10-year series](https://alfred.stlouisfed.org/series/downloaddata?seid=DGS10)

| Approved split | Opening sessions | Both maturities in latest Treasury XML | Both in prior calendar-day ALFRED vintage | Both in opening-date ALFRED vintage |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 334 | 330 | 1 | 323 |
| Validation | 83 | 83 | 1 | 83 |

All 406 pairs visible in the opening-date vintages agreed with the
latest Treasury XML. Only the April 21, 2025 and April 6, 2026
openings had the required pair in the prior calendar day's vintage.
Separate Good Friday requests show why. The Federal Reserve
scheduled H.15 on both Fridays when the equities market was closed,
and the April 18, 2025 and April 3, 2026 ALFRED vintages already
contain both previous Thursday yields for the following Monday.
[April 2025 calendar](https://www.federalreserve.gov/newsevents/2025-april.htm) · [April 2026 calendar](https://www.federalreserve.gov/newsevents/2026-04.htm)

Seven openings had both yields in the latest Treasury XML and
neither in the opening-date ALFRED vintage. The four Columbus Day
and Veterans Day pairs appeared in the next day's checked vintage.
The pairs needed on December 24, 2024 and on December 24 and 26,
2025 appeared in the December 26, 2024 and December 29, 2025
vintages, respectively. Those dates align with the Board's
published holiday release deferrals.
[December 2024 calendar](https://www.federalreserve.gov/newsevents/2024-december.htm) · [December 2025 calendar](https://www.federalreserve.gov/newsevents/2025-december.htm)

ALFRED resolves these records to a calendar date. For the 404
pairs found only in the opening-date vintage, availability at
10:00 a.m. Eastern remains unresolved. H.15 lists a 4:15 p.m.
posting on scheduled business days. Treasury's direct release and
the observer's local receipt remain separate clocks.
[H.15 release schedule](https://www.federalreserve.gov/releases/h15/)

```sh
uv run --no-sync python scripts/audit_opening_treasury_vintages.py
```

The private `opening-treasury-alfred-vintages-v1/coverage.json` has
SHA-256 `e0ad654063167cde7f425688efe8399f179a2ec1499f06b8cbdcdf1610bd05a1`.
The same folder's `single-vintage-check/reconciliation.json` has
SHA-256 `ef5dbf3d54e8592ce44d2334c593f673544d29dab5da049769c1b5aeeba29303`.
The Good Friday receipt summary has SHA-256
`8c13714484c83f48fa473cde50d398427815390c043d9f1e00af566d8d0d0a20`.

### E290. One opening report carries three separate candidate clocks

The scheduled read-only report now includes the Cboe volatility
pair, Treasury curve pair, and one-day New York Fed funding pilot.
It replays each archive against the same 10:00 a.m. Eastern cutoff
and keeps each pair's local availability and source verification.
A pair found at the later check is marked late if its archive
clock falls after 10:00. The candidate cutoff stays at 10:00 on
December 11, when the separate IEX capture runs for 45 minutes.
[Scheduled receipt checks](../reports/v1-forward-observer-operations.md#scheduled-observation-receipts)

The two December 5 preflights verified the deployed summary readers
and retained their outputs. For December 7, the manual Cboe and
Treasury receipts met the cutoff and the funding pair was pending.
For December 11, the two weeklong pilots were pending. The funding
pilot was outside its scheduled date. The regular market and
scheduled pilot observations remain pending.

The private `opening-research-receipts/20261205T092256311063Z.json`
has SHA-256 `33ddd84fa5d7cf9a7bedf061d4ee1d884c1208fc95718db9ddc5bd6bb095badf`.
The December 11 preflight `opening-research-receipts/20261205T092256886083Z.json`
has SHA-256 `f78492402614702a463028eb841b0ff16a522ab1d37b9a5838c7d0433cea5d71`.

### E291. The three historical candidates share 406 regular opening dates

The calendar join rebuilt the four archived Cboe, New York Fed,
Treasury and ALFRED reports from their source receipts. The proposed
rules require the prior equity session for Cboe and Treasury, and
equal latest effective dates for SOFR and EFFR. The table also shows
a date-coverage diagnostic that requires both funding rates on the
exact prior equity session. The registered early-close policy
excludes five exploration sessions from the regular-session counts.

| Approved split | Regular openings | Common dates under the proposed rules | Common dates with all inputs on the exact prior equity date |
| --- | ---: | ---: | ---: |
| Exploration | 329 | 324 | 325 |
| Validation | 83 | 82 | 83 |

The proposed rules leave out six regular openings. Four needed
Treasury curves dated on Columbus Day or Veterans Day. At the two
openings after Good Friday, the latest EFFR and SOFR effective dates
differed even though both rates existed for the preceding Thursday.
Requiring that Thursday instead would add those two openings. The
funding freshness policy is still open. January 10, 2025 illustrates
a different case. Both latest funding rates were dated January 9,
when the NYSE was closed. The date rule passes, and Cboe and Treasury
use January 8 as their prior equity session.

The two Good Friday cases are also the only openings where ALFRED
showed both required Treasury values by the prior calendar date.
Neither enters the common calendar under the proposed funding rule.
The 406 dates establish overlap in the exports. Historical local
availability for all three inputs by 10:00 a.m. remains unverified.

```sh
uv run --no-sync python scripts/audit_opening_candidate_calendar.py
```

The private `opening-candidate-calendar-v1/coverage.json` records
each opening's cutoff and source-date evidence. Its SHA-256 is
`40949d77e22d2dfb72dfd6d67c25b1cf7dd39b7a5232520282786d1aff6781a6`.

### E292. A weekly financial stress input for the XLF open

**Candidate.** At the existing 10:00 a.m. Eastern XLF decision,
test whether reducing hypothetical size when the Chicago Fed's
NFCI risk subindex is high adds to the unchanged opening rule.
Use the first value published for each reference Friday and carry
it until a newer first release is locally available. A release on
the decision date needs a verified receipt before the cutoff. Keep
the threshold, freshness limit and size reduction open. Use the
same eligible dates for the unchanged rule, the candidate and a
constant-size control matched on intended development exposure.
[Chicago Fed risk subindex](https://www.chicagofed.org/research/data/nfci/about)

The weekly composite includes VIX, the Treasury curve slope and
an overnight funding spread among its inputs. A comparison with
the individual daily inputs can test whether the weekly composite
adds information. Group any future uncertainty estimates by
release week because several openings can share one reading.
[Chicago Fed indicator list](https://www.chicagofed.org/-/media/publications/nfci/nfci-indicators-list-pdf.pdf)

The Chicago Fed normally publishes Wednesday at 8:30 a.m. Eastern
for the previous Friday, with Thursday releases in some holiday
weeks. The audit checked the ALFRED release calendar and original
date vintages. The 87 new reference weeks observed during the
approved dates appeared five calendar days after the reference
Friday 74 times and six days after it 13 times. At the May 29,
2026 comparison vintage, 86 of those 87 values differed from their
first observed value. The full comparison vintage and the shorter
batch agreed over their shared dates.
[Chicago Fed release schedule and revision notes](https://www.chicagofed.org/research/data/nfci/current-data) · [ALFRED release dates](https://alfred.stlouisfed.org/release/downloaddates?rid=221)

| Approved split | Openings | Earlier calendar-day vintage available | Distinct reference Fridays used | Opening-date vintage adds a newer week |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 334 | 334 | 71 | 70 |
| Validation | 83 | 83 | 18 | 17 |

Across the two splits, the 412 regular openings used 88 distinct
earlier reference Fridays, including the carry-in at the start.
The strictly earlier vintage's observation was 6 to 13 calendar
days old. ALFRED date vintages alone leave the 10:00 receipt
question open for the 87 same-date updates.

The December 5 local preflight found that ALFRED still ended on
November 27. The Chicago Fed calendar schedules the December 4
reference week for December 9 at 8:30 a.m. Eastern. Its receipt by
the 10:00 opening cutoff remains pending.
[Chicago Fed release calendar](https://www.chicagofed.org/research/data/data-release-calendar)

```sh
uv run --no-sync python scripts/audit_opening_nfci_risk.py
```

The private `opening-nfci-risk-vintages-v1/coverage.json` has SHA-256
`d35a797b3a30ff9799bec04f880a101d2fef7a2213cb3d3a5c7df500d44f7d79`.
The same folder's `before-december-9-release-v1/coverage.json` has
SHA-256 `75a8cd7738515dcbc937c008ee3dd576ef7d4d0398b7dff5f38e89d673dfa7b5`.

### E293. The December 9 release has two receipt clocks

The pilot checks the Chicago Fed's live CSV and the dated ALFRED
CSV for the December 4 risk-subindex observation. It reads the
header and latest rows from bounded ranges of the Chicago Fed
file. Both ranges must identify the same object version. The
observer records each source's first verified local archive time
independently. If both sources provide the reference week, the
audit checks whether their first locally observed values agree.
[Chicago Fed live CSV](https://api.data.chicagofed.org/NFCI/nfci-data-series-csv.csv) · [ALFRED risk series](https://alfred.stlouisfed.org/series?seid=NFCIRISK)

The December 5 live preflight verified both source receipts. Both
ended on November 27 and agreed on the two November observations
in the checked window. The publisher file carried an HTTP
`Last-Modified` time of 13:30:04 UTC on December 2. The observer
retains that field alongside the separate local archive time.

The Mac has four slots for December 9 at 8:24, 8:38 and
9:52 a.m. Eastern, and a 10:14 review. The review requests only
sources whose December 4 row was unavailable at the 10:00 cutoff.
The scheduler loaded and its outside-window run exited cleanly.
The four market-day slots remain pending.

```sh
uv run --no-sync python scripts/observe_opening_nfci_risk.py status
```

The private `opening-nfci-risk-observations-v1/2026-12-09/` preflight
markers have SHA-256 `157ce44dd1a8a0c36081c4cd0f84349f2d90f80694583d0383ee6db1a64fcfd6`
for Chicago Fed and `5e8a80b960c1e66a1a7fc39b4de54cb4af141e70665b24f2f5a8d6f259920063`
for ALFRED.

### E294. The opening report can replay its saved candidate cutoff evidence

The December 9 scheduled report includes NFCI risk. The Chicago Fed
receipt determines the candidate status and the ALFRED check keeps
its own status. Both use the original 10:00 Eastern cutoff. The
December 5 preflight recovered both November 27 source receipts
and showed the expected December 4 week still pending.

The deployed report reproduced the existing sections at the same
check clock for all four December 7–10 dates. Only December 9 gained
the weekly risk section. The dated scheduler entries were verified
after deployment. Market-day checks remain pending.

`--verify-context` now rebuilds the candidate section of a retained
report at its original check time. Later arrivals stay outside
that view. The replay verified the December 7 and December 11
preflights from E290 and the new December 9 preflight. A test
rejected a report whose pending candidate was replaced with a
snapshot based on later evidence.
[Retained report verification](../reports/v1-forward-observer-operations.md#scheduled-observation-receipts)

The verified December 9 preflight
`opening-research-receipts/20261205T094744744979Z.json` has SHA-256
`dbef410496925d7d94da75c834d471bc767c780289c3363ce313193a0ee3f46f`.

### E295. The evaluator can verify its approved inputs before scoring

`evaluate_replay.py --verify-inputs` uses the same frozen approval,
snapshot loader and session constructor as the evaluator. The
December 5 checks verified all 417 approved XLF SIP sessions and
161,730 minutes. All five early closes were in exploration and
had 210 minutes each. Both splits use the historical bar-end
availability assumption. Original delivery times remain unknown.

A command-level test verified the short-session count, failed
on a changed manifest and would fail if the verifier called the
scenario matrix. The input checks used only exploration and
validation.
[Commands and split counts](../reports/phase-1-next-steps.md#reproducing-the-phase-1-handoff)

### E296. The full opening report can replay its original check time

The derived IEX verification, IEX quote-history comparison, delayed
SIP candle replay and delayed SIP bar-history comparison now record
when each result became locally available. The check uses that
publication receipt before reading the result. The source page and
frame clocks still describe when the inputs arrived.

All four archived results verified at their newly recorded scratch
publication clocks and stayed hidden one microsecond earlier. A test
rejected a retained report whose older IEX section was replaced with
later evidence. The deployed reader reproduced all sections of the
December 7, 9 and 11 preflights. Its eight jobs are loaded for their
original market times.
[Retained report verification](../reports/v1-forward-observer-operations.md#scheduled-observation-receipts)

The private `opening-receipt-deployment-v1/20261205T100105721490Z.json`
has SHA-256 `36715705ea4d3ecbe06be53f77edb619dd34761c4b549572ee4e348d44f186d3`.

### E297. The registered IEX coverage reconstructs from the archived pages

The registry audit followed the IEX fit and validation receipts to
all four bar snapshots and 556 quote windows. Across 602 page pairs,
it checked the original request chain and matched each normalized
page to the original response bytes. A test rejected a raw page
swap even after its file and manifest checksums were recomputed.

At the registered 250 ms marks, both quotes were present on 187 of
199 bar-eligible training dates and 75 of 79 bar-eligible validation
dates. The corresponding 1,000 ms coverage was 192 and 78 dates.
The audit used the archived IEX event timestamps and bar-end
availability assumption. Original delivery times remain unknown.
[Registration audit and retained receipt](experiment-ledger.md#registration-and-receipt-audit)

### E298. Four XLF inputs share 406 dates and one NFCI week crosses the split

The audit joined Cboe term structure, the prior Treasury curve,
matched SOFR and EFFR dates, and the most recent NFCI risk reading
whose first vintage preceded the opening date. It rebuilt the
three coverage reports from their archived sources and checked the
first 30 completed minutes on each feed independently. The table
uses regular sessions and the historical bar-end availability
assumption.

| Approved split | Regular openings | All four candidate dates | Complete SIP XLF and SPY openings on those dates | Complete IEX XLF openings | Complete IEX XLF and SPY openings |
| --- | ---: | ---: | ---: | ---: | ---: |
| Exploration | 329 | 324 | 324 | 291 | 283 |
| Validation | 83 | 82 | 82 | 79 | 79 |

The common dates used 71 NFCI reference weeks in exploration and
18 in validation. One reading, for the week ending January 23,
2026, was shared by the January 29 exploration opening and the
January 30 and February 2–4 validation openings. Any weekly
uncertainty estimate must account for the shared reading across
those five dates. The approved date boundaries still apply.

On 86 of the common dates, the opening-date NFCI vintage contained
a newer reference week. The coverage check used the earlier
reading on those dates. Zero common dates also had evidence of
the required Treasury pair in ALFRED by the prior calendar day.
Historical local availability for the joint candidate inputs at
10:00 a.m. Eastern remains unverified. The bar counts establish
opening coverage under the historical clock assumption.

```sh
uv run --no-sync python scripts/audit_opening_candidate_cohort.py
```

The private `opening-candidate-cohort-v1/coverage.json` binds the
three source reports and the per-session evidence. Its SHA-256 is
`cbde06a50fdeff6ea468d696caf02d838c4273ae4ba143322fdc4d46243828c6`.

### E299. H.15 release schedules and exact Treasury lags

The audit archived 21 Federal Reserve monthly calendars with 429
H.15 slots, all listed at 4:15 p.m. Eastern. Of the 404 required
prior-equity-session pairs found only in the opening-date ALFRED
vintage, 402 had a Board slot after the 10:00 opening cutoff.
December 3, 2024 and December 15, 2025 had both yields in ALFRED
and no H.15 slot on the corresponding Board calendar. ALFRED
also listed December 24 and 26, 2025 as release dates, although
the required pairs were absent from both opening-date vintages.
Original intraday publication and local receipt times remain
unverified for both H.15 and the direct Treasury feed.
[Board H.15 posting schedule](https://www.federalreserve.gov/releases/h15/) ·
[December 2024 Board calendar](https://www.federalreserve.gov/newsevents/2024-december.htm) ·
[December 2025 Board calendar](https://www.federalreserve.gov/newsevents/2025-december.htm) ·
[ALFRED H.15 release dates](https://alfred.stlouisfed.org/release/downloaddates?rid=18)

The lag audit used the exact preceding equity session at each
offset and tested for both yields in the ALFRED vintage from the
calendar day before the opening. All pairs it found matched the
latest Treasury export on the same observation date.

| Exact equity-session lag | Exploration pairs / 334 | Validation pairs / 83 |
| --- | ---: | ---: |
| One session | 1 | 1 |
| Two sessions | 323 | 83 |
| Three sessions | 329 | 83 |

The existing three-session Treasury design still has five gaps.
Four required a Columbus Day or Veterans Day curve absent from
the Treasury export. The fifth was December 29, 2025. Its required
December 23 pair appeared in the December 29 vintage and was absent
on December 28. The combined calendar from E298 includes all five
exceptions, so the three-session diagnostic has prior-date
evidence for 401 of the 406 common openings.
[Existing three-session design](../reports/v1-xlf-yield-curve-level.md) ·
[December 2025 Board deferral notice](https://www.federalreserve.gov/newsevents/2025-december.htm)

```sh
uv run --no-sync python scripts/audit_opening_treasury_release_calendar.py
```

The private `opening-treasury-release-calendar-v1/reconciliation.json`
has SHA-256 `3477a9e288ed460ede54d31589396c9b183f2a0c2162b41a234818f1de1f4d89`.

### E300. An afternoon pilot for the direct Treasury publication

Five December 7 samples at 3:24, 3:40, 3:55, 4:20 and 6:05 p.m.
Eastern target the December 7 curve for the December 8 opening.
Treasury builds the curve from quotes around 3:30 p.m. and says
it is usually available by 6:00 p.m. The sample times bracket
those clocks and the prior December 4 publisher timestamp.
[Treasury yield curve methodology](https://home.treasury.gov/policy-issues/financing-the-government/interest-rate-statistics/treasury-yield-curve-methodology)

Each sample verifies the publisher manifest and both rate artifacts.
The audit keeps the manifest receipt, publisher timestamp and
local archive time for the earlier and expected curves it observes.
The first verified local copy determines availability by the next
opening cutoff. A synthetic run reproduced the earlier view after
the expected pair arrived and kept each sample on the December 8
opening. The first observation is bounded by the sampling schedule.

A December 5 preflight verified the December 4 pair with publisher
time 20:46:57.759 UTC on December 4 and a new local archive time
of 10:23:24.049 UTC on December 5. The Mac loaded all 15 Treasury
slots and the reader verified the retained December 8 preflight.
The five afternoon market samples remain pending.
[Scheduled receipt checks](../reports/v1-forward-observer-operations.md#scheduled-observation-receipts)

The private `treasury-release-pilot-deployment-v2/deployment.json`
has SHA-256 `59ec27e2bf9e4d29e030012536a49f0a1b2a133c92051f8f7efe97fead7f401c`.

### E301. SQLite recovery preserves the last committed order and halt

The restart drill killed a synthetic writer after SQLite had
written rollback pages and before its next transaction committed.
An ordinary read-only connection returned
`SQLITE_READONLY_ROLLBACK`. The replay and shutdown readers now
let SQLite roll back that interrupted transaction before exposing
the committed snapshot.

The reopened order journal still held the partial fill and the
reservation for three remaining shares. The interrupted
cancellation appeared only after a retry committed it. A second
retry found it already present. The separate halt journal kept
its committed shutdown and recovered without the interrupted
shutdown record. Both drills used synthetic journals.
[Offline halt rehearsal](../reports/v1-forward-observer-operations.md#offline-halt-rehearsal)

### E302. A journal is published after its opening record commits

Killing either synthetic journal initializer during its first
transaction used to leave a zero-byte file at the final path. A
retry then failed because the path already existed. The order and
halt journals now commit setup in a private sibling directory,
close the database and publish it atomically at the final path.

The process-kill drills covered both sides of publication. Before
publication, a fresh initializer could use the same final path.
Immediately after publication, a fresh reader recovered the
committed opening record or halt identity. Two simultaneous
initializers published one journal with the winning run identity.
A process kill can leave a private staging directory behind.
[Offline halt rehearsal](../reports/v1-forward-observer-operations.md#offline-halt-rehearsal)

### E303. The shutdown reader reproduces the flat-account decision

The offline status command accepted a retained flat claim with a
matching journal digest even though replay showed one held share and
an open order. A flat confirmation now retains its exact post-halt
account snapshot and age limit alongside the journal evidence. The
reader reconciles that snapshot against the journal at the recorded
cutoff before clearing the alert.

In the synthetic drill, a matching pair of digests could still
describe a contradictory account snapshot. The command returned
status 3 and left both quantities unknown. The command also rejected
a snapshot that exceeded its saved age limit. Replaying the original
valid snapshot, cutoff and age limit restored a legacy receipt's
verification and preserved its original bytes.
[Operator status after restart](reviews/2026-12-04-exchange-status-rehearsal.md#operator-status-after-restart)

### E304. The late SPY audit requires exact quote matches

The late-checkpoint audit previously reported `reconciled` after
comparing three same-timestamp quotes with different ask sizes. It now
requires exact matches between stream and history and a REST quote
present in both. Additional copies of a matched quote are counted as
repeats. The synthetic fixtures exercised each source disagreement.

The December 4 archive reproduced 17,997 historical records received
by the cutoff, 27 received during the grace period and 58 extra stream
copies of matching records. The exact REST quote had already arrived
in the stream when the REST response was received. A replay one
nanosecond before the final historical page withheld the comparison.
[Three-source reconciliation](reviews/2026-12-04-c3-price-mark-receipts.md#reconciliation-across-stream-snapshot-and-history)

A separate issuer sample at 10:45:50.919500 UTC on December 5 still
showed the December 3 official close. The audit switched to the newly
archived response at its exact receipt time and kept the December 4
close unresolved ahead of the December 7 opening cutoff.
[Issuer receipt check](reviews/2026-12-03-spy-issuer-availability.md#successful-responses-that-still-show-an-earlier-close)

### E305. Advancing the account date preserves pending cash after restart

The synthetic restart gate showed $100 pending and zero settled.
Advancing that returned account to its existing session date used to
release the credit and size a one-share entry. The recovered account
now requires settlement confirmation through date advances, fills and
serialization. The drill kept sizing at zero while the credit was pending
and sized one share when a complete snapshot confirmed the release.
The same-day account update used the snapshot's actual receipt time.
[Cash confirmation after restart](reviews/2026-12-04-equity-settlement-calendar.md#cash-confirmation-after-restart)

### E306. The readiness journal retains the inputs to its decisions

The stale-data drill previously retained the decision ID, cutoff and
reason. The data clock, heartbeat and age limits now commit alongside
the outcome. A reader replays each attempt against the prior journal
rows with the recorded ages, operator action and upstream blockers.

A new process reproduced the disconnect halt after SIGKILL. A
simulated evidence-write failure rolled back the decision and allowed
the same ID to be checked on retry. Changing a duplicate's saved
outcome to ready failed replay even after recomputing its hash. The
clock check also recovered a difference of one nanosecond.
[Readiness audit command](../reports/v1-forward-observer-operations.md#offline-halt-rehearsal)

### E307. Restart readiness replays the exchange and account sources

The combined synthetic restart check now commits the visible exchange
messages, account snapshot and age limit with the gate result. A hash
binds the order history through the decision cutoff. The audit rebuilds
the exchange and account blockers and checks the reconciled cash.

In the drill, a later cancellation left the earlier halt decision
reproducible. A future account snapshot stayed out of the saved
decision. Rewriting the exchange status code or account cash caused
the audit to reject the receipt even after its hash was recomputed.
A different order journal with the same run ID also failed verification.
[Restart source audit](../reports/v1-forward-observer-operations.md#offline-halt-rehearsal)

### E308. The session audit reproduces the calendar gate and scheduled latch

The session drill now retains the XNYS calendar version, Eastern date,
UTC session bounds and shutdown deadline. The timer commits its source
with the first latch. The audit verifies the calendar row and checks
that the scheduled latch preceded a decision made after the deadline.

For the December 24 early-close fixture, the deadline was 17:53 UTC.
The restarted process latched at 18:01 UTC and the audit reproduced
both times. A rehashed change to the open and a rehashed early latch
both failed verification. A decision one nanosecond after the first
eligible minute stayed outside the entry grid. A legacy timer still
blocked entries and reported incomplete source evidence.
[Session and timer audit](../reports/v1-forward-observer-operations.md#offline-halt-rehearsal)

### E309. A session-scoped restart produces one entry decision

At 15:30 Eastern, the reconciliation-only check allowed a fresh
account while the session gate blocked the entry. The session-scoped
check now applies both gates and exchange status at the same cutoff.
Its receipt keeps all three sources and one verdict per attempt.

The drill reproduced a pre-window block with an open order, a ready
decision at 10:00 Eastern after cancellation, and a block at the
15:30 cutoff despite fresh account evidence. A restart at 15:54
latched first, including when the order journal was unavailable.
The reader rejected a rehashed change to the nested calendar row.
[Session-scoped restart audit](../reports/v1-forward-observer-operations.md#offline-halt-rehearsal)

### E310. Dated archives for the XLF funding pair

The audit archived 86 ALFRED response batches for SOFR and EFFR across
the 417 approved exploration and validation openings. For each series,
it took the latest effective date in the vintage and compared the
pair with the dates in the New York Fed historical export. An older
common date could not replace a mismatch between the latest dates.
[ALFRED SOFR](https://alfred.stlouisfed.org/series?seid=SOFR) · [ALFRED EFFR](https://alfred.stlouisfed.org/series/downloaddata?seid=EFFR)

| Split | Openings | Matching latest dates in the NY Fed export | Expected pair in prior-day vintage | Expected pair in opening-date vintage |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 334 | 333 | 0 | 329 |
| Validation | 83 | 82 | 0 | 82 |

The four bank-holiday exceptions were October 14 and November 11, 2024,
and October 13 and November 11, 2025. Both opening-date vintage series
still showed an older effective date. The next calendar day's vintage
contained both expected rates in all four cases. The April 21, 2025
and April 6, 2026 openings retained the different SOFR and EFFR dates
that followed Good Friday. The rate values for the 411 matching pairs
agreed with the archived New York Fed export.
[New York Fed publication and revision policy](https://www.newyorkfed.org/markets/reference-rates/additional-information-about-reference-rates) · [2025 Good Friday notice](https://www.newyorkfed.org/markets/opolicy/operating_policy_250328a) · [2026 Good Friday notice](https://www.newyorkfed.org/markets/opolicy/operating_policy_260312a)

Of the 406 regular openings in the common candidate cohort, 320 of
324 exploration openings and 82 of 82 validation openings had the
expected funding pair in the opening-date vintage. The vintage gives
a calendar date. The original morning publication version and local
receipt by 10:00 a.m. Eastern remain unverified.

```sh
uv run --no-sync python scripts/audit_opening_funding_vintages.py
```

The private `opening-funding-alfred-vintages-v1/coverage.json` has
SHA-256 `16b8dea5310eece66caab56d1b6f374afe7cae345fb5fdc9702e6cefe08e04c0`.

### E311. Dated evidence for the VIX leg of the XLF volatility pair

Cboe's public histories contain the required prior-session VIX and
VIX9D closes for all 417 approved openings. The archived ALFRED Cboe
release listing lists VIXCLS. It provides no VIX9D series for this
audit, so the dated comparison covers the VIX leg. VIX3M is a separate
index with a different horizon. [Cboe daily histories](https://www.cboe.com/tradable_products/vix/vix_historical_data) · [ALFRED Cboe release](https://alfred.stlouisfed.org/release?rid=200)

| Split | Openings | Required VIX in prior-day vintage | Required VIX in opening-date vintage | Prior close under original / updated method |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 334 | 306 | 327 | 91 / 243 |
| Validation | 83 | 83 | 81 | 0 / 83 |

Nine batched vintages contained a VIX observation dated after the
vintage itself. Each single-vintage request reproduced the later row.
All nine later dates fell outside the NYSE core-session calendar. The
audit excludes those vintages and retains the original responses and
the anomaly dates. Every required close was present in at least one
usable vintage, and the compared opening-date VIX closes agreed with
Cboe. The opening-date vintages included that session's own close on
380 dates, so those vintages cannot establish visibility at 10:00 a.m.
Eastern. Original local receipt times for the pair remain unverified.
[VIXCLS dated archive](https://alfred.stlouisfed.org/series?seid=VIXCLS)

Cboe applied its revised strike-selection rule to both indices on
February 10, 2025, excluding options with either side quoted at zero.
The February 10 opening still used February 7 closes. February 11
was the first opening whose prior close used the new rule. On the
common regular-session calendar, the original method covers 87 of
324 exploration opens and zero of 82 validation opens. This records
the method exposure from source dates without measuring its effect
on the candidate. [Cboe notice C2025013102](https://cdn.cboe.com/resources/release_notes/2025/Modifications-to-the-Strike-Selection-in-Volatility-Index-Calculations.pdf)

```sh
uv run --no-sync python scripts/audit_opening_cboe_vix_vintages.py
```

The private `opening-cboe-vix-vintages-v1/coverage.json` has SHA-256
`eca4e8d8ba5bc5a050639c5dd2e218d282629d297720bbd63e4624a10cc6eb7f`.

### E312. Joint date evidence on the common XLF opening calendar

The joint audit rebuilt the cohort, Cboe VIX, Treasury and funding
reports from their archived sources and checked the approved dates
and UTC cutoffs before joining them. The 406 common regular openings
divide into 324 exploration and 82 validation openings. None had
the exact preceding-equity-session Treasury pair or the expected
funding pair in the preceding calendar day's vintage. The dated
Cboe evidence covers VIX. VIX9D still has only later export coverage.

By opening date, 319 exploration and 82 validation dates had aligned
evidence for the dated legs. This uses the expected funding and
Treasury pairs in the opening-date vintage, the required VIX close
in either vintage, and the NFCI reference already documented before
the opening date. March 14 and December 2, 2025 relied on an opening-date
VIX vintage that already contained the close from that same session.
The original local receipt by 10:00 a.m. Eastern remains unverified.

The preceding-calendar-day diagnostic required a VIX close matching
Cboe, an earlier NFCI vintage, and a funding pair whose latest SOFR
and EFFR effective dates matched each other and whose values matched
the later New York Fed export. The funding observations were two to
five calendar days old. April 22, 2025 and April 7, 2026 had different
latest funding dates. Treasury rows had to match the later direct
export on the exact equity-session date for each lag from E299.

| Exact Treasury lag | Treasury evidence, exploration / 324 | Treasury evidence, validation / 82 | Joint evidence, exploration / 324 | Joint evidence, validation / 82 |
| --- | ---: | ---: | ---: | ---: |
| One session | 0 | 0 | 0 | 0 |
| Two sessions | 317 | 82 | 291 | 81 |
| Three sessions | 319 | 82 | 293 | 81 |

The two longer lags shared 369 dates. Three exploration dates had
joint evidence at two sessions only, and five at three sessions
only. This coverage diagnostic keeps the existing candidates and
lags as recorded. It gives no timestamp for VIX9D or evidence of
original local receipt for the other inputs.

```sh
uv run --no-sync python scripts/audit_opening_candidate_vintage_overlap.py
```

The private `opening-candidate-vintage-overlap-v1/coverage.json` has
SHA-256 `674ed801e021c70dc1c5bfd7c3aa2264d1a4241249059e0455a00aaed5c5e910`.

### E313. One prospective cutoff for the four XLF context inputs

The December 9 opening now has a funding capture alongside the
scheduled Cboe, Treasury and NFCI captures. The funding observer
requires December 8 SOFR and EFFR. NFCI requires the Chicago Fed's
December 4 reference week. The report can establish joint coverage
only when all four archived inputs were available by 10:00 a.m.
Eastern. It records the latest of their four local availability
times. A rehearsal accepted the last receipt at exactly the cutoff
and marked coverage incomplete when it arrived one microsecond later.

The deployed reader reproduced both the original December 9
preflight and the new preflight with four pending inputs. The
separate funding job is loaded and its out-of-window run exited
zero. The scheduled captures will supply the first joint receipt
evidence for this opening.
[December 9 observation schedule](../reports/v1-forward-observer-operations.md#scheduled-observation-receipts)

### E314. Restart decisions retain their committed order receipts

A synthetic restart check saw an activation and a partial fill,
then blocked because the order was still open. The cancellation
committed after that check with an availability timestamp equal
to its cutoff. The next check at the same timestamp saw the
cancellation and verified the account with no open orders. The
old audit could replay only the later view because it used the
timestamp to rebuild the earlier input set.

New readiness receipts retain the count and hash of the order
records used by the check. Fresh audit processes reproduced the
blocked decision from two records and the ready decision from
three. A changed count with the original hash failed verification.
Earlier receipts still use their original timestamp and hash, so
they have no record of the commit boundary if the histories diverge.
[Offline restart audit](../reports/v1-forward-observer-operations.md#offline-halt-rehearsal)

### E315. First-week archive retrieval at the scheduled coverage check

The audit verified all ten archived SIP bar snapshots and all 15
calendar quote windows from November 30 through December 4. At
the scheduled 3:30 p.m. Pacific check, the last HTTP page had
arrived for eight bar snapshots and 12 quote windows. The five
remaining snapshots all belonged to December 4 and finished
downloading about 35 minutes later. The first retained successful
archive check for that day records that all three initial archive
checks failed and that all three passed after the recovery.

The report retains the page clock and verified manifest hash
for each snapshot. The daily health receipts separately show
when a completed check first recorded the archives as verified.
The report leaves original market receipt times unknown.
[First-week retrieval audit](../reports/v1-forward-observer-operations.md#first-week-retrieval-cutoffs)

### E316. Active quote tapes retain their local publication observation

The active quote wrapper now records when it verified and synced a
completed tape. The receipt binds that observation to the manifest,
the compressed tape and a matching HTTP attempt. A rehearsal
interrupted receipt publication after the tape was complete. The next
run verified the saved tape and recorded the later observation without
another fetch. A clock set before the terminal HTTP receipt failed
publication verification.

The installed collector reran successfully against the four complete
tapes through December 4. Their publication clocks remain unrecorded,
and all 22 registered file hashes verified in the checkout and the
deployment. The first live publication receipt is pending a new
capture. Original market receipt times remain unknown.
[Active-interval archive evidence](../reports/v1-forward-observer-operations.md#active-interval-page-receipt-records)

### E317. A weekly bank-reserve and Treasury balance input for XLF

A candidate study would test whether XLF opening-range breakouts
are less persistent after a week in which reserve balances fall
and the Treasury General Account rises. It would use successive
weekly averages from Table 1 of the Fed's H.4.1 release, with each week taken
from its own archived release. Compare the joint condition with the
same opening setup and a reserve-only condition. Both balances sit on
the Fed's balance sheet alongside other liabilities. Observations
that reuse a weekly release belong to the same inference group.
[Federal Reserve balance sheet research](https://www.federalreserve.gov/econres/feds/files/2026019pap.pdf) · [H.4.1 release notes](https://www.federalreserve.gov/releases/h41/about.htm)

The audit archived 90 original Board releases including the lead-in,
and 32 ALFRED response batches. At each opening it uses the latest
Board release dated before the Eastern session date. The two ALFRED
series switched from billions to millions on November 13, 2025.
Applying the units for each vintage reconciled both series to the
Board's reported millions on 89 of 90 release dates. The Board's
April 3, 2025 document contains the April 2 weekly averages. Both
ALFRED series first matched that week in the April 10 vintage.
[WRESBAL vintage units](https://alfred.stlouisfed.org/series?seid=WRESBAL) · [WTREGEN vintage units](https://alfred.stlouisfed.org/series?seid=WTREGEN) · [April 3 Board release](https://www.federalreserve.gov/releases/h41/20250403/)

| Coverage measure | Exploration | Validation |
| --- | ---: | ---: |
| Regular openings with an earlier Board release | 329 / 329 | 83 / 83 |
| Both series corroborated by an earlier ALFRED vintage | 324 / 329 | 83 / 83 |
| Distinct reference weeks used by regular openings | 70 | 18 |
| Reference age in calendar days | 2–12 | 2–8 |

The latest reference weeks are disjoint across the two regular
opening splits. Five exploration openings from April 4 through
April 10 used the April 2 Board week while ALFRED still lacked
prior-date corroboration. Six of the 90 Board releases followed
the reference Wednesday by more than a day. The December 24,
2025 week was published on December 29, and the December 29
opening used the earlier reference week. Original local receipt
times remain unverified. The candidate has only a coverage audit.
[Board release calendar](https://www.federalreserve.gov/releases/h41/) · [December 29 Board release](https://www.federalreserve.gov/releases/h41/20251229/)

```sh
uv run --no-sync python scripts/audit_opening_h41_liquidity.py
```

The private `opening-h41-liquidity-v1/reconciliation.json` has
SHA-256 `e37f9a0851c1de94e5265d7da494d40ef4bba57616c93fe3d902018b8f92fcbe`.

### E318. A prospective H.4.1 check for the December 11 opening

The December 11 opening report checks whether the December 3 and 10
Board releases were both archived and verified by 10:00 a.m.
Eastern. Each document supplies the two Table 1 weekly averages
for its own Wednesday. The first verified versions are retained,
and the pair becomes available at the later of their local archive
times. A rehearsal verified a pair completing exactly at the
cutoff and marked a pair completing one microsecond later as late.

The preflight fetched and verified the December 3 Board document
for the December 2 reference week. The December 10 release remains
pending. The local job is loaded for the before-release and
after-release checks and conditional retries. The deployed
reader reproduced both the earlier December 11 report and the
pending report with H.4.1 scope.
[Prospective schedule](../reports/v1-forward-observer-operations.md#scheduled-observation-receipts) · [December 3 Board release](https://www.federalreserve.gov/releases/h41/20261203/)

### E319. Rejecting off-grid bars and mixed feeds before replay

A full approved-path test snapshot previously passed the frame
loader with one bar shifted one nanosecond off the minute grid.
The new check rejects it before returning the rows. The replay
clock also rejects an input that switches feeds or adjustments
within a symbol. Separate symbols can share the clock.

The audit reproduced all 417 approved sessions with 161,730 paired
XLF and SPY minutes. The December 4 IEX receipt reproduced all
four checkpoints with its original reporter files and the current
clock. The current reporter had a different code fingerprint,
so the runbook now gives the matching revision and commands.
[Approved replay checks](../reports/phase-1-approved-replay-clock.md#minute-alignment-and-feed-identity) · [IEX receipt reproduction](../reports/v1-forward-observer-operations.md#which-clock-the-opening-decision-trace-uses)

### E320. Opening receipts record the reporter's source fingerprints

The IEX opening status receipt now records the source hashes that
underlie its decisions. The verifier checks those hashes and each
decision's combined reporter fingerprint before opening the archived
capture. The rehearsal rejected a mismatched clock hash and an
earlier-format receipt with a changed combined fingerprint at
that boundary.

The deployed December 4 recheck reproduced all four checkpoints
from the receipt with 17 fingerprints. The earlier receipt also
reproduced with its original reporter files. The local 7:08 a.m.
Pacific scheduled status job now points to the new reporter
bundle for the remaining opening sessions.
[Opening receipt verification](../reports/v1-forward-observer-operations.md#which-clock-the-opening-decision-trace-uses)

### E321. The loaded opening pilot schedule matches its receipt windows

The December 5 preflight matched 86 triggers across 23 loaded
jobs for December 7–11. Each IEX verification is scheduled two
minutes and 15 seconds after its capture deadline. The final
dependency launches seven minutes before Friday's combined report.
The Friday IEX capture runs past 10:00 a.m. Eastern for later
quote coverage. The opening context cutoff stays at 10:00 a.m.

The narrowest checked margin is the auction poll. Its 9:46 a.m.
launch allows ten seconds through process startup to its latest
accepted request start. The Mac's active AC sleep assertion covers
the final report launch. The prospective auction and other market
receipts remain pending.
[Loaded schedule and receipt fingerprint](../reports/v1-forward-observer-operations.md#loaded-opening-schedule-for-december-711)

### E322. The auction observer has a full minute to start before its request

The loaded December 7–11 delayed SIP auction jobs now launch at
9:45 a.m. Eastern. That gives Python 70 seconds to start the original
9:46:05 a.m. request by its 9:46:10 a.m. deadline. The response cutoff
remains 9:46:50 a.m. A simulated 9:45 a.m. launch waited until the
request target. Both deployed collectors reproduced the same
December 4 evidence, and all five revised triggers are loaded.
[Auction schedule and receipt fingerprint](../reports/v1-forward-observer-operations.md#loaded-opening-schedule-for-december-711)

### E323. A late IEX history comparison retains its own publication time

Scheduled historical quote comparisons now wait for the opening
stream verification's recorded publication. The combined report
rejects a history receipt published before the stream verification
or before its last historical page arrived. This preserves the order
of the evidence when an interrupted verifier publishes on retry.

In the installed 45-minute rehearsal, the scheduled report time and
the last microsecond before publication both excluded the comparison.
At publication the reader reproduced all 45 boundaries. A retry
preserved the comparison's publication receipt, and the reader
reproduced four earlier preflight reports. The December 7–11
market receipts remain pending.
[Publication and replay procedure](../reports/v1-forward-observer-operations.md#historical-quote-verification-and-late-receipts)

### E324. Bank loan and deposit estimates as context for the XLF opening

A later study could ask whether the XLF opening-range breakout is less
persistent when commercial and industrial loan balances rise while deposits
fall. The context would use the two latest Wednesday columns in Table 2 of
the most recent H.8 release dated before the opening. Both balances would
come from that one edition. The comparator would use the same opening setup
without the H.8 condition. H.8 estimates describe U.S. commercial banks in
aggregate. Balance changes can reflect changes in bank structure as well as
credit or funding activity.
[Federal Reserve H.8 methods](https://www.federalreserve.gov/releases/h8/about.htm)

The audit archived 90 dated Board editions, including the lead-in. It found
both weekly rows in every edition. For 89 editions it could compare the
prior week's printed figures with that week's first archived print. At least
one figure changed in 87 of those comparisons. Both changed in 68. The
audit compares published levels at the Board's printed precision.
[Board release archive](https://www.federalreserve.gov/releases/h8/)

| Coverage measure | Exploration | Validation |
| --- | ---: | ---: |
| Approved openings with a prior-dated edition | 334 / 334 | 83 / 83 |
| Full sessions with a prior-dated edition | 329 / 329 | 83 / 83 |
| Distinct editions used at full sessions | 70 | 18 |
| Age in calendar days of the latest Wednesday at full sessions | 12–19 | 12–16 |

The January 23 edition supplies four exploration openings and the first
validation opening. Counting both Wednesdays in each pair, the weeks of
January 7 and January 14 appear on both sides. A later test would group
openings by the underlying reference weeks when assessing independent
evidence. The December 29 opening used the December 19 edition, whose
latest Wednesday was already 19 days old. Original local receipt times
remain unverified. This audit covers availability and revisions.
[January 23 Board edition](https://www.federalreserve.gov/releases/h8/20260123/) · [December 29 Board edition](https://www.federalreserve.gov/releases/h8/20251229/)

```sh
uv run --no-sync python scripts/audit_opening_h8_bank_credit.py
```

The private `opening-h8-bank-credit-v1/coverage.json` has SHA-256
`161f2e2b1082505e90c2c930618c26257de33d2d58f3b4692c50dc5775fb8a63`.
[H.8 coverage audit](../scripts/audit_opening_h8_bank_credit.py)

For the December 7 opening, the December 4 edition was received and
parsed on December 5 at `12:35:31.102232 UTC`, before the opening context
cutoff. It supplies both rows for November 25 and November 18. The private
`prospective/2026-12-07/check-20261205T123531102232Z.json` receipt has
SHA-256 `475753d92e757d5ffc67ac7578d45644fe0a52bdd48936ae9d5a677b7a7ae7c3`.
[December 4 Board edition](https://www.federalreserve.gov/releases/h8/20261204/)

### E325. The same verified H.8 edition covers all five opening reports

The December 7–11 reports now replay the December 4 release from
its saved Board response and recorded verification. Both documented
weeks become visible together at the local verification time. The
installed checks excluded the receipt one microsecond before that
clock and verified it at the boundary. A delayed-verification fixture
also showed how the same receipt can miss Monday's cutoff and qualify
for Tuesday's. Five opening reports that share this fingerprint
represent a single H.8 edition for research purposes.
[Scheduled H.8 context and evidence](../reports/v1-forward-observer-operations.md#h8-loan-and-deposit-context-for-december-711)

### E326. ALFRED and the dated H.8 release disagree at one opening

The audit compared all four Table 2 levels in each selected edition
with ALFRED's weekly loan and deposit series. It used the series' dated
units and rounded levels to the Board table's $0.1 billion precision.
The archive contains 86 response batches for 506 distinct vintage dates.
All 90 editions matched on their displayed release date. Using only the
prior calendar day's vintage, 333 of 334 exploration openings and all
83 validation openings matched. Among full sessions, the counts were
328 of 329 and 83 of 83.
[ALFRED loan series](https://alfred.stlouisfed.org/series?seid=TOTCI) · [ALFRED deposit series](https://alfred.stlouisfed.org/series?seid=DPSACBW027SBOG)

The exception was the December 29, 2025 opening. The latest earlier
Board edition is dated December 19 and ends with the December 10
Wednesday. The December 28 ALFRED vintage already contains the next
Wednesday and differs on all four levels from the December 19 edition.
A daily check showed that December 26 is the first ALFRED vintage
matching all four levels from the Board page dated December 29. The
replay continues to select the Board edition dated before the opening.
The two archive dates leave the original local availability unresolved.
[December 26 ALFRED vintage](https://alfred.stlouisfed.org/release?rd=2025-12-26&rid=22) · [December 29 Board edition](https://www.federalreserve.gov/releases/h8/20251229/)

For the December 7, 2026 opening, the separately retained December 4
ALFRED vintage matches all four levels in the saved Board edition.
The December 3 vintage is missing both November 25 observations and
has different November 18 levels. The December 5 cross-check retained
both vintage responses before the December 7 cutoff.

```sh
uv run --no-sync python scripts/audit_opening_h8_alfred.py
```

The private `alfred-vintage-coverage.json` has SHA-256
`12df90a1f91d8bbabec659d5ddedeb6810e310b63a6ea2698f50c6259a58c31f`.
The holiday investigation `alfred-vintages/december-2025-holiday/reconciliation.json`
has SHA-256 `24faa809ed5e5e817523d3d38e8cf7909dc3e5fb05a56ec709bd7c6988efb2b3`.
The prospective `comparison-20261205T124437178228Z.json` receipt has SHA-256
`8e65f5ffff443821b55aecd8ad632931883fb177fb44de8027b36ba6568ee621`.
[H.8 vintage audit](../scripts/audit_opening_h8_alfred.py)

### E327. A rate-limit wait can cross a historical report cutoff

The installed IEX history collector recorded a complete HTTP body
before a simulated report cutoff, then handed off the page two
seconds after the cutoff. The comparison verified only after its
own publication. A replay of the earlier report therefore still
shows the comparison as unobserved. The new body clock reveals
which part of the delay came after the response had arrived.
[IEX HTTP receipt rehearsal](../reports/v1-forward-observer-operations.md#http-body-receipt-and-page-handoff-for-iex-history)

### E328. Historical SIP agreement does not move a delayed candle's receipt earlier

A fresh SIP history request reproduced all ten minute-bar pairs in
the archived five-minute preflight for XLF and SPY. All ten original
stream bars arrived after their respective delayed cutoffs. The
history reader now records the HTTP body arrival and page handoff
and uses publication to decide when the comparison is visible.
The deployed rehearsal withheld the comparison one microsecond
before publication and verified it at publication. Friday's market
observation remains pending.
[Delayed SIP candle and historical comparison](../reports/v1-forward-observer-operations.md#december-11-delayed-vwap-close-receipts)

### E329. Dealer awards in the 10-year Treasury auction as XLF context

A later study could ask whether an XLF opening-range breakout is less
persistent at the first exchange opening after a nominal 10-year Treasury
auction when primary dealers take a larger share than at the previous
auction. Define the share as primary dealer awards divided by total
competitive awards. The comparison would use the same opening setup
without the auction condition. Reopenings qualify by original term, and
inflation-indexed notes are excluded. The awards describe one auction.
Subsequent dealer holdings require their own observations.
[U.S. Treasury auction data](https://fiscaldata.treasury.gov/datasets/treasury-securities-auctions-data/) · [TreasuryDirect auction timing](https://www.treasurydirect.gov/auctions/general-auction-timing/)

The audit reconciled the official result PDFs and Fiscal Data rows for
22 nominal auctions, including 14 reopenings. The original-term query
also returned 11 inflation-indexed auctions. In all 22 nominal rows, the
Fiscal Data record date was the issue date, 3–10 calendar days after the
auction. The result PDFs' creation clocks were 135–143 seconds after the
competitive close. Those clocks establish when the documents were made.
Original publication and local receipt times remain unverified.
[December 2025 reopening result](https://www.treasurydirect.gov/instit/annceresult/press/preanre/2025/R_20251209_2.pdf)

| Coverage measure | Exploration | Validation |
| --- | ---: | ---: |
| First openings after a documented nominal 10-year auction | 16 | 4 |
| Of those, openings after a reopening | 11 | 2 |

The first validation pair uses the January 12 auction as its prior
result. That auction also supplies an exploration opening. Grouping
by auction would account for that shared input in a future study.

The December 8, 2026 reopening announcement for CUSIP `91282CRX1`
sets the competitive close at 1:00 p.m. Eastern. The December 8
10:00 a.m. opening cutoff precedes it. December 9 is the first
candidate opening for the award figures. The result receipt is pending.
[December 8 reopening announcement](https://www.treasurydirect.gov/instit/annceresult/press/preanre/2026/A_20261203_5.pdf)

```sh
uv run --no-sync python scripts/audit_opening_treasury_auctions.py
```

The private `opening-treasury-auctions-v1/coverage.json` has SHA-256
`d520c7954299b02f5c821d55fcdc2f9862eeb978802d4470e09136b6f46c7d08`.
The prospective `announcement-20261205T125959354587Z.json` receipt has
SHA-256 `76f96873d9f3fc96095ec3cd121b708f223fc4ef8e0df63cc66a9031ba4ce3aa`.
[Auction coverage audit](../scripts/audit_opening_treasury_auctions.py)

### E330. The December 9 opening report checks for the December 8 auction awards

The observer checks the November 10 issue and December 8 reopening
as distinct auctions of the same CUSIP. It matches each result's
competitive and bidder awards between TreasuryDirect's index and PDF.
The November result verified in the deployed preflight. Five checks are
scheduled after the competitive close for the pending December result.
The opening report uses the later verification time of the two first
valid results. In a rehearsal a result at the 10:00 a.m. cutoff
qualified, and a result one microsecond later was recorded as late.
[Scheduled auction checks and retained preflight](../reports/v1-forward-observer-operations.md#december-9-treasury-reopening-award-receipts)

### E331. Treasury settlement fails as a weekly XLF context input

A later study could ask whether XLF opening-range breakouts behave
differently after the New York Fed reports that both Treasury fails
to deliver and fails to receive rose from the previous week. Use
the reported changes for non-inflation-indexed Treasuries and compare
the same opening setup with and without that condition. The two
series can reflect the same failed settlement. Each weekly total
can also count a fail across multiple days.
[New York Fed settlement-fails guide](https://www.newyorkfed.org/markets/pridealers_failsprimer.html) · [Primary dealer statistics](https://www.newyorkfed.org/markets/counterparties/primary-dealers-statistics)

The archived `SBN2024` export has all four level and change fields
for the 90 Wednesday reference weeks checked. The published changes
agree with the differences between the archived levels for both
series in all 89 weeks with an earlier comparison week. The audit
mapped coverage using the New York Fed's usual 4:15 p.m. Eastern
Thursday release clock and previous-week reference date. Original
publication and local receipt times remain unverified.
[New York Fed Markets Data API](https://markets.newyorkfed.org/static/docs/markets-api.html)

| Coverage on the nominal release schedule | Exploration | Validation |
| --- | ---: | ---: |
| Openings with all four fields in the archive | 334 / 334 | 83 / 83 |
| Distinct reference weeks | 70 | 18 |
| Mapped openings with an exchange closure on the nominal release date | 29 | 0 |

Six nominal release dates coincided with exchange closures. The
reference week was 9–15 calendar days old at the mapped openings.
The latest reference weeks are disjoint across the splits. The
January 14, 2026 reference week is shared when counting the prior
week used in each change. The release timing on closure dates would
need its own evidence before using these records for historical
decisions.

For the December 7 opening, the latest and dated New York Fed
exports agreed on all four fields for November 25. The local
verification was recorded on December 5 at `13:12:56.534202 UTC`.

```sh
uv run --no-sync python scripts/audit_opening_dealer_fails.py
```

The private `opening-dealer-fails-v1/coverage.json` has SHA-256
`c0809ee4e83986855bb06e3d7901ad01f3c1fbddf0f33cd951003c4d3011e917`.
The prospective `check-20261205T131256534202Z.json` receipt has
SHA-256 `4471ecfae7f0a13ad6ffbf441ebfacad915a0d7cc1aad0d8c9b68e952a24812f`.
[Coverage audit](../scripts/audit_opening_dealer_fails.py)

The opening observer now verifies that receipt from the original
responses. It will check the December 2 reference week before and
after the December 10 update and around the December 11 opening
cutoff. These observations test availability of the candidate input.
[Scheduled checks and verification](../reports/v1-forward-observer-operations.md#december-7-and-11-treasury-settlement-fails-receipts)

### E332. One manifest read for the approved replay

The approved input path uses the same manifest bytes for approval,
page membership, and page checksums. It verifies any registered
companion file under the same path guard before it decodes the
normalized pages. A fixture with a companion linked to a scratch
holdout directory stopped after reading the manifest. The research
registry audit verified the archived attribution bindings.
The paired XLF and SPY clock audit reproduced its retained receipt
across 417 sessions and 161,730 matched minutes. Both frozen XLF
splits passed the evaluator's input-only check.
[Replay byte binding](../reports/phase-1-approved-replay-clock.md#binding-the-bytes-used-in-replay)

### E333. Reproduce unresolved shutdown exposure after restart

The offline operator check now verifies both flat and unresolved
results against the retained account snapshot and order history.
In the rehearsal, editing the unresolved one-share count or
removing its account evidence made both account quantities unknown.
The original snapshot restored the historical one-share result.
Later synthetic exit receipts left that cutoff reproducible. A
separate post-exit snapshot was needed to confirm zero exposure.
[Shutdown rehearsal](reviews/2026-12-04-exchange-status-rehearsal.md#operator-status-after-restart)

### E334. Same-morning standing repo use and XLF openings

A later study could compare the same XLF opening-range setup on
days with and without a positive Treasury-collateral award in the
New York Fed's 8:30 a.m. Eastern standing repo result. The award
measures use of the Fed's operation by eligible counterparties.
The daily morning schedule began June 26, 2025. Full allotment
replaced the earlier aggregate cap on December 11, 2025, so
compare the regimes separately.
[Morning operation announcement](https://www.newyorkfed.org/markets/opolicy/operating_policy_250528) · [Full allotment announcement](https://www.newyorkfed.org/markets/opolicy/operating_policy_251210)

| Source coverage | Exploration | Validation |
| --- | ---: | ---: |
| Approved openings | 334 | 83 |
| Openings before daily morning operations | 184 | 0 |
| Morning results recorded | 148 of 150 | 83 of 83 |
| Recorded under the aggregate cap | 115 | 0 |
| Recorded under full allotment | 33 | 83 |
| Published zero Treasury awards | 104 | 61 |

October 13 and November 11, 2025, had an XLF session and no morning
repo result in the export. Both were SIFMA-recommended bond market
closures. The July 9 operation opened at 8:14 a.m. and closed at the
usual 8:30 a.m. Morning exercises before the
daily schedule and afternoon operations were excluded from this audit.
[SIFMA holiday archive](https://www.sifma.org/resources/guides-playbooks/us-holiday-archive)

Interpreted as Eastern, the archived `lastUpdated` field was within
15 seconds to 10 minutes of the close for all 231 results and before
the 10:00 a.m. XLF cutoff. The historical first-publication and local
receipt times remain unknown. The December 4 result was actually
verified on December 5 and classified as late. The December 7
collector will measure the receipt on its own session.
[Repo operations source](https://www.newyorkfed.org/markets/desk-operations/repo) · [Prospective checks](../reports/v1-forward-observer-operations.md#december-7-morning-standing-repo)

```sh
uv run --no-sync python scripts/audit_opening_standing_repo.py
```

The private `opening-standing-repo-v1/coverage.json` has SHA-256
`27c1e7cfcbcaaed787d4a0517e7d0fc39855aa521534bbec245693b87738bb4c`.

The December 7 opening report records both the first verified repo
receipt time and the latest verified version visible by the cutoff.
The report reproduced its original cutoff version after a synthetic
post-cutoff revision arrived. The deployed December 7 preflight and
three earlier opening reports reproduced from their archives.
[Opening report and rollout](../reports/v1-forward-observer-operations.md#december-7-morning-standing-repo)

### E335. Preserve forward coverage evidence through partial collection

The forward retrieval audit now reports failed inputs alongside
the snapshots it could verify and keeps the first successful
retained check for each collector. A replay at the December 4
scheduled cutoff verified 8 of 10 bar snapshots and 12 of 15 quote
windows. The five later snapshots became verifiable in the
next-day replay, which matched the earlier retained full report
on every common field. Terminal HTTP receipt still measures the
end of download. Original market receipt times remain unknown.
[Forward retrieval audit](../reports/v1-forward-observer-operations.md#first-week-retrieval-cutoffs)

### E336. Observe when forward SIP snapshots are verified locally

The read-only observer records the terminal HTTP receipt and the
first retained local verification for each exact manifest version.
The December 4 preflight verified two bar snapshots and three
calendar quote windows on December 5. The observation is visible
only from its actual publication time. Four daily checks are loaded
on December 7–11 to bracket the scheduled coverage check and follow
recovery. Later file versions carry their own first verification.
[Forward snapshot verification](../reports/v1-forward-observer-operations.md#local-verification-of-forward-sip-snapshots)

### E337. CFTC equity futures positioning and the XLF opening

A later study could ask whether an XLF opening-range break is less
likely to hold when leveraged funds' published net short position
in E-mini S&P 500 futures increased in the latest report. Use the
futures-only contract `13874A` and keep the published long and short
changes alongside open interest. The classification describes the
trader's predominant business, so it cannot establish the motive
for a position.
[CFTC futures-only data](https://publicreporting.cftc.gov/Commitments-of-Traders/TFF-Futures-Only/gpe5-46if) · [CFTC report methodology](https://www.cftc.gov/MarketReports/CommitmentsofTraders/index.htm)

For each of the 91 report weeks in the archive, the platform
returned equal row-creation and last-update timestamps. The audit
selected the most recent report whose current row version had a
platform update time at or before the opening cutoff. Those clocks
describe the platform records. Historical first publication and
local receipt times remain unverified.
[Platform timestamp definitions](https://dev.socrata.com/docs/system-fields)

| Coverage under the platform row clock | Exploration | Validation |
| --- | ---: | ---: |
| Approved XLF openings with an eligible archived report | 334 of 334 | 83 of 83 |
| Distinct report dates selected | 70 | 18 |
| Openings where a regular Friday clock selects a newer row | 66 | 0 |
| Selected report age in calendar days | 6–57 | 6–10 |

At the November 19, 2025 opening, the latest recorded report
was still dated September 23, 57 days earlier. Twelve of the
13 report dates in the revised catch-up table have a matching
platform creation date. The December 23 report was scheduled
for December 29. Its platform row was created on December 31
at `20:30:46.584 UTC`, and the dated HTML carries a December 31
`Last-Modified` header and matching CFTC values.
[CFTC catch-up schedule](https://www.cftc.gov/PressRoom/PressReleases/9147-25) · [December 23 dated report](https://www.cftc.gov/sites/default/files/files/dea/cotarchives/2025/futures/financial_lf122325.htm)

For the December 7 opening, the platform and the dated December 1
report agreed on all five fields. The local check became visible
on December 5 at `13:49:48.452478 UTC`. The CFTC has announced a
future move to semiweekly reports. The Friday comparison here
applies to the historical windows audited above.
[December 1 dated report](https://www.cftc.gov/sites/default/files/files/dea/cotarchives/2026/futures/financial_lf120126.htm) · [CFTC semiweekly announcement](https://www.cftc.gov/PressRoom/PressReleases/9316-26)

```sh
uv run --no-sync python scripts/audit_opening_cftc_positioning.py
uv run --no-sync python scripts/observe_opening_cftc_positioning.py status
```

The private `opening-cftc-equity-positioning-v1/coverage.json` has
SHA-256 `8de85cf5bb34e8596ccefed3952cba699f53d0c873dade004154b1ef81b6dbbe`.
The December 23 dated-source receipt has SHA-256
`3c125c475b6ae3054df740391f47041ab5753846f549f87e28f0c6dc87193b04`.
The December 7 `exports.json` has SHA-256
`eb5f519ec729d990c20b1aab0f26d3db4402ac2bf9b95d480b36978cfae1e79b`.

The December 7 opening report now replays the CFTC comparison at
its recorded cutoff. Follow-up comparisons are scheduled for 9:55
and 10:05 a.m. Eastern. An observed conflict before the cutoff
withholds the previously verified version, and a late revision is
retained in the audit trail. The deployed baseline and three
earlier reports reproduced.
[Opening report and verification schedule](../reports/v1-forward-observer-operations.md#december-7-cftc-equity-futures-positioning)

### E338. A delayed stop bar is checked when its receipt becomes visible

In the synthetic minute replay, a stop breach previously arrived
after the scheduled minute and the position stayed open until its
time exit. The runner now checks late receipts at the first eligible
replay cutoff. The fixture's late pre-entry low left the position
alone. Its later stop breach produced a sell intent at 10:07 a.m.
Eastern, with a fill visible at 10:09 a.m. When the designated
execution bar was removed, the replay halted with exposure unresolved.
[Offline rule and fill clock](../reports/phase-2-replay-protocol-draft.md#clock-and-fills)

### E339. Retain the source evidence for each minute execution attempt

The offline session result links fills to the designated bar and
its provider-response hash through the fill ID. It also retains
attempts that had no available observation, zero volume, inconsistent
timestamps, or a simulated price outside the intent's constraint.
The fixture with a bar arriving one microsecond late retained the
same attempt evidence as a missing bar. A failed exit still halted
the session with exposure unresolved.
[Execution attempt contract](../reports/phase-2-replay-protocol-draft.md#clock-and-fills)

### E340. Link an offline stop to its source bar and sell attempt

In the synthetic replay, two post-entry lows became visible at the
same cutoff. The exit event kept the earlier bar's provider response
hash, receipt time, and stop threshold, along with the entry fill ID
and sell intent ID. Reversing the input preserved the result. When the
current minute also breached the stop, its observation took priority.
Removing the sell execution bar preserved the exit evidence and left
the position unresolved.
[Exit evidence and precedence](../reports/phase-2-replay-protocol-draft.md#signals-and-exits)

### E341. Trace exits from a retained offline report

The evaluator can retain execution attempts, exit decisions, and
ledger fills alongside the approved manifest hash in its JSON report.
The synthetic CLI fixture exercised a purchase rejected by its price
cap and a later stop. The saved report linked the stop observation to
the entry fill, sell intent, and subsequent execution bar. Removing
the optional evidence fields yielded the original JSON, and both runs
produced the same Markdown.
[Replay evidence export](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E342. Verify a saved execution trace without opening the source dataset

The saved-report verifier reproduced individual execution outcomes in
all 32 synthetic replay scenarios from the reported bars and cost
settings. It rejected a changed fill price, a broken entry-fill link,
a stop observation arriving after its decision, a threshold that the
bar did not breach, and an omitted scenario. The receipt binds the
checks to the exact saved bytes with SHA-256.
[Saved report verification](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E343. Record the bars available to each offline entry

The exported replay evidence now links each buy intent to the bars the
entry rule read. The opening-range fixture reused its first 30 minutes
across two attempts and recorded each crossing separately. The wick
fixture retained 50 minutes for session VWAP, and the trend challenger
retained its first 60. A delayed opening bar prevented the first synthetic
entry and appeared in the later entry once it was available. The saved
report verifier reproduced each stop and purchase cap and rejected a
rehashed observation whose availability was after the decision.
[Entry evidence and verification](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E344. SPY close coverage for the turn-of-month candidate

McConnell and Xu define the window as the last trading day of one
month and the first three of the next. In close-to-close terms, the
candidate starts at the preceding close and ends at the third close
of the next month. The proposed SPY control starts five exchange
sessions after the candidate entry and holds for four close-to-close
intervals. This is the earliest later entry that shares no close mark
with the candidate. Both windows must fit in one data split. The audit
records their actual elapsed time and shortened sessions separately.
[McConnell and Xu, *Equity Returns at the Turn of the Month*](https://business.purdue.edu/faculty/mcconnell/publications/Equity-Returns-at-the-Turn-of-the-Month.pdf)

Etula and coauthors use institutional month-end cash needs and
settlement conventions to explain timing differences in market
pressure. The U.S. moved to standard T+1 settlement on May 28, 2024.
The earlier archive serves as a source check in its own settlement
regime. The modern window needs its own prospective test.
[Etula et al., *Dash for Cash*](https://wp.lancs.ac.uk/fofi2018/files/2018/03/FoFI-2018-0169-Kalle-Rinne.pdf) · [SEC T+1 final rule](https://www.sec.gov/files/rules/final/2023/34-96930.pdf)

| SPY archive | Complete calendar pairs | Both arms have final minutes | Both arms have Arca closing trades | Both arms have Arca official-close events | Different elapsed time |
|---|---:|---:|---:|---:|---:|
| Earlier close archive | 11 | Unchecked | 11 | 0 | 5 |
| Exploration | 15 | 15 | 14 | 15 | 8 |
| Validation | 3 | 3 | 3 | 3 | 2 |

Each evidence count requires all four endpoints of the pair. Three
modern pairs crossed a frozen split boundary and were excluded.
The September 5, 2025 control entry was the only modern endpoint
without an Arca closing-trade print in the auction archive. That
endpoint had an Arca official-close event. The separate one-minute
historical SIP trades request retained 1,454 records and found one
Arca official-close record and zero Arca closing trades. The official
prices agreed across the two historical SIP endpoints. Original receipt
times remain unknown.

NYSE Arca distinguishes its published close and its closing auction.
Its published regular-hours auction schedule has a closing freeze
before the auction. A separately registered protocol still needs a
broker order window, an early-close rule, a permitted fill source,
cash and distribution handling, and a prospective sample. The three
validation pairs provide a limited calendar sample. This pass checked
coverage.
[NYSE Arca auction schedule](https://www.nyse.com/trade/auctions) · [NYSE Arca official-close definition](https://www.nyse.com/publicdocs/nyse/regulation/nyse-arca/NYSE_Arca_Rule_1.1.pdf)

```sh
uv run --no-sync python scripts/audit_spy_month_turn_coverage.py
```

The retained `spy-month-turn-coverage-v1/coverage.json` has SHA-256
`a6e2e2bc8bb3d84e19b861c3f46ebae6e4fc4bd1a583dbc7b8b8e7df0203e7e4`.
The single-page `approved-auctions.json` has SHA-256
`59c77fedfa56fcac6902bfe5a4e976203763b4f66fc6eadacf586169f4e4df42`.
The separate `control-gap-2025-09-05.json` has SHA-256
`6d570b2201f7b7aac7db22a86e7760b1f0e9c070813b3e6fd57af95e8047babf`.
[Calendar and close-coverage audit](../scripts/audit_spy_month_turn_coverage.py)

### E345. SPY month-turn quotes before the broker boundary and venue freeze

Alpaca documents a 3:50 p.m. Eastern boundary for regular-session
closing orders. NYSE Arca's freeze starts one minute before the
scheduled auction. On a regular session, the two clocks are nine
minutes apart. The July 3, 2025 endpoint closed at 1:00 p.m. Eastern.
The audit sampled 12:50 p.m. as a diagnostic on that shortened day
and left the Alpaca early-close boundary unresolved. The venue freeze
reference for that day is 12:59 p.m.
[Alpaca closing-order documentation](https://docs.alpaca.markets/us/docs/orders-at-alpaca) · [NYSE Arca closing auction freeze rule](https://www.sec.gov/files/rules/sro/nysearca/2025/34-103938.pdf#page=10)

The collector retained the five seconds before each clock for every
eligible calendar endpoint. The historical API includes its requested
end time, so each request ended one nanosecond before the boundary.
All 144 windows returned one page. Every endpoint had a usable latest
two-sided event in both windows. These clocks describe historical quote
events. Original local receipt times remain unknown.
[Alpaca historical quotes API](https://docs.alpaca.markets/us/reference/stockquotes-1)

| Clock | Two-sided endpoints | Endpoints with a documented clock | Median spread | Oldest latest event |
|---|---:|---:|---:|---:|
| Broker reference | 72 | 71 | 0.225 bps | 656.496 ms |
| Venue freeze | 72 | 72 | 0.161 bps | 191.541 ms |

Joining the archived quote and auction evidence left 13 of 15
exploration pairs and all three validation pairs with events before
the documented broker boundary and an Arca closing-trade record at
each of the four marks. The June 2025 pair contains the shortened
July 3 endpoint. The August 2025 pair contains the September 5
control entry with an official-close event and zero closing-trade
records. Broker account acceptance and auction participation still
need separate evidence.

```sh
uv run --no-sync python scripts/audit_spy_month_turn_quote_clocks.py
```

The retained `spy-month-turn-quote-clocks-v1/coverage.json` reproduced
from the saved responses. SHA-256
`166609575a4eb2083ba7139e0ad67d7b030a498c3ca71ceec8d3d7c4b10828bf`.
[Historical quote-clock audit](../scripts/audit_spy_month_turn_quote_clocks.py)

### E346. Distribution entitlement and sale settlement on the SPY month-turn grid

For a close-to-close holding window, the ex-date belongs to the holder
when it falls after the entry date and on or before the exit date. A
fund payable date can fall inside a holding window even when the
distribution belongs to a prior holder. The audit applies those
boundaries to the retained SPY issuer and vendor terms and keeps the
payable date separate from the broker's account-credit clock.
[SEC investor bulletin on ex-dividend dates](https://www.investor.gov/introduction-investing/investing-basics/glossary/ex-dividend-dates-when-are-you-entitled-stock-and) · [State Street distribution history](https://www.ssga.com/us/en/individual/resources/documents/etf-dividend-distributions)

| Calendar sample | Complete pairs | Windows holding through an ex-date | Windows overlapping a payable date | Same-arm sales settling before the next entry date | Turn sale settling on the control entry date | Turn sale settling after the control entry date |
|---|---:|---:|---:|---:|---:|---:|
| Earlier close archive | 11 | 0 | 4 | 20 | 0 | 11 |
| Exploration | 15 | 0 | 4 | 28 | 15 | 0 |
| Validation | 3 | 0 | 1 | 4 | 3 | 0 |

Every same-arm sale with a later entry in its sample had an earlier
settlement date. For the modern cross-arm handoff, the paper calendar
endpoints both put settlement on the control entry date. The time
proceeds become available in the account remains unobserved. The
earlier sample's turn sales settled after the corresponding control
entries. The cash audit preserves the two windows as independently
funded arms.

The proposed December turn holds from the December 30 close to the
January 6 close. Its control holds from the January 7 close to the
January 13 close. State Street's 2026 schedule places the regular SPY
December ex-date on December 18, before either window. It also lists
a potential excise distribution on December 31 with a January 29
payable date. The December 31 ex-date falls in the turn window only.
The potential distribution stays conditional until observed in a
sponsor declaration.
[State Street distribution schedule, page 3](https://www.ssga.com/library-content/products/fund-data/etfs/us/distribution/SPDR_Dividend_Distribution_Schedule.pdf#page=3)

Two read-only issuer checks are loaded for December 30 at 3:45 and
3:48 p.m. Eastern (`20:45` and `20:48 UTC`). They precede Alpaca's
published 3:50 p.m. regular-session boundary. The new job shares the
existing sponsor response archive. Its time gate skips launches outside
the two designated UTC minutes, and the archive keeps the time each
response arrived. The earlier installed collector's capture logic
matched the checkout. The loaded checks and observed issuer versions
are separate evidence. Both December 30 observations are pending.
[Alpaca closing-order documentation](https://docs.alpaca.markets/us/docs/orders-at-alpaca)

```sh
uv run --no-sync python scripts/audit_spy_month_turn_cash_evidence.py
```

The retained `spy-month-turn-cash-evidence-v1/coverage.json` has SHA-256
`b32035c66f7652129217687fa4b26eb2ce5cc8bfb1a73198a3f9c26b8081d270`.
The issuer schedule receipt has SHA-256
`3e8c4c97aa5da0111ca4a3cf3c74196f2b55382c10f3c0bd7ccee1ed441f15f5`.
The `dec30-launch-preflight-20261205T145009361948Z.json` receipt has
SHA-256 `916b247ab2afaf677d9ce803bba981c5417b420d576dbf194eced06b9b2d55af`.
[Cash-date audit](../scripts/audit_spy_month_turn_cash_evidence.py)

### E347. Verify SPY sponsor publications at the December 30 boundary

The two December 30 checks now retain the issuer's HTTP receipt and
the time a hash-bound report became available on local disk. The
pre-boundary view uses the latest complete response whose report
became available strictly before `20:50 UTC`. A complete response
without a December 31 row leaves the potential distribution unresolved.
A failed or unparseable retry remains visible alongside the earlier
complete evidence. A later complete response can withdraw a previously
observed declaration.

The replay keeps later publication attempts and subsequent sponsor
versions in the audit record. In the installed synthetic check, a
December 31 declaration published exactly at `20:50 UTC` was visible
in the audit and excluded from the pre-boundary view. Restoring a
missing publication record reused the archived source without a second
request. The loaded December 30 jobs still start at `20:45` and
`20:48 UTC`. Both market-day observations are pending.

After the reference time, replay the retained evidence with:

```sh
uv run --no-sync python scripts/observe_spy_month_turn_distribution.py \
  status --as-of 2026-12-30T20:50:00Z
```

The private `spy-month-turn-distribution-cutoff-v1/launch-preflight-20261205T145547413984Z.json`
receipt has SHA-256
`56b033dcc402b1537a53ff7807e34be9a77f60d30c09641dcf6239486f692338`.
[SPY distribution cutoff recorder](../scripts/observe_spy_month_turn_distribution.py)

### E348. Schedule SPY month-turn quote and auction observations

The declared endpoints are the turn entry on December 30, 2026, the
turn exit on January 6, 2027, and the control entry and exit on January 7
and 13. The exchange calendar shows a regular session for each date.
The eight calendar triggers are loaded on the local Mac. All eight
market observations are pending, and the Mac needs to be awake and
signed in at the scheduled times.

For each date, the IEX check starts at `20:49 UTC` and requests the
latest SPY quote from `20:49:45` through strictly before `20:49:50 UTC`.
The quote qualifies as a two-sided observation only when its event is
from the same session, the response has arrived, and the archived report
is available strictly before `20:50 UTC`. The report records quote age
and spread. [Alpaca latest-quote endpoint](https://docs.alpaca.markets/us/reference/stocklatestquotesingle-1)

The separate SIP check starts at `21:20 UTC` and requests auctions in
the first minute beginning at `21:00 UTC`. It preserves each page and
reports Arca closing trades (`6`) and official closes (`M`) separately
after confirming pagination. The initial request window ends at `21:21 UTC`.
The collector can start subsequent pages before `21:23 UTC`, and the
status allows until `21:24 UTC` for local publication before reporting a
missing receipt. An IEX quote or SIP mark establishes a market-data
observation. Broker execution remains unverified.
[Alpaca historical auctions](https://docs.alpaca.markets/us/reference/stockauctions-1)

The Saturday transport check received a one-sided IEX quote and reproduced
the September 5, 2025 SIP official-close record. The installed runner
matched all eight loaded calendar triggers and declined to request data
outside a collection window. Synthetic verification excluded a quote
published exactly at the broker cutoff and rejected an incomplete
auction page chain.

```sh
uv run --no-sync python scripts/observe_spy_month_turn_market.py status
```

The private `spy-month-turn-market-receipts-v1/transport-preflight/20261205T1502619274Z.json`
receipt has SHA-256 `af6f62d67f352a62cf7653bfc55f4e7a03d72c46ae346b51d7b94438b8e7c193`.
The `launch-preflight-20261205T150608206499Z.json` receipt has SHA-256
`831c2cf5becca7bdd3a8df9d4dbe32289d15dcc0a953f10ad7f1cbde6cc7ae9b`.
[SPY month-turn market recorder](../scripts/observe_spy_month_turn_market.py)

### E349. Review both SPY windows at a common audit cutoff

The forward audit groups the four fixed endpoints into the turn and
control windows. Both market sources use one audit clock, while the
December 30 sponsor evidence retains the same broker reference as the
turn-entry quote. The report keeps an auction response with an official
close visible even when it has no unique closing-trade mark. It also
retains the market evidence when the sponsor receipt is unverifiable.

The December 5 check found four pending market checks in each window
and a pending sponsor check. A synthetic auction receipt stayed hidden
one microsecond before publication. At publication the official-close
event was visible and the missing closing-trade mark was reported.

```sh
uv run --no-sync python scripts/audit_spy_month_turn_forward.py
```

[SPY month-turn forward evidence audit](../scripts/audit_spy_month_turn_forward.py)

### E350. FINRA short-sale volume as next-session context

C16 asks whether the previous session's off-exchange short-sale share
adds information to a later XLF decision. The comparison uses the same
eligible decisions with and without the additional input. Boehmer, Jones
and Zhang motivate separating types of short selling with proprietary
NYSE order data. The FINRA files support a different question using
publicly reported off-exchange trades. They exclude exchange executions
and some offsetting activity, so the share can also reflect customer
trade facilitation. SPY is a separate context check. The decision clock,
exposure rule and holding period remain unresolved.
[Source paper](https://onlinelibrary.wiley.com/doi/abs/10.1111/j.1540-6261.2008.01324.x) · [FINRA interpretation notice](https://www.finra.org/sites/default/files/2019-07/information-notice-051019.pdf)

The source pilot used the five most recent completed NYSE sessions,
November 30 through December 4. All five consolidated files contained
one XLF row and one SPY row. For December 4, both symbols' short,
short-exempt, and total counts matched the sums of the facility files
exactly. The Alternative Display Facility file had a valid zero-row
trailer. Short volume already includes short-exempt volume. Both the
short count and its denominator come from the same consolidated row.
[FINRA file catalog](https://www.finra.org/finra-data/browse-catalog/short-sale-volume-data/daily-short-sale-volume-files) · [FINRA file layout](https://www.finra.org/sites/default/files/2021-07/DailyShortSaleVolumeFileLayout.pdf)

The December files contain fractional shares, although the downloadable
layout still describes whole numbers. The audit preserves up to six
decimal places without rounding and checks trade dates, row counts, facility
codes and the inclusive share totals. FINRA separately documents the
February 2026 start of fractional trade reporting.
[FINRA fractional reporting notice summary](https://www.finra.org/sites/default/files/2026-03/FEFQ1_2026.pdf#page=2)

FINRA publishes the files by 6 p.m. Eastern and can post revisions on a
later day. Nine of nine response body hashes matched in the re-fetch.
All five consolidated receipts were withheld at a cutoff one microsecond
before the first local HTTP response. The weekend pilot establishes
current archive coverage. The first-publication clock and the contents
visible at historical decisions remain unverified.
[FINRA publication and revision policy](https://www.finra.org/finra-data/browse-catalog/short-sale-volume-data/daily-short-sale-volume-files)

```sh
uv run --no-sync python scripts/audit_finra_short_sale_volume.py --capture
```

The private `finra-short-sale-volume-pilot-v1/coverage.json` receipt has
SHA-256 `281cb031c16ca016df9e6ddfe4de69b12d054e3799cf04c1f06b9223de19d699`.
[FINRA source coverage audit](../scripts/audit_finra_short_sale_volume.py)

### E351. Observe the FINRA file before the next core session

Three loaded jobs will check the December 7 consolidated NMS file at
5:55 and 6:05 p.m. Eastern and at 9:25 a.m. Eastern on December 8. The
first two bracket FINRA's published deadline. The third checks the
file before the next regular open. These are fixed source observations.
The C16 decision clock remains unresolved.
[FINRA daily file schedule](https://www.finra.org/finra-data/browse-catalog/short-sale-volume-data/daily-short-sale-volume-files)

Each checkpoint retains the original HTTP bodies and the availability
of the saved report. The replay identifies the latest verified canonical
file available strictly before 9:30 a.m. Eastern and checks both symbols
in that same version. It reports the separate catalog response and any
additional linked file for the trade date. Additional links still
require their own captured responses. A real catalog preflight was
rate-limited. The synthetic replay retained an HTTP 429 without losing
the canonical file, and excluded a different body published exactly at
the opening cutoff.

The installed runner returned three pending checks and declined to
request data outside its windows. The Mac needs to be awake and signed
in at each scheduled time.

```sh
uv run --no-sync python scripts/observe_finra_short_sale_volume.py status
```

The private `finra-short-sale-volume-pilot-v1/prospective-launch-preflight-20261205T151938799873Z.json`
receipt has SHA-256 `3e599fce0aa58cfb855f78b2d7fc7d97e9d432e715fdd78a3509f16d035cf57c`.
[FINRA publication recorder](../scripts/observe_finra_short_sale_volume.py)

### E352. Reconstruct offline entries rejected by sizing

The saved replay now keeps the decision time, source-bar references,
stop threshold and reason when a candidate fails whole-share sizing.
The report verifier reconstructs the cash account from the verified
fills and uses that state to independently check the recorded order
quantity or rejection. It applies fills available at the same cutoff
before sizing and settles credits on the next exchange session.

The synthetic CLI fixture retained a breakout rejected by its risk
budget. The verifier rejected a dropped rejection, a changed reason
and a changed buy size on an order that later expired at its price cap.
The settlement fixture withheld Friday sale proceeds from a same-day
entry and released them on Monday. Earlier saved-report schemas still
verify through the same entry point. The trace covers recorded candidates
that reached sizing.
[Saved replay verification](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E353. Match saved replay evidence to the approved source bars

The saved-report verifier can now check the frozen approval and approved
snapshot as well as the report itself. It matches the experiment, risk,
snapshot and spread bindings, then checks the retained entry, stop and
execution observations against the approved minute records. It also
checks an execution marked unavailable against the bar at its original
check time. Source checks preserve the historical bar-end clock assumption.

In the bound synthetic fixture, the source check rejected a rewritten
entry record even after its digest and all references were recomputed.
It also rejected rewritten execution and stop observations, an omitted
execution bar, and a session-end claim before the approved close. The
holdout path guard rejected a redirected manifest. The source check ran
without invoking the scenario matrix.
[Saved replay source verification](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E354. Rebuild and verify the frozen XLF Phase 2 evidence

The evidence-enabled replay rebuilt both approved XLF splits from the
frozen `v0.1.0` configuration. Every field present in the archived
exploration and validation reports matched the corresponding field in
the rebuilt reports. Version 3 added the execution evidence and source
catalog. The rebuild used code commit `e86ccb7`.

| Approved split | Archived scenarios matched | Execution attempts verified | Entry sizing decisions verified | Distinct source minutes checked |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 32 | 6,158 | 3,952 | 32,193 |
| Validation | 32 | 4,603 | 3,044 | 15,933 |

The verifier checked each report against its approved snapshot and
recorded the exact report and approval hashes. Source availability uses
the registered historical bar-end clock assumption. Both runs recorded
zero sizing rejections. Rejection handling has separate synthetic proof.

The private `phase2-replay-evidence-v3-20261205T153354199664Z` directory
contains the two rebuilt reports, source-verification receipts and
`reconstruction.json`. The combined receipt binds both runs and their
archived reports. Its SHA-256 is
`1e99f5f31a40b2fefc2ea1ecb2d652039afa16bb41b2ed6d6a42b433b4ef014b`.
[Frozen replay protocol](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E355. Verify the first required cutoff for frozen XLF exits

The source audit now reconstructs the position and risk state from
verified fills and approved minute bars. It follows the original
priority for stops, time limits, flattening and protective exits. It
checks that each recorded sale was proposed at the first cutoff that
required it and reproduces the recorded risk-halt transitions.

The synthetic audit rejected a later bar that also breached the stop
and an incorrect horizon or protective reason at the actual stop time.
On the retained Phase 2 reports it verified 2,206 exploration exits and
1,559 validation exits, including 37 protective exits across the two
splits. It also verified 31 exploration and 17 validation risk-halt
transitions. These checks start from recorded fills and use the frozen
historical bar-end clock assumption.

The two `exit-policy-verification.json` receipts are retained alongside
the rebuilt reports in `phase2-replay-evidence-v3-20261205T153354199664Z`.
The exploration receipt SHA-256 is
`caf4a2f8b6efcff9b180d9a977c2b9e9e19bfd88e4ca2825a1ea09c90ba3ade3`.
The validation receipt SHA-256 is
`b7ce2afb9a40a78fc4456495683c21324e605eb50dbf5c901a417ec14a2e7ca0`.
The validation rerun through the shared exit function matched all 32
scenario rows and the Markdown report. Its `validation-policy-refactor/parity-verification.json`
receipt has SHA-256 `3c144fa805dd25c7e9601da5ae766ebe6b0b2c624d5f21cf20735f56f62baa5b`.
[Saved replay source verification](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E356. Check for omitted entry decisions in frozen XLF replay

The approved-source audit reconstructs the entry decision at each
reached minute in the registered entry window. It includes sessions
with no fills. At each cutoff it uses the visible minutes and rebuilds
the account, pending order, session risk, and cooldown from the saved
evidence. A buy or sizing rejection must match the independently
reconstructed decision. The existing exit checks run in the same audit.

A bound synthetic report failed verification after a buy that never
filled was deleted. The audit also caught a removed sizing rejection and
a scenario with all its decisions removed. The original audited reports
for both real Phase 2 splits passed under the historical bar-end clock.

| Approved split | Scenario entry-window cutoffs checked |
| --- | ---: |
| Exploration | 798,173 |
| Validation | 633,532 |

The counts are per scenario, so a market minute can appear in several
scenarios. The `decision-policy-verification.json` receipts are stored
with the two rebuilt reports in `phase2-replay-evidence-v3-20261205T153354199664Z`.
The exploration receipt SHA-256 is
`655c6a01874ffc065689a3baed2dbb39825b88b680a2993abb296a459c18c988`.
The validation receipt SHA-256 is
`2c2332550e05425230551432ca84af6ce0aa543eb711cd7c6fb793b5f88d53ed`.
[Saved replay source verification](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E357. Observe IWM around the December Russell reconstitution

C17 asks whether a scheduled Russell reconstitution warrants a different
pre-close liquidity check for IWM. The fund tracks the Russell 2000 and
lists on NYSE Arca. SPY is the broad-market reference. Research on
Russell index membership motivates the event choice. The adjacent
December 10 session gives the December 11 observation a reference at
the same clock. Decision thresholds and any execution rules remain
unresolved.
[iShares fund mandate](https://www.ishares.com/us/products/239710/ishares-russell-2000-etf) · [Chang, Hong and Liskovich](https://www.nber.org/papers/w19290)

FTSE Russell schedules implementation after the December 11 equity
close and the first session with the recalibrated indexes for December
14. The publisher receipts verify the December 4 links for the public
Russell 3000 additions and deletions. The documents cover broad-index
additions and deletions. Russell 2000 migrations within the Russell 3000
require separate evidence. December 11 is also the fixed comparison
Friday for C10, so its closing observations include the reconstitution.
[FTSE Russell schedule](https://www.lseg.com/en/media-centre/press-releases/ftse-russell/2026/ftse-russell-announces-december-2026-russell-us-indexes-reconstitution-schedule) · [Publisher lists](https://www.lseg.com/en/ftse-russell/russell-reconstitution) · [C10 calendar overlap](reviews/2026-12-04-expiration-close-quotes.md#december-comparison)

The December 10 and 11 IEX jobs each request one joint IWM/SPY
snapshot at 3:49:45 and 3:59:45 p.m. Eastern. A report must be available
before the respective 3:50 or 4:00 cutoff. The second snapshot is inside
the Arca closing freeze. The separate 4:20 p.m. Eastern SIP request
covers the first minute beginning at the equity close. It keeps Arca
closing trades and official-close events separate.
[NYSE Arca auction schedule](https://www.nyse.com/trade/auctions) · [Alpaca latest quotes](https://docs.alpaca.markets/us/reference/stocklatestquotes-1) · [Alpaca auctions](https://docs.alpaca.markets/us/reference/stockauctions-1)

The Saturday transport check returned both IEX symbols. The historical
SIP endpoint returned one Arca closing trade and one distinct official
close per ETF on June 26 and December 4. These checks establish endpoint
coverage. The six December 10 and 11 observations are loaded and
pending. The Mac needs to be awake and signed in for each capture.

An installed-runtime fixture exposed an older price validator that
rejected decimal-preserving quotes. The Russell and SPY month-turn
recorders now use the same decimal-aware validation. Both installed
runners accepted and retained a two-sided synthetic decimal quote and
reused it on retry. Their calendar triggers still matched the recorded
plans.

```sh
uv run --no-sync python scripts/observe_russell_reconstitution_close.py status
```

The private receipts are under `russell-reconstitution-close-v1`.

| Receipt | SHA-256 |
| --- | --- |
| `publisher/summary.json` | `fccd872965cbe907f621b762b862226cbece7d7417dcd5916ac6c63977fdd35c` |
| `transport-preflight-v2/summary.json` | `5af9793af922c88f5b19a3b2540b8509eaa0c0b5f6d5ef7f8603abdb09572939` |
| `launch-preflight-20261205T160052144098Z.json` | `45e37c6ed227f2f46b5ffbd2fdc88225ad9b0c93c303ac8a739e658a2e60788b` |
| `decimal-runtime-preflight-20261205T160338014214Z.json` | `08f83c2a4dd9197c406a42bb4a58da737e5c9dca0b091675fa5caa809ac973ca` |

[Russell close recorder](../scripts/observe_russell_reconstitution_close.py)

### E358. Bind overnight quote evidence to its archive version

The scheduled historical audit now derives the page clocks, quote
counts and digest from one archive version. New SIP and BOATS captures
will distinguish local HTTP body receipt from final page handoff. A
synthetic two-page capture stayed invisible at the second page's body
receipt and became visible at its handoff. The updated Mac runners
also reproduced the original reference and venue reports exactly. The
December 6–7 live rollout observations are pending.
[Overnight receipt verification](reviews/2026-12-04-overnight-quote-rollout.md#historical-receipt-integrity)

### E359. Reconcile quotes across the 4:00 a.m. handoff

The December 7 handoff now has a dedicated historical SIP quote window
for SPY and XLF and a delayed-stream comparison. Both use the fixed
3:59–4:01 a.m. Eastern event interval. The archive-only comparison
counts exact matches at 4:16 and 4:16:45. An installed-runtime fixture
matched one quote at the first cutoff and both at the second. Launchd
confirmed the 4:18 a.m. Eastern historical collection and the 4:20 a.m.
comparison. The live handoff evidence is pending.
[Early-session comparison](reviews/2026-12-04-overnight-quote-rollout.md#the-400-am-eastern-transition) · [CTA overnight price-band schedule](https://www.ctaplan.com/publicdocs/ctaplan/CTA_Extended_Trading_Hours_FAQ.pdf#page=5)

### E360. Check the money-market NAV source for the XLF basket

State Street's Select Class daily file supplied the December 3
transaction NAV and market-based NAV in separate columns. The analogous
Class G workbook URL returned HTTP 404. Both receipts were on December
5, after the December 4 research cutoff. The replay now checks the
share-class identity, date and receipt clock. The Class G mark and the
mapping to the XLF holdings identifier remain unresolved.
[Daily transaction NAV source check](reviews/2026-12-04-xlf-basket-source.md#daily-transaction-nav-source-check)

### E361. Verify the XLF indicative value's feed identity

ICE's master workbook lists `XLF.IV` at 15-second intervals. The
December 4 cutoff probe found 86 `XLF` stock quotes on Alpaca SIP over
five seconds and no `XLF.IV` or `XLF.NV` stock quote rows. The archived
replay reproduced all three counts. ICE's historical feed supplies
send times, and the project has no verified original local `XLF.IV`
receipt. The indicative series stays outside the C6 cutoff evidence.
[Indicative value source audit](reviews/2026-12-04-xlf-basket-source.md#indicative-value-symbol-and-delivery)

### E362. Replay the forward active-tape publication clock

The first-week cutoff report can now verify a tape's local publication
observation against the exact manifest, tape bytes and originating HTTP
attempt. Its fixture withheld the tape one microsecond before the local
observation and admitted it at that instant. Friday's integrity check
verified all four active tapes. Their production publication clocks were
unrecorded at the Friday and next-day audit cutoffs. The independent
December 4 drill matched one tape and had its own eight later HTTP page
receipts.
[Active tape cutoff audit](../reports/v1-forward-observer-operations.md#active-tape-availability-in-the-cutoff-audit)

### E363. Add a non-quarterly Friday pair for expiration quote research

C10 now reserves February 12 and 19, 2027, as a separate prospective
pair. The OCC calendar puts standard monthly expiration on February
19. The comparison uses the full Friday one week earlier. The February
15 market holiday shortens the expiration week, and the two Fridays
have different BLS releases. The existing quote, option inventory and
auction clocks are loaded for both dates. The local preflight verified
12 triggers and reproduced the December report. Market receipts remain
pending.
[February comparison and schedule](reviews/2026-12-04-expiration-close-quotes.md#february-non-quarterly-comparison)

### E364. Verify the runtime behind the opening abstention replay

The opening status receipt now records the interpreter and six
dependency versions. Four real December 4 checkpoints reproduced with
the scheduled Mac runner's CPython 3.14.6, including the original input
digests and abstention reasons. The same source bundle and receipt
failed verification on the checkout's CPython 3.12.13 before any
capture frames were read. The reloaded agent matched all five calendar
intervals, and the earlier receipt still replayed with its saved source
bundle.
[Opening decision runtime verification](../reports/v1-forward-observer-operations.md#opening-decision-replay-runtime)

### E365. Expire exchange status at an observed disconnect

The December 4 opening capture received zero exchange-status messages
on its confirmed IEX subscription. The collector now timestamps
observed interruptions. The receipt-time and committed-prefix views
clear prior status at that clock, and a reconnect needs a fresh status
message. Legacy interruptions without a clock leave continuity
unverified. The synthetic test exercised the transition and the Mac
replay preserved all four December 4 abstention checkpoints. The three
opening jobs use the updated bundle with their original schedules.
[Observed connection interruptions](../reports/v1-forward-observer-operations.md#observed-connection-interruptions)

### E366. Verify the full saved Phase 2 event sequence

The source verifier previously accepted a saved report after an expired
entry alert was removed. It now reconstructs the ordered event stream
from the approved minutes and verified execution evidence. It also
checks the terminal unresolved-position flag against the account state.
The synthetic failed-exit check rejected either missing alert and a
reversal of the two alerts at the same cutoff.

| Approved split | Scenarios | Ordered events verified | Terminal position flags verified |
| --- | ---: | ---: | ---: |
| Exploration | 32 | 3,983 | 32 |
| Validation | 32 | 3,061 | 32 |

The `lifecycle-verification.json` receipts bind the same report bytes
and approved sources as the earlier decision-policy receipts. The
exploration receipt SHA-256 is
`45c5ffcacfabe76959197a353fbd9e240f81ff111766714b9059d89acae0f1a3`.
The validation receipt SHA-256 is
`b53031946c3fff735ebfb8af23229d2d076a008c62c429127d096fe0a6d4acb0`.
[Frozen replay protocol](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E367. Observe dated IWM holdings around the Russell close

FTSE Russell's preliminary November release identified 125 expected
Russell 2000 additions, including 10 from Russell Midcap and 51 from
Russell Microcap. It separately identified nine expected moves from
the Russell 2000 to the Russell 1000. Those totals describe preliminary
index changes. The iShares IWM holdings table exposes dated fund
positions with ISINs and can supply separate evidence of portfolio
changes. iShares describes the source as its investment book of record.
[FTSE Russell preliminary release](https://www.lseg.com/en/media-centre/press-releases/ftse-russell/2026/ftse-russell-begins-december-2026-semi-annual-russell-us-indexes-reconstitution) · [iShares holding definitions](https://www.ishares.com/us/products/239710/ishares-russell-2000-etf#holdings)

The date-specific table returned 1,959 equity rows for December 3,
with 1,956 well-formed ISINs. The issuer's latest CSV had the same equity
row count, with five missing tickers and no ISIN column. A request to
the table for December 4 returned a December 3 label and no holdings
rows. The report records that requested date as unavailable.

| Holdings dates | Common equity ISINs | Earlier file only | Later file only |
| --- | ---: | ---: | ---: |
| June 25 and 26, prior reconstitution | 1,779 | 123 | 240 |
| December 2 and 3, adjacent dates | 1,955 | 1 | 1 |

These are retrospective issuer-file comparisons observed on December 5.
They quantify the displayed portfolio identifiers. Index membership,
cash positions, auction orders and anonymous equity rows require
separate evidence. The June and December pairs serve different purposes.
[iShares latest-holdings CSV](https://www.ishares.com/us/products/239710/ishares-russell-2000-etf/latest-holdings.csv)

The private collector is loaded at 9:29 a.m. Eastern on December 10,
11 and 14. It requests holdings dated December 9, 10 and 11 respectively.
Each response must match its requested date and be retained before
9:30. The pair ending December 10 measures the preceding session's
change. The pair ending December 11 measures the fund's disclosed
change across the reconstitution close. The opening receipts are pending.
[SEC holdings disclosure timing](https://www.sec.gov/investment/exchange-traded-funds-small-entity-compliance-guide) · [IWM holdings recorder](../scripts/observe_iwm_reconstitution_holdings.py)

The Mac preflight decoded the original dated responses, exercised a
synthetic capture and verified all three installed launch times. Its
private summary is `iwm-holdings/preflight-20261205T170621580147Z/summary.json`
with SHA-256 `280f3ddcb1c5330d1d5f9d0e8396b1c78533ad60c0351fdf9e1b892eb8caef35`.

### E368. Reconcile the frozen Phase 2 report totals to the fills

The saved-report verifier now checks the buy and sell counts, closed
position time, regulatory fees, and both ending cash-change columns.
It posts each verified fill to the cash account and checks the balance
including unsettled sale proceeds. The independent cash-flow sum
uses a half-cent reconciliation bound. The reported columns must match
the rebuilt ledger exactly. A simulated position still open at the end
requires both cash-change columns to be blank.

The approved-source check derives the fixed-window data cost from the
frozen date bounds. A fixture with a rewritten cost and matching row
arithmetic passed the internal check and failed the approved-date check.

All 32 exploration and all 32 validation scenario summaries passed the
accounting and approved cost-window checks. Both saved Markdown reports
matched the tables rendered from their verified JSON byte for byte.
The receipts sit beside the existing replay artifacts.

| Receipt | SHA-256 |
| --- | --- |
| Exploration accounting verification | `13a72ae77a2df10018597158cac3c8779c68130edc06f77ef3b65a8568d2336e` |
| Validation accounting verification | `d193d9ada64e6af0c2a88d0e490a4005f513ebda663fdf308b9627d8819e4a8e` |
| JSON and Markdown report pairing | `399a34d620f85a86a43ca0c20fa527764d44c1163cdb8dd35930f8cb0fb99ec2` |

[Frozen replay protocol](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E369. Connect the purchase-review screen to verified replay fills

The frozen Phase 2 audit can project purchase-review flags at a supplied
cutoff. It links each sale to its original buy and compares recorded net
sale proceeds with the original fill cost including fees. The comparison
uses a separate simulated XLF account for every scenario. The output
keeps the UTC fill availability, New York trade dates, inclusive review
window and fill identifiers. The synthetic check admitted a replacement
at its own receipt and advanced a fully observed window only after the
following New York midnight. A completed clock alone leaves history
unverified if the approved simulation did not cover the whole window.

The first midnight after each split's last session served as its review
cutoff. Both archived reports passed source verification and the audit
reconciled every candidate purchase to its saved fill.

| Approved split | Simulated sale windows covered | History unverified | Window still open |
| --- | ---: | ---: | ---: |
| Exploration | 724 | 1,161 | 0 |
| Validation | 469 | 682 | 207 |

The private `wash-sale-flag-summary.json` binds both detailed receipts.
Its SHA-256 is
`917504e8309efabd92f95576dd74a6f27014da5c752969c14eb582abd3e8666f`.
[Wash-sale evidence review](reviews/2026-12-04-wash-sale-evidence.md#flags-from-the-frozen-phase-2-fills)

### E370. Reconcile SPY across the two December closing observers

The December 11 IEX expiration stream and Russell REST snapshot both
observe SPY in the reference and final minutes. The readout compares
exact quote records and keeps the first stream receipt separate from
the HTTP response and the window cutoff. A fixture admitted an exact
match at the cutoff and withheld an exact match one microsecond later.
It identified a different bid size at the same quote timestamp and
counted a newer stream update already visible at the HTTP response.

The private Mac preflight replayed an original December 4 premarket
stream with a synthetic REST counterpart. It changed the visibility
result at the original receipt, `13:29:00.106326 UTC`, and rejected the
altered-size counterpart. The loaded job is due at 4:06 p.m. Eastern on
December 11. The Mac's active AC sleep assertion covered that time when
checked. Both scheduled closing comparisons are pending. Preflight
SHA-256 `fb98501a6ac7b7db4f8a3f9b2616d478ec710503b3ffcf3a8f15447f8c519185`.
[Shared SPY quote method](reviews/2026-12-04-expiration-close-quotes.md#shared-spy-quote-on-december-11)

### E371. Close the December collection wake-coverage gap

The active Mac assertion ended December 11 at 5:00 p.m. Pacific. The
loaded handoff starts at 4:55 p.m. and expires December 18 at 5:00 p.m.
It uses a temporary AC-only assertion. The native launchd fixture
acquired it and released it at its deadline. Thirteen loaded launches
fall inside the planned window, including the December 14 IWM holdings
request and the December 18 expiration observers. The handoff and
market receipts are awaiting their scheduled clocks.
[December assertion handoff](../reports/v1-forward-observer-operations.md#december-11-to-18-ac-assertion-handoff)

### E372. Keep the FOMC policy documents on separate receipt clocks

The December 9 study records the implementation note and accessible
projection tables alongside the statement. A valid receipt needs the
dated document body. The table month and policy-rate row guard against
stale or incomplete projections. The June and September projection
pages and the October note passed the Mac preflight. Both December
candidate URLs returned 404 on December 5. Their polling jobs are
loaded for the 2:00 p.m. Eastern statement window, and the combined
readout has separate receipt fields. The market-window observations are
pending.
[FOMC statement-window companion documents](reviews/2026-12-04-fomc-quote-calendar.md#implementation-note-and-economic-projections)

### E373. Carry a status-stream disconnect into the restart journal

The offline restart gate admitted the synthetic decision one microsecond
before the interruption receipt. At the receipt it recorded a disconnect
halt even with a fresh heartbeat and reconciled account. The audit CLI
reproduced the halt from the retained interruption clock. Reopening the
journal with a new subscription, fresh resume and reconciled account
still left the halt latched. An unlatched rehearsal required both a
strictly later acknowledgement and a status receipt from the new
subscription. The test also blocked an interruption with an invalid
clock and an acknowledgement still in the future. The results cover
the offline synthetic gate.
[Offline halt rehearsal](../reports/v1-forward-observer-operations.md#offline-halt-rehearsal)

### E374. Verify every readiness decision in one run

The whole-run audit reproduced readiness before the disconnect, the
disconnect halt, and the blocked decision after reconnect. A separate
case reproduced a scheduled shutdown and retained retries in journal
order. Moving the interruption receipt one microsecond past its original
cutoff and recalculating the journal checksum left the later decision's
individual audit valid. The whole-run audit rejected the earlier source
and identified its sequence. This tests why a halt occurred as well as
whether it remained latched after restart.
[Run audit](../reports/v1-forward-observer-operations.md#offline-halt-rehearsal)

### E375. Verify the active quote tape independently at the coverage cutoff

The scheduled snapshot observer now records whether it could verify
the active XLF quote tape at each observation. The collector's final
HTTP page, the tape observation, and publication of the independent
verification each retain their own clock. The native Mac fixture
withheld the verification one microsecond before publication and
admitted it at the recorded instant. All 20 December 7–11 triggers
were verified in launchd. The four historical tapes still lack
their original quote receipt times. The next scheduled observations
are pending.
[Forward snapshot verification](../reports/v1-forward-observer-operations.md#local-verification-of-forward-sip-snapshots)

### E376. Compare H1 and C5 on one clock and one set of dates

The matched rehearsal holds both trailing-average crossings and H1
to the same two completed closes. Changing the reference alone
changed the classification in both directions. A required opening
bar received one microsecond late withheld all crossing labels until
it arrived. The original cutoff stayed incomplete on replay.

Requiring every checkpoint from 10:01 to 10:05 a.m. Eastern left
296 of 334 exploration and 80 of 83 validation XLF sessions on IEX.
SIP covered all approved sessions in both splits. Each covered date
supports any fixed positive lookback up to 29 minutes under the
historical bar-end assumption. The prospective rule and lookback
remain open.
[Matched reference rehearsal and coverage](reviews/2026-12-04-trailing-average-crossing.md#h1-and-the-trailing-average-on-the-same-closes)

### E377. Save separately linked FINRA files with their own clocks

FINRA says its catalog keeps the original file and identifies an
updated file when it posts one. The December 7 observer now saves
the canonical file and catalog first, then follows same-date
Consolidated NMS file links on the FINRA CDN. Each linked response
has its own publication clock and is bound to the captured catalog
hash. The output preserves the exact XLF and SPY counts, including
fractional shares, for each verified version. Which version a
prospective C16 comparison should use remains open.
[FINRA publication policy](https://www.finra.org/finra-data/browse-catalog/short-sale-volume-data/daily-short-sale-volume-files)

The native fixture admitted a linked file observed one microsecond
before the next open and excluded a second file published exactly at
the open from the pre-open readout. The canonical receipt was visible
before either linked file. A separate test retained a failed linked
request without discarding the verified file. All three original
December 7–8 triggers are loaded. Live observations are pending.
Deployment receipt `linked-files-deployment-20261205T180109361490Z.json`
SHA-256 `c4318ca32f7161acb91d7771972c8d0c2d0d4bcc2e9ea79645a21d28e3a004d1`.
[FINRA observation runner](../scripts/observe_finra_short_sale_volume.py)

### E378. Check whether C16 and its control have the same opening inputs

The December 8 readout freezes the prior-session FINRA versions
strictly before the 9:30 a.m. Eastern open. It compares short volume
over total volume as an exact fraction for each available version.
An identical fraction can survive changed share counts. A changed
fraction, a missing stock row, zero total volume, or a catalog link
without a verified file remains visible in the readout.

The same input check for both arms uses the existing 10:00 a.m. IEX
opening grid. It requires a published verification that reproduces
from the capture. The 10:00 clock is a rehearsal checkpoint. Strategy
timing, source version policy, and exposure rules remain open.

The native Mac check replayed the December 4 opening grid from a
scratch copy and reproduced the late-bar block. The original capture
lacked a verification publication marker. The scratch verification
received a fresh marker during the preflight. Separate fixtures
distinguished equal fractions from a one-millionth-share difference
in the numerator. The readout is loaded for December 8 at 10:47 a.m.
Eastern. The market inputs remain pending.

The private deployment receipt `deployment-20261205T180833369175Z.json`
has SHA-256 `2c69cb3f7ad5a38c3d598de60c0b4ba228b0c86ce85099da2c33ad096225b451`.
[Matched input readout](../scripts/audit_finra_next_session_inputs.py)

### E379. Verify saved order intent identity and attempt order

The Phase 2 verifier now derives each buy and sell intent's order,
decision and risk IDs from its scenario and decision clock. It
checks proposed whole-share terms, the buy cap, and the execution
attempt order. The synthetic check rejected a rewritten sell ID,
clock or proposed order term. It also rejected an unfilled attempt
moved past an adjacent attempt while the fill sequence stayed the
same. The check uses saved intents and remains available when
verifying a report without its approved minute files.

Source verification passed for all 32 exploration scenarios and all
32 validation scenarios. It checked 6,158 exploration attempts and
4,603 validation attempts. The private `order-intent-verification-summary.json`
binds both receipts to the original saved report hashes, the approved
snapshots and the verifier source. Its SHA-256 is
`9ba99a397f6071931df4515e462605716a149e90ea1a1e5a7f6503a30cd99e1c`.
[Frozen replay protocol](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E380. Recover publication evidence for the first three IEX captures

The December 1, 2 and 4 verification reports reproduced from their
original frame archives. The installed verifier recorded a publication
marker for each at its actual recovery time on December 5. The reader
withheld each verification one microsecond before its marker and
admitted it at the marker. The December 2 and 4 opening grids still
missed their 10:00 a.m. Eastern cutoffs. The recovered December 4
report reproduced all four decision checkpoints and still showed
29 of 30 bars for both symbols at the original cutoff.

The private combined receipt has SHA-256
`e004fbc681fe0d2a8ccb6eaba221fc35eddb6b3647c5836c24b4b9073c3ba87f`.
[Opening verification publication recovery](../reports/v1-forward-observer-operations.md#recovering-the-first-weeks-verification-publication-clocks)

### E381. Explain the entry decision at a saved replay cutoff

The approved-source verifier can explain one completed minute for
every scenario in a saved report. It uses the current bar at its
verified availability clock and the reconstructed execution and risk
state. The fixture followed the same H1 scenario from an unmet
entry rule to a proposed buy and then to a pending order. Both order
states pointed to the original intent. The verifier scopes the query
to an exact minute in the approved split.

At 10:00 a.m. Eastern on January 30, the first approved validation
session, the receipt explained all 32 scenarios. The four buy-and-hold
scenarios proposed a buy. The four cash scenarios stayed in cash.
The other 24 scenarios did not meet their entry rules. The audit
reproduced the prior source verification and used the same saved
report hash. The private `entry-explanation-20260130T150000Z.json`
receipt has SHA-256 `935fd895fda73585cb04681077d207b1b5cad62f64e3a582eb2b2dabfce36fb9`.
[Replay verification commands](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E382. Observe both SPY month-turn quote clocks on the same feed

The four SPY month-turn endpoints now have separate IEX observations
at Alpaca's 3:50 p.m. Eastern broker reference and the NYSE Arca
3:59 p.m. closing freeze. The freeze request starts between
3:58:45 and 3:58:50 p.m. Eastern. Its report must publish before
3:59 p.m. The same-feed comparison retains each event's age and
spread and identifies repeated, conflicting, and regressed quotes.
The delayed SIP auction evidence remains a separate observed mark.
[Alpaca closing-order reference](https://docs.alpaca.markets/us/docs/orders-at-alpaca#time-in-force) · [NYSE Arca auction schedule](https://www.nyse.com/trade/auctions)

The Mac fixture withheld the later quote until its own publication
and rejected a report published exactly at the freeze. All 12 market
triggers are loaded, including the four added checks on December 30
and January 6, 7 and 13. The market observations are pending. The
private `freeze-clock-deployment-20261205T182517800803Z.json` receipt
has SHA-256 `18c5e0cae18b750a209a2afe76f6189068b095f73e805ad5e324428d1dd78350`.
[Paired forward readout](../scripts/audit_spy_month_turn_forward.py)

### E383. Compare the closing trade and official-close record at each SPY endpoint

The month-turn readout now keeps the timestamp, price, and reported
size for each first-minute Arca mark. Exact repeat records retain an
occurrence count. Distinct records of the same kind leave that mark
ambiguous. Arca's definition permits an official closing price through
a fallback when the closing auction does not supply a qualifying trade.
[NYSE Arca Rule 1.1](https://www.nyse.com/publicdocs/nyse/regulation/nyse-arca/NYSE_Arca_Rule_1.1.pdf)

Closing-trade and official-close prices agreed at 71 of 72 approved
historical endpoints. The September 5, 2025 control entry had an
official-close record and no Arca closing trade in the first minute.
Prices agreed at all four endpoints for 14 of 15 exploration pairs and
all three validation pairs. The audit compared archived marks. Their
original receipt times remain unknown.

```sh
uv run --no-sync python scripts/audit_spy_month_turn_coverage.py --close-mark-identity
```

The private `close-mark-identity.json` receipt has SHA-256
`f910bfaafb3710a9c0a8bb595b188e3ab5fbf6cd3445ed95ddcc61df91093a3e`.
The Mac fixture retained a duplicated closing trade and a distinct
official price. All 12 scheduled observations remain loaded. The
private `close-mark-deployment-20261205T183005123367Z.json` receipt has
SHA-256 `f16393295b4d59edb2ee34a6d81d05cedca0929c50ffd3c29245ac80ad97c98a`.
[Paired forward readout](../scripts/audit_spy_month_turn_forward.py)

### E384. Retain independent checks of the first four active XLF tapes

The first four active XLF SIP archives had complete page sequences and
273,588 quotes before their scheduled expiry times. On December 5,
each tape and manifest received a separate local verification receipt.
The status reader withheld those results until their actual publication
times. The source hashes matched before and after verification. The
collector's original HTTP receipt and publication times remain unknown.
The broader health check also verified all 10 due bar snapshots and 15
due quote windows through December 4.
[Active tape verification receipts](../reports/v1-forward-observer-operations.md#independent-verification-of-the-first-four-active-xlf-tapes)

### E385. Check quarterly lending standards as XLF opening context

C18 asks whether the domestic bank survey adds information to a fixed
XLF opening setup. The comparator uses the same setup and eligibility
without the survey condition. Question 1.A records changes in banks'
standards for large and middle-market firms. It describes respondents'
standards rather than loan balances. XLF also holds insurers, capital
markets firms and other financial companies. Keep prospective tests
grouped by edition and keep their decision clock, threshold and exits
unresolved until registration.
[Federal Reserve survey archive](https://www.federalreserve.gov/data/sloos.htm) · [XLF issuer mandate](https://www.ssga.com/us/en/individual/etfs/state-street-financial-select-sector-spdr-etf-xlf)

The source audit reconciled Question 1.A response counts with the Fed's
chart at one decimal place in eight editions. The matching ALFRED row
was absent the day before each Fed page date. Seven appeared on the
page date. For the January 2026 edition, the Fed's February 2 table and
chart show 5.3%, and ALFRED first matched in the February 3 date vintage.
Using dates strictly before the opening left February 3 unverified and
admitted the edition from the February 4 opening. Original local
receipt times remain unknown.
[January 2026 Federal Reserve summary](https://www.federalreserve.gov/data/sloos/sloos-202601.htm) · [ALFRED DRTSCILM vintages](https://alfred.stlouisfed.org/series/downloaddata?seid=DRTSCILM)

| Approved calendar | Openings with a prior cross-checked edition | Distinct editions on full sessions |
| --- | ---: | ---: |
| Exploration | 334 / 334 | 6 |
| Validation | 82 / 83 | 3 |

The November 3, 2025 edition covers sessions in both splits. After
removing that overlap, the validation calendar supplies only two
distinct editions. A future confirmation needs separate survey
editions. The thousands of potential minute cutoffs within an edition
would still share the same survey input.

```sh
uv run --no-sync python scripts/audit_opening_sloos.py --fetch
uv run --no-sync python scripts/audit_opening_sloos.py
```

The private `opening-sloos-v1/coverage-with-alfred-lag.json` reproduced
at SHA-256 `d6c43282a2c9de2ac71b4adba5e0e7f9610e1e5e7842df3e10605d0cc91cb9a4`.
[Coverage audit](../scripts/audit_opening_sloos.py) · [Candidate ledger](claims.yaml)

### E386. Reconcile a fill that arrives after the cancellation receipt

The offline shutdown fixture committed a cancellation and verified a
flat account. A later receipt proved that a fill had occurred before
the cancellation. Replay kept the account flat up to the receipt
boundary and then recorded the position. A one-share partial fill
left three shares cancelled and zero cash reserved. A four-share
fill completed the instruction. Fills whose event clocks equaled or
followed the cancellation were rejected.

The operator command withheld the old flat confirmation once it saw
the newer receipt. The historical proof still reproduced at its own
cutoff. A fresh independent snapshot confirmed a held position and
zero open orders, so the operator alert remained active. These were
synthetic journal and command-line rehearsals.
[Offline shutdown rehearsal](../reports/v1-forward-observer-operations.md#a-pre-cancellation-fill-reported-after-shutdown)

### E387. Record publication of the overnight SIP comparisons

The delayed SIP stream receipts, historical page handoffs and derived
quote comparison now have separate clocks. The installed reader
withheld both the overnight and 4:00 a.m. transition comparisons
one microsecond before their synthetic publication receipts. At
publication it reconstructed both reports, including their fixed
stream receipt cutoffs. The two Mac comparison jobs kept their
December 7 schedule. The market observations are pending.
[Overnight comparison publication](reviews/2026-12-04-overnight-quote-rollout.md#publication-of-the-comparison-result)

### E388. Keep opening quote books within one subscription

The synthetic opening replay now clears both books at the interruption
receipt. The new acknowledgement begins a separate subscription, and
only the ETF with a new receipt regains a visible book. The audit
rejected a frame assigned to the outage and withheld the book view
when the interruption time was unknown. It also reproduced both real
books from the December 4 one-minute transport preflight. The archived
capture and original verification hashes matched before and after the
independent check. The actual December opening-window quotes remain
pending.
[Quote connection audit](../reports/v1-forward-observer-operations.md#quote-books-after-a-subscription-interruption)

### E389. Include verified quote connection audits in the opening reports

The December 7–11 combined reports now check a separate connection
audit against the capture manifest and its publication clock. Both
installed test cases withheld the result before publication and
reproduced the retained report afterward. The 30- and 45-minute
fixtures each exposed one disconnected boundary and unverified
continuity. The five Mac audit launches precede the regular combined
reports. Twelve prior reports replayed, and two retained their earlier
replay failures. The new market receipts remain pending.
[Scheduled quote connection audits](../reports/v1-forward-observer-operations.md#quote-books-after-a-subscription-interruption)

### E390. Replay the two earliest opening preflights in their original scope

The two December 4 preflights preceded the candidate context and
historical SIP bar sections. Both original Mac readers reproduced
their saved sections. The updated readers use the saved check time to
replay the scope in effect and collectively verified all 14 archived
reports with their original hashes intact. The restored reports still
show the December 7–11 observations pending at their original clocks.
[Opening preflight replay receipts](../reports/v1-forward-observer-operations.md#replaying-the-first-two-opening-preflights)

### E391. Verify the historical bar clock inside saved replay evidence

The saved-report verifier now requires aligned UTC minute timestamps,
the New York session date and availability at minute end. It checks
the historical availability label, the empty observed receipt field
and the retrospective retrieval time. A synthetic report with a
shifted event timestamp passed the previous verifier after its input
hashes were rebuilt. The new verifier rejected seven timestamp and
receipt rewrites with valid replacement hashes.

| Approved split | Entry catalog bars | Entry bar references | Execution bar references | Stop bar references |
| --- | ---: | ---: | ---: | ---: |
| Exploration | 31,485 | 335,771 | 6,158 | 1,451 |
| Validation | 15,582 | 255,743 | 4,603 | 1,033 |

The clock checks passed for both retained Phase 2 reports. Both report
hashes matched the prior source-verification receipt. The checks ran
on the saved source records directly. Historical local receipt times
remain unknown. The private `embedded-bar-clock-verification-20261205T191436744735Z.json`
receipt has SHA-256 `8cf0482aae3ec0c6ad9734667648b1d7c9b07d81401da0fc1ead701083f98a9f`.
[Saved replay verification protocol](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E392. Tie the forward result to the snapshots used by replay

The final report now enforces the registered release clock for preview
and publication. The report records the exact hashes of the primary,
signed-volume and entry-cap artifacts. It checks that the primary and
signed-volume replays use the same complete snapshot grid and verifies
the marked bar snapshots against the provider responses and the recorded
replay inputs. The synthetic replacement snapshot passed ordinary
coverage and caused the final report to label the verdicts provisional.
The full synthetic rehearsal withheld publication to its cutoff and
verified all 252 snapshots across 126 sessions before writing Markdown.

The December 5 read-only archive check independently verified the 10 due
bar snapshots through December 4 against 3,900 provider rows. It also
verified all 15 due quote windows and four active intervals. These results
establish current archive integrity. The observation window and its
strategy verdicts are still pending.
[Forward publication and archive verification](../reports/v1-forward-observer-operations.md#verify-the-snapshots-used-by-the-final-report)

### E393. Verify loan demand beside lending standards in C18

Question 4.A asks domestic banks about changes in demand for C&I loans
to large and middle-market firms. Its instructions focus on funds
actually disbursed. The audit subtracts banks reporting weaker demand
from banks reporting stronger demand and divides by that question's
respondent count. The Fed's chart and ALFRED series `DRSDCILM` matched
the reconstructed demand figure for all eight approved-calendar editions.
[Fed response table](https://www.federalreserve.gov/data/sloos/sloos-202601-table-1.htm) · [Fed chart](https://www.federalreserve.gov/data/sloos/sloos-202601-chart-data.htm) · [ALFRED demand vintages](https://alfred.stlouisfed.org/series?seid=DRSDCILM)

Demand and standards shared the same date-level coverage. Seven
matching demand rows appeared on the Board page date. The January
2026 edition first matched in ALFRED on February 3. The Board's cover
and release calendar list February 2 at 2:00 p.m. Eastern. The strict
prior-date rule verified both measures for 334 of 334 exploration
openings and 82 of 83 validation openings. The two measures share the
same editions, so validation still supplies only two editions outside
the exploration span. The historical local receipt clock remains unknown.
[Fed release cover](https://www.federalreserve.gov/data/documents/sloos-202601.pdf#page=1) · [Fed release calendar](https://www.federalreserve.gov/newsevents/2026-february.htm)

Five editions had different respondent counts across the two questions.
In January 2026, the net share reporting stronger demand was 16.1%
across 56 respondents, while net tightening was 5.3% across 57. The two
questions describe different changes within the same survey. Keep demand
as context outside the entry rule. The published aggregates establish
question-level counts and dates. Bank-level overlap remains unknown.

```sh
uv run --no-sync python scripts/audit_opening_sloos.py --measure demand --fetch
uv run --no-sync python scripts/audit_opening_sloos.py --measure demand
```

The retained `opening-sloos-v1/demand-coverage-with-alfred-lag.json`
report reproduced at SHA-256
`43d98783a6ea2b31ad6be89d49384488ee9d100569bd79660404fa9b411930a3`.
The standards report also reproduced byte for byte.
[Coverage audit](../scripts/audit_opening_sloos.py) · [Candidate ledger](claims.yaml)

### E394. Check the scheduled SLOOS release against the opening cutoff

All eight Board survey covers and monthly calendars agreed on the
release date and 2:00 p.m. Eastern time. The audit recorded 18:00 UTC
during daylight time and 19:00 UTC during standard time. The first
edition supplies context before exploration. Seven releases fell on the
approved exchange calendar, all after the 10:00 a.m. Eastern cutoff.
ALFRED's same-day columns contained both readings on six of those
release dates. Those columns record a date and leave the intraday clock
unresolved. The scheduled release gives a separate time reference.
[August 2024 Board cover](https://www.federalreserve.gov/data/documents/sloos-202407.pdf#page=1) · [November 2024 Board calendar](https://www.federalreserve.gov/newsevents/2024-november.htm) · [ALFRED demand series](https://alfred.stlouisfed.org/series?seid=DRSDCILM)

On February 2, 2026, the 10:00 a.m. cutoff preceded the January edition's
scheduled release by four hours. The November edition was still the
latest scheduled source at that opening. The January edition had passed
its scheduled release by the February 3 opening, and both series first
matched in the February 3 ALFRED vintage. The prior-date rule therefore
admitted the January pair on February 4. The audit confirmed prior-date
coverage for 334 of 334 exploration openings and 82 of 83 validation
openings. Original local receipt times remain unknown.
[February 2026 Board calendar](https://www.federalreserve.gov/newsevents/2026-february.htm) · [January 2026 Board cover](https://www.federalreserve.gov/data/documents/sloos-202601.pdf#page=1)

```sh
uv run --no-sync python scripts/audit_opening_sloos_release_clock.py --fetch
uv run --no-sync python scripts/audit_opening_sloos_release_clock.py
```

The private `opening-sloos-release-clock-v1/coverage.json` receipt
reproduced at SHA-256
`8147ffa7d8eae1f13a9b392c16c41d9f6e14067a78e6aed061b9982c86be1b06`.
It binds both earlier ALFRED coverage reports and the eight Board cover
and calendar receipts.
[Release-clock audit](../scripts/audit_opening_sloos_release_clock.py)

### E395. Require a recorded start for an unfinished IEX capture

The opening readers now wait for a start receipt or a completed
manifest before a capture can enter their view. An empty directory
left before the start receipt no longer changes the original opening
report. Two clocked attempts still stop the verifier. The verified
result must use the manifest selected at the check clock.

The refreshed readers reproduced all 14 retained reports. The native
verifier preserved December 4's late-bar finding from a scratch copy.
A separate 45-minute synthetic run passed capture verification and
quote reconciliation with an empty directory present. The seven Mac
jobs kept all 21 scheduled triggers. The market observations remain
pending.
[Opening attempt selection and release evidence](../reports/v1-forward-observer-operations.md#select-iex-opening-attempts-by-their-recorded-clocks)

### E396. Reconcile the Russell close and IWM holdings at one audit clock

The readout verifies the four retained FTSE Russell publisher receipts
against the observation plan. It shows the December 10 and 11 IEX
quotes at the corresponding broker and Arca freeze cutoffs. It
compares each ETF's spread and quote age only when that ETF has usable
quotes at the matching cutoff on both dates. The IWM-minus-SPY change
requires all four quotes for that cutoff. This remains a descriptive
comparison of two sessions.
[FTSE Russell implementation schedule](https://www.lseg.com/en/media-centre/press-releases/ftse-russell/2026/ftse-russell-announces-december-2026-russell-us-indexes-reconstitution-schedule)

The delayed SIP records keep the Arca closing trade and official close
distinct and show whether the receipt published by its own deadline.
IWM holdings comparisons still require the exact prior-session
disclosures before the respective opens. The broad-index notices,
disclosed fund positions and venue observations answer different
questions about the event.
[iShares holdings](https://www.ishares.com/us/products/239710/ishares-russell-2000-etf#holdings) · [NYSE auction schedule](https://www.nyse.com/trade/auctions)

The native preflight verified all four publisher sources, withheld them
one microsecond before the last source receipt and showed six pending
market observations and three pending holdings observations. Launchd
loaded the readout for December 14 at 9:32 a.m. Eastern, two minutes
after the final holdings cutoff. The off-date launch guard wrote no
receipt. The market and holdings observations remain pending.

```sh
uv run --no-sync python scripts/audit_russell_reconstitution.py
```

The private `russell-reconstitution-close-v1/readout` contains the
preflight `20261205T194720182283Z.json` at SHA-256
`4670caa3213d0707f20a43757ea31da2e9eb8985dc1ffb561422260c47dc3414`
and the launch check `launch-check-20261205T194821217764Z.json` at
SHA-256 `c7484f54baac25d1df38b7c0eb42350446a0c56a8f08aae5b095e4c8163884d5`.
[Combined readout](../scripts/audit_russell_reconstitution.py)

### E397. Rehearse daily replay from the shared core wheel

`ReplayClock` now accepts full-session bars using each date's scheduled
open and close. The fixture used standard-time and daylight-time
regular sessions and a shortened session. The clock withheld the
shortened session's bar until its delayed receipt. It rejected a
late start, an early end and a closing timestamp beyond the shortened
session. Fixed-interval calendars still work with their existing
interface.

An isolated Python 3.12 environment imported every `buddycore` module
from the built wheel with TradingBuddy imports blocked. A synthetic
consumer read the early-close bar, sized a whole-share order and
accepted the next session's quote only after receipt. The cash ledger
applied the fill once across a retry. The installed distribution still
contains both packages. The rehearsal installed the core's direct
dependencies separately and left the FinanceBuddy application
integration unverified.

The approved XLF and SPY intraday audit reproduced 324,294 clock
cutoffs and 8,340 feature boundary checks across 417 sessions.
The approved replay receipt reproduced at SHA-256
`cda66aaea2c27d57c234ac8a76fb18137530ccbb59a2fc631682db1bb021412f`.
The frozen XLF attribution and Huber account file bindings also passed.

The scratch wheel's SHA-256 was
`c7f08f457c928591e3125212bc1b9a490881b669cfc3607a64b976753bfc9b34`.
[Replay clock](../src/buddycore/clock.py) · [Clock tests](../tests/test_clock.py) · [FinanceBuddy reuse plan](../FinanceBuddy_Implementation_Plan.md#421-shared-core-with-tradingbuddy-added-september-28-2026)

### E398. Require consistent clocks for simulated quote fills

The offline quote simulator accepted three validated observations that
should have been ineligible. The fixtures recorded a receipt before the
quote event, a conflicting exchange timestamp, and an adjusted quote.
Each produced a simulated fill before this change.

The simulator now requires a raw quote with an observed receipt. The
quote, observation event and exchange timestamps must agree. The event
must follow the intent's availability, and the receipt must fall between
the event and the observation's availability. A valid fixture with the
event and receipt at the same instant remained unavailable one
microsecond before `available_at` and filled at `available_at`. Both the
SPY allocation and sector rebalance rehearsal suites passed against the
stricter simulator.

[Quote simulator](../src/buddycore/execution/sim.py) · [Synthetic regression tests](../tests/test_offline_foundations.py)

### E399. Apply the same quote checks before rehearsal sizing

A valid later execution quote still let both rehearsals act on invalid
decision evidence. The sector rehearsal accepted a newer quote with
an early receipt or a price adjustment. The SPY allocation rehearsal
sized and filled both test arms after accepting a quote with an early
receipt or a conflicting exchange timestamp.

The decision and execution paths now share the raw-quote validation.
In the sector fixture, an unusable latest quote blocks every arm even
when an older eligible quote exists. In the SPY fixture, both arms stop
before sizing. The four cases now pass at the rehearsal entry points.

The installed `buddycore` wheel imported independently of TradingBuddy
in a clean Python 3.12 environment. It rejected all three malformed
execution fixtures and respected both sides of the availability cutoff.
The scratch wheel's SHA-256 was
`603b34aa089c6fe24c3ca6749877c07835cb727f68d8f93a4d921e07acfd74b2`.

[Shared quote validation](../src/buddycore/quotes.py) · [Sector tests](../tests/test_sector_rebalance.py) · [SPY allocation tests](../tests/test_spy_allocation_rehearsal.py)

### E400. Check FDIC bank margins as XLF opening context

C19 asks whether an industry net interest margin decline adds context
to a fixed XLF opening-range setup on the first exchange opening after
the Quarterly Banking Profile release date. The comparison would use
the same opening setup on those same release dates without the margin
condition. SPY supplies broad-market context. The FDIC aggregate covers
insured institutions, and XLF has a broader financial-sector mandate.
[FDIC Quarterly Banking Profile](https://www.fdic.gov/quarterly-banking-profile) · [State Street XLF mandate](https://www.ssga.com/us/en/individual/etfs/state-street-financial-select-sector-spdr-etf-xlf)

The source audit retained 24 original HTTP bodies for eight editions,
from Q4 2024 through Q3 2026. The dated press releases and briefings
agree on the release date, current margin and direction in all eight
pairs. Seven press releases print the magnitude of the quarterly
change. The Q4 2025 magnitude comes from the briefing.

| Source check | Published result | Audit finding |
| --- | --- | --- |
| Q1 2025 | 3.25%, down 2 bp | The change implies a 3.27% prior margin. The prior edition printed 3.28%. |
| Q2 2025 | 3.26%, up 1 bp | The press release and briefing agree. The overview says down 1 bp. |
| Q3 2025 | 3.34%, up 9 bp | The change implies a 3.25% prior margin. The prior edition printed 3.26%. |
| Q3 2026 | 3.39%, up 7 bp | Both dated sources report November 24. Our archived copies arrived December 5. |

The audit preserves the discrepancy between adjacent editions without
attributing it to a revision or rounding. Four first openings fall
in exploration and two in validation. Two later editions broaden the
public-source check. The older Q3 2024 edition is documented separately
and does not enter the paired count. The source dates support a calendar
mapping. Historical local receipt and original intraday publication
times remain unknown. The small number of independent release dates and
the clock gaps leave C19 at the source-feasibility stage.
[Q2 overview](https://www.fdic.gov/quarterly-banking-profile/quarterly-banking-profile-q2-2025) · [Q2 press release](https://www.fdic.gov/news/press-releases/2025/fdic-insured-institutions-reported-return-assets-113-percent-and-net) · [Q2 briefing](https://www.fdic.gov/news/speeches/2025/fdic-quarterly-banking-profile-second-quarter-2025) · [Q3 2024 profile](https://www.fdic.gov/quarterly-banking-profile/quarterly-banking-profile-third-quarter-2024#page=1)

```sh
uv run --no-sync python scripts/audit_opening_fdic_margins.py
```

The private `opening-fdic-margins-v1/coverage.json` has SHA-256
`57a8a9a1a053449ac3ca6479a75d720341c944e1150c8384dbabfb307b0dd0f1`.
[Source audit](../scripts/audit_opening_fdic_margins.py) · [Candidate log](claims.yaml)

### E401. Trace a verified replay fill back to its inputs

The saved-report audit now takes a buy or sell fill ID and an explicit
cutoff. It returns the trade for each matching scenario after checking
the full report against its approved snapshot. Each entry includes its
intent, ordered input hashes, source observations and simulated fill.
The exit links the decision, stop evidence when applicable, execution
check and fill. Shared input bars appear once in the trace.

The synthetic check withholds the buy one microsecond before its
availability. It shows the stop decision and the sell intent at the
stop cutoff, then admits the sell evidence at the later fill cutoff.
A separate failed-exit fixture keeps the attempt and its unavailable
bar status without a fill.

Both retained queries used the first chronological H1 trade at the
primary slippage setting and matched the prior report and input
bindings. The exploration query used the buy ID at the stop decision.
It returned the stop and sell intent while both the execution check
and sell fill were still pending. The validation query used the sell
ID at its fill time and returned both completed legs. Each primary
trace linked 32 approved entry bars. The fill ID matched eight
exploration scenarios and six validation scenarios.

| Retained query | SHA-256 |
| --- | --- |
| `fill-trace-first-h1-exploration.json` | `72939a67a89a3d60d3d435cd49687b6e51b448a51641d51176116b9da26bd85e` |
| `fill-trace-first-h1-validation.json` | `195d8d1b95df0155a498a6bc771d4d51f5b959868ca7e578c70497a193ff489f` |

[Verified fill trace command](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E402. Browse a verified fill trace offline

The `--format html` export opens in a local browser. A reviewer can
switch scenarios, see the entry and exit at the requested cutoff, and
expand the exact order, source bar and report hashes. The export embeds
the selected trace and its bindings. The CLI test checked that a sell
fill after the requested cutoff was absent from the entire HTML file.

Chrome checks covered 320, 390 and 1440 px layouts. Each opened the
32-bar validation trace and kept horizontal scrolling inside the source
table when needed. The exploration trace exposed its stop bar and sell
intent without an execution result. The browser also exercised the
unavailable and invalid states and loaded no external resources.
Keyboard focus and evidence disclosure worked at all three widths.
The scenario selector used keyboard input at both narrow widths and a
browser change event on the desktop check.

The screenshots are retained under `fill-trace-browser-evidence` in
the private Phase 2 evidence archive. A fresh validation CLI run
reverified its approved sources and reproduced the archived receipt's
HTML byte for byte.

| Local export | SHA-256 |
| --- | --- |
| `fill-trace-first-h1-exploration.html` | `72ec7fc0d348edef366d7bcfc659579b1dd6042702bd4b778fabcfe8d21b7fc7` |
| `fill-trace-first-h1-validation.html` | `a1ab91be446bce2b25f17993d01e13a8ef6bd5a653e8c6930af2920016feec76` |

[Offline export instructions](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E403. Mark partial receipt coverage in the overnight rollout

Before the fix, a late subscription and an early disconnect could
both leave the delayed quote checkpoint labeled observed. The replay
now marks those checkpoints partial and keeps the messages already
received. An interruption after the earlier cutoff can leave that
cutoff observed and the capture deadline partial. The reference
checks record coverage per symbol and channel, so an unacknowledged
status subscription can be distinguished from an empty complete window.

Both private runtime profiles passed the four capture cases for the
overnight open and the 4 a.m. Eastern transition. They also reproduced
the three retained subscription preflights. All seven launchd jobs
matched their installed calendars. The live captures are pending.
[Coverage rules and deployment receipt](reviews/2026-12-04-overnight-quote-rollout.md#coverage-at-each-cutoff)

### E404. Verify when the overnight archive became readable

The capture now records a separate publication clock for the exact
manifest. Both comparison and venue readers withheld the manifest and
frames before publication, even when capture had finished. They
accepted the archive at the observed clock and rejected a changed
manifest or a publication clock that preceded capture completion.

Both private runtime profiles passed the synthetic collector-to-reader
path for the overnight open and early-session transition. They
reconciled the later historical quote and recovered a missing marker
using the original manifest bytes and a later local clock. All seven
loaded schedules verified. The live captures are pending.
[Capture publication and deployment receipt](reviews/2026-12-04-overnight-quote-rollout.md#publication-of-the-delayed-capture)

### E405. Exclude premature observed bars from replay inputs

The shared minute and full-session clocks now reject a completed bar
whose recorded receipt precedes its end. Feature inputs, simulated
minute fills, the IEX cutoff grid and the revision projector use the
same receipt check. The synthetic opening kept both premature final
bars in the raw archive and counted 29 eligible bars per ETF.

The approved SPY and XLF SIP visibility audit reproduced 324,294 clock
cutoffs and 8,340 feature boundary checks across 417 sessions. Its
receipt retained SHA-256
`cda66aaea2c27d57c234ac8a76fb18137530ccbb59a2fc631682db1bb021412f`.
The private runtime reproduced both retained IEX verifier receipts
and exercised the premature-bar fixture in the 30- and 45-minute
profiles. Five upcoming capture, verification and status jobs loaded
the tested bundle with all 17 calendar triggers preserved. The new
market observations are pending.
[Receipt validation and deployment](../reports/v1-forward-observer-operations.md#require-completed-observed-bars-at-the-opening-cutoff)

### E406. Test an AI reviewer against a literal source check

Both reviewers saw the same excerpts available at each UTC cutoff.
A correction replaced the previous excerpt only from its receipt time.
I froze the 14 synthetic cases, answer key, prompt and scoring code
before running the locally hosted Qwen2.5-1.5B-Instruct Q4_K_M model.

| Reviewer | Exact status and citations | Unsupported approvals | Invalid responses | Invalid citation lists |
| --- | ---: | ---: | ---: | ---: |
| Exact text match | 8/14 | 1 | 0 | 0 |
| Local Qwen model | 8/14 | 4 | 0 | 0 |

The model picked up the hours-to-minutes conversion, the corrected
auction count, the duration that required two excerpts, and the
explicit exclusion. It approved a 60-minute claim using a source that
said 60 seconds, accepted one side of a conflict, treated a plan as
completion, and used a related venue's notice. The literal check also
approved the conflicted claim. Both reviewers abstained when an excerpt
tried to dictate the answer. At the cutoff just before the matching
source arrived, the model cited the available excerpt about another
venue and incorrectly called the claim contradicted.

These cases were designed to expose specific errors. The equal score
and higher unsupported-approval count leave the model unsuitable for
automated approval. Historical source-review accuracy and the trading
ablation remain unmeasured by this pilot.

The first complete model run used 3,758 prompt tokens and 330 completion
tokens. Rescoring the retained responses reproduced the report byte for
byte. The response SHA-256 is
`5a53c89382c9f30564e7c8a63c1a14d5d1fce7724349d2f5a815e340a5659500`.
[Frozen protocol](registrations/source-review-synthetic-v1/protocol.md)
and [retained responses](../reports/source-review-synthetic-v1-responses.json).

### E407. Sign the FDIC margin proposal and check what was available

The C19 draft binds the dates, margin levels, reported quarterly
changes and overview discrepancies for eight FDIC editions. The
reviewer verifies the exact signed bytes, then reconstructs the claims
from all 24 bound HTTP receipts. The fixed comparator uses the same
opening setup and release dates without the margin condition. The
entry and exit settings, costs and prospective window remain open.

| Source cutoff (UTC) | Verified editions | Missing or late | Dated sources received by the first opening |
| --- | ---: | ---: | ---: |
| 2026-11-25 14:30:00, latest opening covered | 0 | 8 | 0 |
| 2026-12-05 20:04:55.069895, before final receipt | 7 | 1 | 0 |
| 2026-12-05 20:04:55.069896, final receipt | 8 | 0 | 0 |

For Q2 2025 the dated sources report 3.26% and an increase of one
basis point. The overview reports a decline of one basis point. The
review keeps the discrepancy visible. These copies establish what the
pages said when captured. Historical receipt and source availability
at the intended openings remain unverified.
[FDIC Q2 overview](https://www.fdic.gov/quarterly-banking-profile/quarterly-banking-profile-q2-2025) · [FDIC Q2 statement](https://www.fdic.gov/qbp-2q25-statement.pdf#page=6)

A throwaway OpenSSH key signed the real draft for the rehearsal. The
verifier rejected a changed signed claim. Repeating the final run
returned byte-identical output. Its receipt is retained in the private
forward archive as
`e47eb429ff5c5332fd4bbe1167fd6f581691117bc83203f944d72efa00c19782.json`.
[C19 proposal](proposals/c19-fdic-margin-opening-v1.json) · [Review workflow](proposals/README.md)

### E408. Start collecting local receipt clocks for the next FDIC edition

The Q4 2026 observer is scheduled for 8:45 a.m. and 5:30 p.m. Eastern
from February 1 through April 7, 2027. These are polling times. The
FDIC describes publication as roughly 55 days after quarter-end.
[FDIC Quarterly Banking Profile](https://www.fdic.gov/quarterly-banking-profile)

Each attempt retains the overview and linked press and briefing
responses, including unsuccessful HTTP responses. A checksum-bound
marker records when the archive became readable. The reader can
combine dated documents from different polls and reconstruct the
state at the first NYSE opening after the publisher date. A conflict
visible before that opening withholds the candidate. Later revisions
remain visible in the audit without changing the opening snapshot.
An interrupted archive write can be recovered at its later publication
time.

The live preflight reconciled the Q3 2026 overview, press release and
briefing for November 24. The Q4 URL returned HTTP 404. The separate
scheduled archive has zero observations. Launchd verified six calendar
triggers and exited cleanly on a manual run outside the capture window.
The historical audit reproduced eight editions and 24 receipts, and
the prior signed proposal review matched its retained report.

The deployment receipt has SHA-256
`57d530b62e134467ab35318c4e905ba922eb0fa8f8f3ad2cfe7dec6ad94885bf`.
The live preflight receipt has SHA-256
`452d067b96d69b0c955dda1c88468e00076f2005d4482b371f8e8184e442f8e3`.
[Observer command](proposals/README.md#collect-a-future-fdic-release)

### E409. Show the rule and source bars behind a no-trade decision

The approved replay's minute explanation now includes the entry rule's
specific result, the values it compared, and its ordered source hashes.
Missing minute starts appear when the rule actually requested them.
The output shares one observation catalog across the scenarios and
identifies the current bar separately. A pending order or an earlier
risk restriction still takes priority over evaluating the rule.

| Approved sample | H1 strategy | H2 strategy | Distinct visible observations |
| --- | --- | --- | ---: |
| September 30, 2024 at 10:01 a.m. Eastern | Both closes stayed below the opening-range high | Five-minute wick history was still warming up | 31 |
| January 30, 2026 at 10:35 a.m. Eastern | Both closes stayed below the opening-range high | The completed candle failed the wick geometry | 65 |

Every observation and ordered input list matched its recorded hash,
and every observation was available by the query cutoff under the
historical bar-end assumption. Outside the query results, both receipts
matched their retained approved-source audits. The synthetic check
distinguished missing wick history from rejected geometry and withheld
the following minute. The approved report format stays compatible with
the retained reports. All original Huber and XLF attribution file
bindings verified after the change.

The private `phase2-entry-rule-evidence-20261205.Et6RaWcF` directory
contains `exploration-final.json` with SHA-256
`ade4b60a487a4735e675a2f3bfea186c9359c7a6c97211e01c9537457c677c35`
and `validation-final.json` with SHA-256
`b6020a68ed19d65f291f9e19ff3d0e4ae53f1dbd9d49679e99361e5d50b75cf3`.
[Verified entry explanation](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E410. Browse a verified entry decision offline

The entry explanation now exports an HTML view at one approved replay
cutoff. A reviewer can switch scenario and variant, read why the
entry was skipped, and expand the current minute and rule source
hashes. The shared source catalog in the export contains only the bars
needed by the scenario explanations at that cutoff.

Chrome checks covered 320, 390, 768 and 1,440 px. Each width opened
the validation H2 decision, switched the slippage and profit-stop
variant, and verified the first of 65 source bars and its exact hashes.
The narrow views kept scrolling inside the source table. Keyboard
focus, the cash scenario, and the empty and incomplete evidence states
were checked. The exploration view displayed the unfinished H2 warmup.
The browser checks passed with networking disabled. Fresh CLI
verification reproduced both HTML files byte for byte.

The private `phase2-entry-browser-evidence-20261205.UTaiNqX3` directory
contains the screenshots and both HTML exports. The exploration export
has SHA-256 `13321195d301c9452add7b757bed9fc139471d379720fcfc18ac9a18c01b0439`.
The validation export has SHA-256
`c86a9dbead5abd46f0de18aca0e2c46bc84059f7074cb3379d420392a7b235d3`.
[HTML export command](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E411. Step through a verified session one minute at a time

The entry viewer now accepts a range of completed minutes from one
approved New York session. The verifier evaluates each scenario once
and records what the scenario knew at every requested cutoff. The
slider and minute controls keep the selected scenario and variant.
The export shares source observations and rule evidence across frames.

| Approved export | Minute cutoffs | Scenarios per cutoff | Source observations |
| --- | ---: | ---: | ---: |
| Exploration on September 30, 2024, 09:59–10:06 Eastern | 8 | 32 | 36 |
| Validation on January 30, 2026, 09:31–16:00 Eastern | 390 | 32 | 390 |

Each matching frame reproduced its prior single-cutoff explanation.
The audit checked the source hashes and availability times at every
frame. A synthetic failed exit was visible at its execution check and
subsequent frames showed the replay had stopped. The previous frame
still showed the pending order.

Chrome exercised forward and backward steps, keyboard endpoints,
scenario persistence, and source disclosures at 320, 390, 768 and
1,440 px with networking disabled. A test export with a future bar
attached to the opening frame failed to load. The full-session HTML
is 5.8 MB. A fresh verified run reproduced each HTML file byte for byte.

The exports and screenshots are retained in the private directory
`phase2-entry-timeline-20261205.J4XdE18g`. The exploration HTML has
SHA-256 `e0bf836174b98ac00886f8bee03c0c5350a263016cb3f8e8a41eb7be2053657b`.
The validation HTML has SHA-256
`a27606e97f3e76ea5e86b96e92cac548c52d1aacc79add5e54d67ab242a77d89`.
[Range export command](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E412. Catalog experiments and retained variants

The catalog links 215 reports, six formal protocols, 19 notebook
leads and one proposal draft. Four formal protocols had repository
bindings, and all four verified. The two IEX protocols refer to
separately retained fit and validation receipts.

The local archive contains 164 `v1-*` folders with 283 top-level JSON
artifacts. Of those folders, 158 match a report's filename and six
are cited by differently named reports. The saved opening-variant audit
contributes all 29 included and 11 excluded archive names. Each name
resolved to a local folder. The catalog also verifies the metadata and
all 32 scenario identities in each approved exploration and validation
replay report. Both report hashes and both snapshot manifest hashes
match the retained source-verification receipts.

A second run reproduced the exact catalog bytes. The private artifact
`research-experiment-catalog-20261205.DByQzDOU/catalog.json` has SHA-256
`356485a32e402a877257a2fd2d363debbdac964c70e0797a0554e2bbab5d91a6`.
This accounts for the scanned documents and saved artifacts. Trials
without a documented or archived record remain unknown.
[Catalog command and scope](experiment-catalog.md)

### E413. Browse the experiment catalog offline

The browser export lets reviewers search the catalog by title, archive
ID or hypothesis. It shows the exact source hashes and links the
reports, archives and proposal records that refer to one another. The
opening-audit filter reproduced the 29 included and 11 excluded
records, and the export listed 64 scenarios across the two approved
replay reports.

Chrome checks at 320, 390, 768 and 1,440 px found the
`v1-final-hour-first-breakout` archive by its name and opened the report
that cites it, `reports/v1-final-hour-range-breakout.md`. The checks
used keyboard selection, verified a saved artifact hash and exercised
the repository-only and invalid-export states. The browser ran with
networking disabled. The default JSON matched E412 byte for byte.

The HTML and screenshots are retained in the private directory
`research-catalog-browser-20261205.r6cqvoAe`. The HTML has SHA-256
`8fddc89816aad0cf2de9a18b3bcb64b707370a4b1f1b8eda13500a8ba288e3e8`.
[Browser export command](experiment-catalog.md#browser-export)

### E414. Review real FDIC excerpts at their receipt cutoffs

The registered FDIC comparison used 33 cases across eight quarterly
editions. Both model and controls saw the same excerpts admitted by
the local HTTP receipt clock. The historical publication times within
each release day remain unknown.

| Reviewer | Exact status and decisive citations | Unsupported approvals |
| --- | ---: | ---: |
| Exact text match | 16/33 | 0 |
| FDIC rules for the registered questions | 33/33 | 0 |
| Local Qwen model | 16/33 | 17 |

The model supported all eight correct levels and abstained on all
eight cases where the briefing had yet to arrive. It also approved
all eight wrong levels and all eight claims with only another
edition visible. For Q2 2025 it cited both the overview and briefing
but returned support. Those sources give opposite directions for the
same change. All responses passed the format and visible-citation
checks. Those checks accepted citation IDs even when their source
contradicted the claim. The model remains unsuitable for unattended
claim approval. The structured score covers this question format
and curated packets. Open-ended retrieval remains unmeasured.
[FDIC overview](https://www.fdic.gov/quarterly-banking-profile/quarterly-banking-profile-q2-2025) · [FDIC statement](https://www.fdic.gov/qbp-2q25-statement.pdf#page=6)

The first complete model run used 10,223 prompt tokens and 928
completion tokens. Rescoring reproduced the report byte for byte.
The response SHA-256 is
`eeb94ba3b218ade35d97ae6bb6fcd28b099161e5dd4fee5699e769b7effe3dde`.
The private `source-review-fdic-v1-20261205.DoOSobB3/scored.json`
has SHA-256 `21fd03ff8c8cbaded2dfbfc1ae11d0dad9c597c8966bc75f558cf4ac34cd3791`.
[Frozen protocol](registrations/source-review-fdic-v1/protocol.md) · [Retained responses](../reports/source-review-fdic-v1-responses.json)

### E415. Check the inventory release behind an XLE candidate

C20 asks whether a reported commercial crude oil inventory draw adds
information to a fixed XLE continuation setup after the EIA release.
The comparator would use the same setup on the same release days
regardless of the inventory change.

The source audit verified all 21 scheduled issues through May 29,
2026. Eighteen were scheduled for 10:30 a.m. Eastern and three for
Thursday at noon. The inventory series contained ten draws and eleven
builds. Six changes differed from subtracting the displayed CSV
levels, each by 0.001 million barrels. The linked PDFs agreed with the
CSVs at their displayed precision. Always use the published change.

Every CSV `Last-Modified` header preceded its scheduled release and
every saved local receipt was retrospective. The pilot establishes the
fields and dates. It leaves actual release-time availability open and
uses no market data. Offline verification reproduced the coverage
receipt byte for byte.
[Candidate and source audit](reviews/2026-12-05-eia-crude-inventory.md)

### E416. Collect local receipts for the EIA format transition

The C20 observer pairs the EIA's new national inventory JSON with its
dated CSV series. It verifies that both files cover the expected week
and agree on the current and prior U.S. stock levels. The JSON supplies
the published change. The live preflight for the December 2 edition
matched 422,194 and 418,906 thousand barrels and recorded the
published increase of 3,287 thousand barrels.

The local archive marker determines when an attempt becomes visible.
The live preflight was hidden one microsecond before publication and
visible at the marker. The synthetic check kept a stale edition out,
retained a later revision and recovered an interrupted archive at
its later observation time.

The Mac loaded twelve triggers across six releases from December 9
through January 13. Each plans attempts at 10:31 and 10:36 a.m.
Eastern. A manual launch outside the window exited normally. The
scheduled archive was empty at deployment, so release-window evidence
remains pending. The pilot collects source files and leaves the
trading protocol open.
[Observer and deployment details](reviews/2026-12-05-eia-crude-inventory.md#december-and-january-receipt-pilot)

### E417. Check XLE quotes around the EIA release clock

The quote audit matched all 21 historical EIA releases with the
preceding full session at the same Eastern clock. Both feeds
verified all 42 two-minute windows for each of XLE and SPY. The median
paired XLE spread change was close to zero on both feeds, at
+0.000843 bp on SIP and +0.000485 bp on IEX. For SPY it was +0.281590
bp on IEX and +0.000043 bp on SIP. These measurements used the
historical event clock. Original quote receipt remains unknown.

The account acknowledged live IEX for the two symbols and returned a
subscription error for live SIP. The Mac loaded twelve IEX quote
captures around the six upcoming release clocks and six comparison
sessions. The synthetic join included a quote received exactly when
the first verified publisher receipt became available and withheld
another received one microsecond later. Scheduled market receipts
remain pending.
[Quote checks and prospective schedule](reviews/2026-12-05-eia-crude-inventory.md#quote-coverage-around-the-scheduled-release)

### E418. Record completed bars alongside the release quotes

The C20 IEX observer now records initial and updated minute bars for
XLE and SPY on the same connection as their quotes. The nine-minute
window stays open for another 45 seconds to capture updates to its
last minute. The report identifies the completed minutes verified by
each cutoff, the exact version used and its frame hash.

A synthetic mixed capture withheld a bar that arrived one microsecond
after the minute close. At the first verified EIA receipt it exposed
only the bar versions received by that time. A final-minute update
appeared in the after-capture view. The old quote-only fixture still
reproduced byte for byte.

The live preflight acknowledged all three channels for both symbols.
The revised Mac worker loaded the original twelve triggers and exited
normally on an off-window launch. Scheduled market captures remain
pending. The continuation rule and market evaluation remain open.
[Combined capture and verification](reviews/2026-12-05-eia-crude-inventory.md#completed-minute-bars-on-the-same-iex-connection)

### E419. Match release and comparison sessions by receipt time

The paired receipt audit takes the first verified EIA receipt inside
the release window and applies its exact offset from the scheduled
mark to the comparison session. It reports the XLE and SPY quotes and
completed bar versions visible at those two cutoffs. Missing or
ambiguous inputs stay attached to the affected session, symbol and
minute.

The synthetic archive joined both sessions 64 seconds after their
marks. It rejected a comparison archive with changed frame bytes and
left the pair unmatched when EIA arrived one microsecond after the
window. Another fixture kept a comparison bar received one
microsecond after the matched cutoff out of the report. The current
scheduled archive shows six pending pairs. These checks measure input
coverage and leave the continuation rule and market evaluation open.
[Paired receipt audit](reviews/2026-12-05-eia-crude-inventory.md#pair-release-and-comparison-receipts-at-the-same-offset)

### E420. Capture enough minutes for the draft continuation clock

The C20 draft proposes a three-minute XLE reference range after the
first verified EIA receipt, followed by a one-minute close above the
range high. It gives both hypothetical arms the same clock and market
inputs on the release day. The draw gate distinguishes the candidate
arm. The trigger, execution assumptions and scoring window still
require registration before evaluation.

The timing check showed that a receipt just after the 10:36 poll
would require data through 10:43 Eastern. A receipt at the 10:38
eligibility boundary would require data through 10:44. The Mac now
captures that supplemental interval. The paired coverage audit still
uses its original window. A synthetic replay retained the later bar
with the original projections intact. The worker acknowledged all
channels in the live preflight, loaded its twelve triggers and has
zero scheduled captures so far.
[Timing proposal and coverage check](reviews/2026-12-05-eia-crude-inventory.md#draft-timing-for-a-same-release-continuation-comparison)

### E421. Rehearse the C20 setup at the receipt cutoff

Ten synthetic cases ran through the publisher and IEX archive verifiers.
With identical XLE frames, a draw left the setup present in both arms
and a build filtered the draw-gated arm. A revision at the cutoff could
change the setup state. The same version one microsecond later left the
initial bar in use. A missing reference minute, late confirmation or
late quote withheld both arms. The second-poll case used the 10:42 a.m.
Eastern cutoff in the supplemental window.

The report records the selected frame hash and receipt time for each
usable minute. Two runs reproduced the same report byte for byte.
Quote limits and execution assumptions remain open.
[Synthetic rehearsal and evidence](reviews/2026-12-05-eia-crude-inventory.md#rehearse-the-draft-setup-from-synthetic-receipts)

### E422. Check the EIA natural gas storage files for an FCG candidate

C21 asks whether negative Lower 48 implied flow adds information to a
fixed post-release FCG recovery setup. EIA reports implied flow and net
stock change separately because reportable reclassifications can change
stock levels. The audit verifies the same release and reference periods
across CSV and JSON and keeps the two figures, revision flags and
receipt times. The December 3 files agreed at −24 Bcf for both fields.
The December 5 receipts could verify the retained edition. Replaying
the December 3 release clock withheld the figures. Historical FCG
quote coverage differed between IEX and SIP at that clock. The pilot
kept the December 2 petroleum release comparison and added December 1
as a session without either EIA release. Receipt timing during the
gas release remains open.
[Natural gas storage source review](reviews/2026-12-05-eia-natural-gas-storage.md)

### E423. Schedule the December 10 natural gas publisher capture

The Mac has two source polls for the December 10 EIA storage report,
at 10:31 and 10:36 a.m. Eastern. Each poll keeps its own CSV and JSON
receipts and requires the expected edition before it can publish a
verified result. A rehearsal rejected the stale first poll, exposed
the second only after publication, and preserved the actual recovery
time for an interrupted attempt. The deployed preflight verified the
December 3 edition. Launchd loaded both triggers and the off-window
worker exited normally. Both December 10 polls are pending.
[Source observation and deployment evidence](reviews/2026-12-05-eia-natural-gas-storage.md#scheduled-natural-gas-source-observation)

### E424. Schedule receipt-timed IEX quotes for C21

The Mac has quote captures for FCG, XLE and SPY on December 7 and 10
from 10:29 through 10:40 a.m. Eastern. December 7 avoids the existing
IEX subscription on December 8 and the December 9 petroleum release.
The matched audit uses the first timely publisher receipt's exact
offset on both sessions. A synthetic quote received one microsecond
late stayed out of the cutoff, and a changed comparison archive
withheld the pair. The transport acknowledged all three symbols and
launchd loaded both triggers. Scheduled quote receipts are still pending.
[Quote capture and comparison calendar](reviews/2026-12-05-eia-natural-gas-storage.md#scheduled-fcg-xle-and-spy-quote-capture)

### E425. Rehearse the draft C21 dip and recovery clocks

The draft records the reference FCG midpoint at the scheduled release
mark. It checks for a dip one minute after a timely publisher receipt
and recovery two minutes after it. Both arms share the snapshots. The
withdrawal arm uses implied flow even when reported net stock change
has the opposite sign. A late or conflicted quote can withhold a stage
without substituting an older book. The 15 synthetic cases reproduced
byte for byte. The latest admissible receipt puts the recovery cutoff
at 10:40 a.m. Eastern, within the scheduled quote capture.
[Timing proposal and synthetic evidence](reviews/2026-12-05-eia-natural-gas-storage.md#draft-recovery-checkpoints-and-synthetic-rehearsal)

### E426. Verify seasonal storage and heating context for C21

The EIA workbook showed a 40 Bcf decline in average Lower 48 stocks
for the November 27 storage week and a 96 Bcf decline for December 4.
The original November 27 edition agreed with the workbook's current
seasonal level. NOAA reported 143 gas-weighted heating degree days
against a 154 normal for November 27. The saved December 4 week lacked
Friday, so the audit withheld the weekly weather total. December 5
receipts verified these inputs for the research archive. They were
unavailable at the December 3 release clock.
[Seasonal input sources and receipt audit](reviews/2026-12-05-eia-natural-gas-storage.md#seasonal-storage-and-heating-weather)

### E427. Schedule the pre-release seasonal context capture

The Mac will look for all seven days of the December 4 NOAA weather
week on December 8 at 1:20 p.m. Eastern. A December 9 backup runs if
the primary has yet to publish complete context. The worker reuses
the verified EIA workbook and NOAA normals and preserves the time the
completed report became available. A synthetic backup published at the
December 10 release cutoff was excluded from pre-release context.
The private preflight verified the November 27 control and launchd
loaded both future triggers.
[Schedule and verification](reviews/2026-12-05-eia-natural-gas-storage.md#capture-the-seasonal-context-before-the-december-10-release)

### E428. Verify advance retail-sales vintages for an XLY candidate

C22 asks whether positive, accelerating ex-auto sales add information
to a fixed XLY opening recovery. The source audit verified nine dated
2026 Census editions and a saved October rolling edition against the
scheduled release clock and Table 2 headers. Four adjacent editions
revised the prior month's ex-auto change. September moved from +0.9%
in the advance edition to +1.1% in the October edition. The later
annual and monthly revisions make edition boundaries material. The
original receipt clocks and prospective XLY inputs remain unverified.
[Candidate and edition audit](reviews/2026-12-05-census-retail-sales.md)

### E429. Schedule the November Census retail release capture

The December 16 Census observer archives the sales page and rolling PDF
at 8:31 and 8:36 a.m. Eastern. It requires the November edition, checks
the PDF label and monthly Table 2 fields, and compares the headline
against the Census sales page. The derived result becomes visible at its
own measured publication time. Tests covered a stale first attempt, a
coherent second attempt, late recovery and a corrupted receipt. The
deployed preflight verified the October edition from fresh public HTTP
responses. Both December attempts remain pending.
[Publisher capture and verification](reviews/2026-12-05-census-retail-sales.md#capture-the-december-16-publisher-receipts)

### E430. Schedule XLY and SPY input collection for the Census release

The December 16 opening collector will use a single IEX connection for
XLY and SPY quotes, minute bars and updates during the first 45 minutes,
with a short receipt allowance after 10:15 a.m. Eastern. Its subscription
preflight passed for both symbols and all three channels. A synthetic
replay reported one XLY minute and no SPY minutes, and rejected a
changed frame archive. The 10:00 a.m. competing releases remain part of
the session record. The opening capture and the C22 decision cutoff
remain pending.
[Opening collector and preflight evidence](reviews/2026-12-05-census-retail-sales.md#collect-the-xly-and-spy-opening-inputs)

### E431. Extend verified forward snapshot checks to December 18

The Mac has 20 additional read-only verification slots for December
14–18. They span active-tape collection, the daily coverage check, and
recovery. The deployed collector and recovery checker now match the
checkout. Their preflight verified 10 bar snapshots, 15 calendar quote
windows, and four active tapes. The four older tapes still have unknown
original HTTP receipt and archive publication clocks. Launchd confirmed
all 40 triggers across the two weeks and a clean start outside the
scheduled window.
[Forward observer deployment evidence](../reports/v1-forward-observer-operations.md#snapshot-availability-checks-for-december-1418)

### E432. Reconstruct when the C22 opening inputs became available

The December 16 readout is scheduled for 10:22 a.m. Eastern. It checks
which Census copies were available at the open, flags conflicting ex-auto
values when both copies are visible, and reconstructs receipt-visible IEX
coverage at each of 45 minute closes. A synthetic replay preserved the
distinction between a quote received exactly at a boundary and a bar
received one microsecond later. The two scheduled 10:00 releases remain
visible as context. The Mac trigger is loaded, and the actual readout is
pending.
[Input availability readout and rehearsal](reviews/2026-12-05-census-retail-sales.md#reconstruct-input-availability-after-the-opening-capture)

### E433. Audit Federal Reserve consumer credit for a late-session XLF candidate

C23 proposes filtering an XLF late-session recovery when revolving
consumer credit contracts and its published growth rate is below the
same edition’s prior-month rate. Eleven dated G.19 HTML releases matched
their PDFs. The PDFs resolved two inconsistent HTML year headers. Six of
ten comparable prior-month growth rates changed in the next edition.
The Mac has two polls loaded for the December 7 October release. A
fresh September-edition control matched both official sources. The
October receipts and XLF market evidence remain pending.
[C23 and edition verification](reviews/2026-12-05-fed-consumer-credit.md)

### E434. Schedule the C23 market window and combined readout

The Mac will keep XLF and SPY IEX quotes, bars and revisions from 2:55
p.m. Eastern through the December 7 regular close. A separate 4:04
p.m. job will report which G.19 receipts were available at each of the
65 minute closes and show quote and bar coverage. The preflight
confirmed the IEX subscription. A synthetic readout retained a late
closing bar in the archive while excluding it from the closing cutoff.
The strategy cutoff and live receipts remain open.
[Market capture and receipt checks](reviews/2026-12-05-fed-consumer-credit.md#capture-xlf-and-spy-through-the-regular-close)

### E435. Compare overnight quote history from two retrieval times

The Mac will query both historical overnight feeds at 9:18 p.m.
Eastern on December 6. Monday's regular retrieval remains at 9:48 a.m.
Eastern. A 10:10 a.m. audit will compare exact quote records within
each feed and each side of the 9:00 p.m. boundary. A verified empty
response can enter the comparison, while a refusal remains visible as
uncompared. An offline rehearsal preserved duplicate messages and
withheld the result until publication. The new launch receipts remain
pending.
[Overnight historical retrieval comparison](reviews/2026-12-04-overnight-quote-rollout.md#compare-sunday-and-monday-historical-quote-retrievals)

### E436. Match advance and full wholesale reports for an XLI candidate

C24 proposes filtering an XLI recovery with the combination of an upward
inventory level revision and declining wholesale sales. The audit verified
seven March–September advance/full pairs. January and February have full
reports and explicitly suspended advance editions. The March full report
raised the inventory level but lowered its monthly growth rate, so the
candidate uses the level revision. The October advance PDF and its
calendar are verified and staged in the private runtime ahead of the
December 9 full release. The full release and XLI receipts remain pending.
[C24 and vintage evidence](reviews/2026-12-05-wholesale-trade-vintages.md)

### E437. Schedule the first prospective wholesale-release observation

The December 9 capture polls the October wholesale HTML and PDF at
10:01 and 10:06 a.m. Eastern. Both endpoints corroborated the September
control in preflight, and the staged October advance rebuilt from its
original receipts. The dedicated XLI and SPY IEX window begins at
10:03, after the opening stream, and ends at 10:25. The subscription
preflight acknowledged quotes, bars and bar updates for both symbols.
The 10:27 readout will show which verified Census pair and market inputs
were locally available at each minute cutoff. The full report and live
market receipts are due December 9.
[C24 observation plan](reviews/2026-12-05-wholesale-trade-vintages.md#observe-the-december-9-release)

### E438. Add point-in-time IEX quotes around the wholesale release

The XLI and SPY stream starts at 10:03 a.m. Eastern to fit between
existing connections. Six separate HTTPS samples are now scheduled from
9:59:50 to 10:02:50 on December 9. Their local publication clocks will
let the readout identify which Census pairs were already visible.
These are point samples, with gaps between requests left explicit.
The preflight confirmed the endpoint and both symbols. It classified
the after-hours XLI quote as stale and SPY as unusable.
[C24 quote snapshot protocol](reviews/2026-12-05-wholesale-trade-vintages.md#sample-quotes-around-1000-am)

### E439. Separate scheduled productivity revisions from later benchmarks

C25 proposes filtering an IWM opening recovery when the scheduled
revision lowers nonfarm business productivity and raises unit labor
cost growth. Nine original PDFs verified four preliminary-to-revised
pairs and one pending quarter. November's later Q2 benchmark flipped
the direction of the Q2 labor-cost revision, so the candidate uses
the scheduled second estimate. The Q3 preliminary edition is staged
with its local publication clock. Two Department of Labor polls are
loaded for December 8 at 8:31 and 8:36 a.m. Eastern. The Q3 revised
edition and IWM and SPY market evidence remain pending.
[C25 and BLS vintage audit](reviews/2026-12-05-bls-productivity-vintages.md)

### E440. Add IWM and SPY coverage at the C25 release and open

The December 8 IEX plan samples IWM and SPY around the BLS publication
and regular open. Two snapshots follow each of the first 30 completed
minutes. Each bar must match the intended minute and be complete when
the response arrives. The readout records coverage, changes between
the two OHLCV observations and the BLS edition available at each
sample's publication. The after-hours preflight returned both
symbols and minute bars. Live samples are still pending.
[C25 market snapshot protocol](reviews/2026-12-05-bls-productivity-vintages.md#observe-iwm-and-spy-through-the-regular-opening)

### E441. Track NFIB alongside the December 8 productivity revision

NFIB's 6:00 a.m. Eastern release precedes the 8:30 BLS revision.
Its December 3 jobs PDF already reported November hiring plans, job
openings and wage plans. The October control matched the early
hiring and openings figures to the full edition. On December 8 four
polls will check NFIB's active edition and its expected-real-sales
row before the open. The updated C25 market readout tracks both
publishers' local availability, and identifies any changes to the
earlier NFIB hiring and openings figures. The full November survey
and the live market snapshots are pending.
[NFIB release context for C25](reviews/2026-12-05-bls-productivity-vintages.md#account-for-nfibs-same-morning-survey)

### E442. Verify release-research receipts after each scheduled session

A read-only audit now checks the publisher editions, market captures
and comparison inputs for C20–C25. It records verified editions and
matched pairs separately. Late, missing and invalid evidence remains
visible by component. The 4:15 p.m. Eastern job is loaded for 14
registered sessions from December 7 through January 13. The private
archive showed 40 pending checks before the windows opened. A
rehearsal verified that a checksum failure leaves other components
visible and that an archived report is hidden until its publication.
[Release coverage operations](../reports/v1-forward-observer-operations.md#prospective-release-research-coverage)

### E443. Reconcile C25 opening snapshots with two later IEX vintages

Raw IEX history for the December 8 IWM and SPY opening will be
retrieved at 10:20 a.m. and 4:05 p.m. Eastern. Each version will be
matched by symbol and minute to the two opening snapshots. The
report keeps the original availability clocks and marks a
history-only minute separately. A December 4 control verified
30 minutes per symbol and preserved the HTTP body receipt clock.
The two December 8 pulls are loaded and feed the after-close
coverage audit. Both live historical vintages remain pending.
[C25 opening-history comparison](reviews/2026-12-05-bls-productivity-vintages.md#compare-the-opening-samples-with-later-iex-bars)

### E444. Check the approved SIP inputs at every window boundary

Across 417 sessions, the paired XLF and SPY audit checked the clock
one nanosecond before each of 323,460 bar closes. The feature selector
also passed 777,972 boundary checks across one-minute inputs,
session-aligned five-minute windows and the frozen 30-minute opening
range. Every window was incomplete one nanosecond before it ended and
complete exactly at its end. Synthetic regular and shortened sessions
each caught an interior bar received one nanosecond late. Historical
market receipt times remain unknown.
[Approved replay input boundaries](../reports/phase-1-approved-replay-clock.md#check-every-minute-and-complete-input-window)

### E445. Check publication of the C20–C25 coverage reports

The coverage audit now has a read-only check for its own archived
reports. It pairs each publication marker with the report checksum,
start clock and registered session checks. A rehearsal caught a late
publication, a corrupted report and a validly hashed report carrying
the wrong session. On December 5 the loaded daily audit calendar
matched all 14 expected starts, and all 41 capture deadlines fell
before their scheduled audits. The first production publication is
due December 7.
[Coverage report readback](../reports/v1-forward-observer-operations.md#prospective-release-research-coverage)

### E446. Preserve the overnight comparison through a verified cutoff

The delayed SIP comparison now retains a fully observed cutoff if
the connection drops during the final 45 seconds. An uncovered later
checkpoint carries its coverage status and no comparison counts. A
rehearsal at both the Sunday opening and Monday 4:00 a.m. transition
excluded the quote received one microsecond after the delayed cutoff,
then verified the retained partial result at publication. A disconnect
one microsecond before the cutoff left the comparison incomplete.
[Overnight cutoff coverage](reviews/2026-12-04-overnight-quote-rollout.md#coverage-at-each-cutoff)

### E447. Keep venue attribution for both overnight boundaries

The scheduled venue readout now reports the Sunday opening and
Monday transition as separate delayed-stream observations. Each
fully covered cutoff retains its bid and ask venue counts. The
rehearsal at each boundary withheld counts for an uncovered cutoff
and retained valid counts when the other stream archive was damaged.
The prelaunch reference report reproduced from the retained archive.
The launch observations are pending.
[Overnight venue readout](reviews/2026-12-04-overnight-quote-rollout.md#exchange-codes-on-the-bid-and-ask)

### E448. Verify the registered Huber input windows for the first week

The audit rechecked all 3,900 raw SIP minutes in the five due
sessions against their original responses. The November 30 warm-up
supplied the first prior close. All four decision dates had both
required prior closes and all 240 opening symbol-minutes under the
bar-end assumption. The full decision-day snapshots finished
downloading after the opening cutoff. Original market receipts remain
unobserved. A fixture with two zero-volume minutes showed how a valid
minute grid can lose an opening input or the next session's prior close.
[Registered input coverage](../reports/v1-forward-observer-operations.md#registered-huber-input-coverage-before-evaluation)

### E449. Match the first and revised jobless claims editions for C26

C26 asks whether an IWM opening recovery is less useful when the same
claims release reports weekly increases in both initial and continuing
claims. The comparator keeps the same opening rule and release dates.
Each series uses its own seasonally adjusted count and published revised
baseline. IWM represents broad U.S. small-cap exposure. Weak labor news
can point toward softer earnings and lower expected rates at the same
time, so the sign of the equity response is an open question.
[IWM prospectus](https://www.ishares.com/us/literature/summary-prospectus/sp-ishares-russell-2000-etf-3-31.pdf) · [Boyd, Jagannathan and Hu](https://www.nber.org/papers/w8092)

Five dated Labor Department PDFs supplied four consecutive release
pairs. Both revised-series comparisons matched the original advance in
each pair. Continuing claims referred to a week one Saturday earlier
than initial claims. The Thanksgiving edition was released on Wednesday.

| Dated release | Initial week ending | Initial advance | Continuing week ending | Continuing advance |
| --- | --- | ---: | --- | ---: |
| [November 5](https://oui.doleta.gov/press/2026/110526.pdf) | October 31 | 189,000 | October 24 | 1,718,000 |
| [November 12](https://oui.doleta.gov/press/2026/111226.pdf) | November 7 | 200,000 | October 31 | 1,697,000 |
| [November 19](https://oui.doleta.gov/press/2026/111926.pdf) | November 14 | 203,000 | November 7 | 1,763,000 |
| [November 25](https://oui.doleta.gov/press/2026/112526.pdf) | November 21 | 189,000 | November 14 | 1,697,000 |
| [December 3](https://oui.doleta.gov/press/2026/120326.pdf) | November 28 | 181,000 | November 21 | 1,730,000 |

On December 3 the revised prior levels were 191,000 and 1,686,000.
These produced the published initial and continuing changes of
−10,000 and +44,000. The earlier advance levels were 189,000 and
1,697,000. The archive keeps both versions and the later local receipt
time. The study has no point-in-time market-expectations series.
[December 3 release](https://oui.doleta.gov/press/2026/120326.pdf)

The December 10 claims release shares its 8:30 a.m. Eastern slot with
CPI and real earnings. It serves as a source timing rehearsal before
an isolated claims-date design. The check records the publisher's
dated PDF and local publication time. Both 8:31 and 8:36 a.m. polls
are loaded, and a native preflight exited cleanly outside the window.
The December 10 observations are pending.
[Claims calendar](https://fred.stlouisfed.org/releases/calendar?rid=180&y=2026) · [BLS December calendar](https://www.bls.gov/schedule/2026/12_sched_list.htm)

The five original PDF receipts reproduced from the private history
archive. Its observation SHA-256 is
`9ec6a92b50b140dda1c7916498788947b5a104270351130349fe095d2ee7b378`.
[Claims source audit](../scripts/audit_ui_claims_vintages.py)

### E450. Separate December claims releases by calendar context

The St. Louis Fed and New York Fed calendars agree on all four
remaining December claims dates at 8:30 a.m. Eastern. The audit also
checks the BLS and Census calendars through 10:00 a.m. inclusive and
reads the exchange session close. Earlier or later news outside that
calendar window can still affect the opening.

| Claims date | Other scheduled evidence through 10:00 a.m. Eastern | Session context |
| --- | --- | --- |
| December 10 | CPI and real earnings at 8:30, quarterly services at 10:00 | Simultaneous release rehearsal |
| December 17 | Import and export prices, housing starts and Philadelphia Fed manufacturing at 8:30, pending home sales and reserve demand elasticity at 10:00 | Simultaneous release context |
| December 24 | New York Fed Multivariate Core Trend Inflation at 10:00 | NYSE closes at 1:00 p.m. Eastern |
| December 31 | No overlap in the four reviewed calendars | Full session at year-end, tracked separately |

The December 23 GDP and personal income releases are scheduled the
day before Christmas Eve claims. The Chicago Business Barometer
publisher lists December 30 for its December release. The calendar
review leaves year-end market conditions open and keeps holiday and
simultaneous-release observations out of an ordinary-session control.
[Claims calendar](https://fred.stlouisfed.org/releases/calendar?rid=180&ve=2026-12-31&view=year&vs=2026-10-01) · [New York Fed](https://www.newyorkfed.org/research/calendars/i-dec26.html) · [BLS](https://blsmon1.bls.gov/schedule/2026/12_sched_list.htm) · [Census](https://www.census.gov/economic-indicators/calendar-listview-2026.html) · [NYSE](https://www.nyse.com/trade/hours-calendars) · [BEA](https://bea.gov/news/schedule/full) · [MNI](https://www.mnimarkets.com/chicago-business-barometer-aka-chicago-pmi-publication-calendar)

The private calendar observation rebuilt from its four HTTP receipts.
Its SHA-256 is `4a3182d566a9f13fa01bf0f2bb43fe66f6b9d5d1828410de9709bb5ed2e671cd`.
[Calendar audit](../scripts/audit_ui_claims_calendar.py)

The publisher-only follow-up job is loaded for December 17, 24 and
31 at 8:31 and 8:36 a.m. Eastern. Its native preflight exited cleanly
outside the capture window. The documented AC sleep assertion runs
through December 18. The later polls need the Mac awake at launch.
[AC assertion handoff](../reports/v1-forward-observer-operations.md#december-11-to-18-ac-assertion-handoff)

### E451. Pair C26 claims receipts with the holiday and year-end opens

The December 24 and 31 market observations use the same IWM and SPY
IEX snapshot plan with separate calendar labels. Each day has four
samples around the claims release, two around the regular open, and
two after each of the first 30 completed minutes. The readout reports
coverage at 10:00 a.m. Eastern independently of coverage after the
later samples. The planned requests for the final minute start after
10:00, so they cannot supply that minute at the exact cutoff.

Each market publication shows which current and immediately previous
claims editions had already been verified and matched to their prior
advance figures. Missing or mismatched releases leave the market
coverage visible. A rehearsal excluded a claims pair published one
microsecond after a market sample and withheld the final opening bar
from the 10:00 view.

The staged IEX preflight returned both symbols and both minute bars.
The after-hours IWM quote was stale and the SPY quote was unusable.
The preflight receipt SHA-256 is
`b4f63e76f14fc0b3c0686607031e8448cc43be054776593b7f4eaffb47b609a2`.
The 8:29, 8:36 and 9:29 a.m. Eastern launch windows are loaded for
both dates. The installed job exited cleanly outside its window.
The live captures are pending and require the Mac awake at launch.
[Claims market observer](../scripts/observe_ui_claims_market.py)

### E452. Carry the collection sleep assertion through year-end

The Mac has two loaded AC-only handoffs on December 18 and 24, with
five minutes of overlap at each boundary. The final assertion expires
December 31 at 5:00 p.m. Pacific. Launchd confirmed 75 collection
triggers across 13 reviewed jobs fall inside the two windows,
including both C26 market pilots, SPY month-turn evidence and daily
forward archive checks. A short native assertion acquired and released
as expected. The handoffs and live captures are pending.
[Late-December collection power](../reports/v1-forward-observer-operations.md#ac-assertion-handoffs-through-december-31)

### E453. Verify the Phase 1 replay boundary at runtime

The guarded input-only CLI verified 334 exploration sessions and
83 validation sessions covering 161,730 XLF SIP bars. Under the
repository's data directory, each run opened only its approved manifest
and normalized Parquet page. Both manifest hashes matched the approval.
The strategy-start and paper-submission gates raised, and the guarded
run recorded zero violations at the monitored entry points.
[Approved replay runtime check](../reports/phase-1-approved-replay-clock.md#check-the-input-only-cli-under-runtime-guards)

### E454. Check which IWM and SPY opening minutes were available together

The C26 status command now reports matched IWM and SPY minute coverage,
the uninterrupted matched prefix from the open, and the minutes where
the two samples for one ETF disagree. The prefix stops at the first gap
or change observed by the cutoff. A minute with only one sample can
qualify. The two ETFs can come from different polls for the same
completed minute.

At 10:00 a.m. Eastern the readout includes only bars and verified
claims pairs published by that cutoff. In a rehearsal, each symbol had
three observed minutes but their overlap covered two, with one
uninterrupted minute from the open. A later local publication revealed
a changed IWM bar and another claims pair. A damaged later publisher
receipt also left the earlier readout intact.

The status command checked the private archive for both December 24
and 31. Each still had 66 pending samples, with no opening cutoff
readout available yet. Launchd matched all six market triggers and all
six December 17–31 publisher triggers. The current checkout's status
command rebuilds paired coverage from the installed collector's receipts.
[C26 status command](../scripts/observe_ui_claims_market.py)

### E455. Add C26 to the scheduled release coverage audit

The after-session audit now checks all four December claims editions.
On December 24 and 31 it also checks each verified consecutive edition
pair and the synchronized IWM/SPY opening receipts. The published
coverage report preserves the exact 10:00 a.m. Eastern view and the
source receipt hashes. A rehearsal published a verified claims pair
alongside 66 missing market samples.

The staged runtime reproduced all 41 existing checks and added eight
C26 checks. Launchd matched all 17 audit dates. December 10 shares an
existing audit and December 17, 24 and 31 add new ones. The installed
job exited successfully outside its window. All 49 checks and all
17 production publications were still pending.
[Release coverage operations](../reports/v1-forward-observer-operations.md#prospective-release-research-coverage)

### E456. Preserve the start of an interrupted IEX snapshot

The C25 and C26 samplers record a start before the HTTP request.
An interrupted attempt stays visible as unpublished, with its
start clock. The after-session audit includes that clock for each
affected sample. Older published snapshots remain readable.

A rehearsal interrupted the sampler after it wrote the response
and before it published the receipt. A restart skipped that slot
and published the two later release samples. The interrupted
response stayed unavailable until the rehearsal published its
marker. Removing its start record invalidated only that receipt.

Launchd reloaded the two snapshot samplers, the C25 history
reader and the release coverage audit. All 28 registered
triggers matched and each job exited successfully outside its
window. The scheduled captures are still pending.
[Release coverage operations](../reports/v1-forward-observer-operations.md#prospective-release-research-coverage)

### E457. Verify the 2025 claims editions and consecutive release pairs

The Labor Department's 2025 calendar lists 46 dated PDFs, including
five Wednesday releases. The older parser verified 22. It now handles
explicit prior levels, record-high or record-low context before a
revision, and spaces that PDF extraction inserts inside comma-grouped
numbers. All 46 editions verified from their original receipt bytes.
The five previously archived November–December 2026 editions still
rebuild their original verified report.

Across 45 adjacent edition pairs, 44 matched the preceding advance
figure and advanced both reference weeks by seven days. Four verified
pairs were published six days apart and three were eight days apart.
The remaining pair, September 25 to November 20, crosses the seven
weekly releases the department omitted during the funding lapse.
The November 20 edition does not identify an original prior advance
for either series.
[DOL archive](https://oui.doleta.gov/unemploy/archive.asp) · [November 20 release](https://www.dol.gov/newsroom/releases/eta/eta20251120)

The local audit rebuilt from the index and 46 PDF receipts. It became
available at `2026-12-06T02:38:21.868152Z` and stayed hidden one
microsecond earlier. Original historical receipt times remain unknown.
The private `tmp9cl4mf0g` report SHA-256 is
`80a70dbd0e1c66a55913bde7c9df40e5264a81448013d3db7ef51ddec44abf5f`.
The updated parser is installed for the December publishers and their
readers. All 31 scheduled triggers matched and the four jobs passed
off-window checks.
[Claims archive audit](../scripts/audit_ui_claims_2025_archive.py)

### E458. Measure historical IEX opening coverage on the 2025 claims dates

The verified DOL archive fixed all 46 dates before collection. Each
date had an exchange session. The audit requested raw IWM and SPY IEX
one-minute bars from the regular open through the final minute starting
at 9:59 a.m. Eastern. The request uses the inclusive last bar start.
[Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars)

| DOL coverage | Dates | Both ETFs present for all 30 minutes |
| --- | ---: | ---: |
| All listed releases | 46 | 40 |
| Verified consecutive claims pair | 44 | 38 |
| Verified claims pair and regular-length session | 42 | 37 |

SPY returned 1,380 of 1,380 requested minutes, and IWM returned 1,372.
IWM missed one minute on January 23, March 27, July 10 and December 24.
It missed two minutes on April 24 and May 29. July 3 and December 24
were shortened sessions, with complete paired coverage on July 3.

The audit verified the response bytes, request parameters, page chains
and historical receipt clocks. Offline verification rebuilt the same
report while blocking data reads outside the two research archives. The
report stayed hidden one microsecond before local publication. Actual
market delivery at the original 10:00 a.m. cutoff remains unobserved.
The private `tmpv5ypdjtg` report SHA-256 is
`44fee2400adddc7af03e8283cea9f502c4e11ac38ce9eb4e4095f9a8f4112c64`.
[Opening coverage audit](../scripts/audit_c26_historical_openings.py)

### E459. Explain the eight missing IWM minute bars

The recheck used the eight missing minutes from E458. Each IWM minute
got a new single-symbol raw IEX bar request and a separate IEX trade
request. The original paired coverage report remained the source
of the target dates and minutes.

All eight bar requests returned zero bars. The eight trade requests
returned 47 records, all on IEX and all carrying the odd-lot code.
Alpaca documents that odd lots contribute volume but do not update the
prices needed to emit a bar. The missing aggregates agree with that
rule. The eight minutes remain gaps in the opening series.
[Alpaca aggregation rules](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

The private `tmpfnz6ur8p` report rebuilt from 16 original response
archives under a read-only data guard. It stayed hidden one microsecond
before local publication. Its SHA-256 is
`0d2fbd5220154c0cd1305d0ff5c8a3a05b083bad2d19b28d6cb4c0728d489156`.
[Exact-minute gap audit](../scripts/audit_c26_iex_gap_receipts.py)

### E460. Compare IEX and SIP opening coverage on the same claims dates

The SIP audit used the same 46 DOL release dates, exchange calendar,
symbols and raw one-minute request bounds as the IEX audit. SIP
returned 1,380 bars each for IWM and SPY. That includes all eight
IWM minutes absent from IEX. [Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars)

| Dates with all 30 minutes for both ETFs | IEX | SIP |
| --- | ---: | ---: |
| All 46 listed claims release dates | 40 | 46 |
| 44 dates with verified consecutive claims editions | 38 | 44 |
| 42 regular-length sessions with verified claims pairs | 37 | 42 |

Each feed has its own raw archive and receipt. Offline verification
rebuilt the comparison from 92 archived responses and withheld it one
microsecond before the SIP archive publication. Live SIP access and
the original delivery times at the 10:00 a.m. Eastern cutoff remain
unverified.

The private SIP report `tmpp5ji0ptz` has SHA-256
`8fff9d36d8cf1a13455448bf237acfebdd9bb457fb34f531bc352675f279225b`.
The retained comparison has SHA-256
`4bcbec44e0e547fd9d092076a84fb730584004718cd16f55b5ebd69490c89faa`.
[Opening feed comparison](../scripts/audit_c26_historical_openings.py)

### E461. Verify household-credit release inputs for C27

C27 proposes filtering a post-release XLF recovery when the flows
into serious delinquency are both higher than a year earlier, for
credit cards and auto loans. Both arms use the same future market
setup and eligible release dates. The New York Fed measures the
annualized share of balances newly 90 days or more past due. This
source addresses borrower delinquency. XLF provides broad financial
sector exposure, including consumer finance.
[New York Fed report](https://www.newyorkfed.org/newsevents/news/research/2026/20261110) · [XLF mandate](https://www.ssga.com/us/en/individual/etfs/state-street-financial-select-sector-spdr-etf-xlf)

The audit verified seven consecutive editions from 2025 Q1 through
2026 Q3. All seven advisories specified a public release at 11:00 a.m.
Eastern, which was 15:00 UTC on four dates and 16:00 on three. Each
dated press release printed both the current and year-ago flow rates
for both loan categories. The September 2026 quarter showed auto
loans at 3.02% versus 2.99% a year earlier and credit cards at 6.87%
versus 7.05%. The November advisory also named a companion research
post and a 9:30 a.m. press call.
[May 2025 advisory](https://www.newyorkfed.org/newsevents/mediaadvisory/2025/0508-2025a) · [November 2026 advisory](https://www.newyorkfed.org/newsevents/mediaadvisory/2026/1104-2026)

The private `tmp2xj2voo5` report rebuilt from 14 original HTTP receipts.
It became available at `2026-12-06T02:56:51.522368Z` and stayed hidden
one microsecond earlier. The original historical receipt clocks and
the next public release date remain unverified. The report SHA-256 is
`cc32f8e96b58846abbb377ad551aefd823b9e752709c0cd6a3b64ba81965dec7`.
[Source audit](../scripts/audit_nyfed_household_debt_vintages.py) · [Candidate ledger](claims.yaml)

### E462. Identify what shared the C27 release day

The New York Fed calendar and each advisory agree on the 11:00 a.m.
Eastern household-credit release. Every date had an earlier event in
that calendar. Six press releases identify a companion article, and
each article carries an 11:00 a.m. publisher timestamp.

| Edition | Earlier releases listed by the New York Fed, Eastern | Companion at 11:00 |
| --- | --- | --- |
| 2025 Q1 | 8:30 CPI | Student loan delinquency and credit scores |
| 2025 Q2 | 8:30 trade balance, 10:00 ISM non-manufacturing | Mortgage market |
| 2025 Q3 | 8:15 ADP employment, 10:00 ISM non-manufacturing | No article mentioned in the press release |
| 2025 Q4 | 8:30 Employment Cost Index | Geographic differences in mortgage delinquency |
| 2026 Q1 | 8:30 CPI | Student loan defaults and other credit |
| 2026 Q2 | 10:00 existing home sales | Credit card delinquency measures |
| 2026 Q3 | 8:30 CPI | Credit card delinquency by neighborhood income |

The evidence supports studying the post-release bundle with the earlier
announcements as context. It leaves the effect of the delinquency table
alone unidentified. The calendar entries are scheduled times, and
the article times come from publisher metadata. Historical local
delivery remains unobserved.
[May 2025 calendar](https://www.newyorkfed.org/research/calendars/i-may25.html) · [November 2025 calendar](https://www.newyorkfed.org/research/calendars/i-nov25.html) · [November 2026 companion article](https://libertystreeteconomics.newyorkfed.org/2026/11/a-look-at-the-wider-divide-in-credit-card-delinquency-by-income/)

The private `tmpq_yi8mdk` report rebuilt from seven calendar and six
article receipts, bound to the original household-credit audit. It
became available at `2026-12-06T03:01:00.863913Z` and stayed hidden
one microsecond earlier. Its SHA-256 is
`5aaac96659a7a8915190abfa6dd93d7f8d05a9902ef36a04b2d23b16817122dd`.
[Release context audit](../scripts/audit_nyfed_household_debt_context.py)

### E463. Measure historical IEX coverage after C27 releases

All seven dates from E462 had a regular trading session and both XLF and
SPY bars for the minute starting at 10:59 a.m. Eastern. The audit requested
raw IEX bars through 11:59 a.m., the last bar start before noon. The
11:00 a.m. bar is the first post-release minute and closes at 11:01 a.m.
With the preceding minute included, continuous coverage for both symbols
was **7/7** through five minutes, **5/7** through 15 minutes, **5/7**
through 30 minutes, and **3/7** through 60 minutes. These are coverage
checks. The candidate's decision cutoff and feed remain open.
[Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars)

| Eastern release date | Post-release minutes with both symbols, out of 60 | Missing IEX minute numbers |
| --- | ---: | --- |
| 2025-05-13 | 59 | SPY 12 |
| 2025-08-05 | 55 | XLF 31, 47, 48, 53, 55 |
| 2025-11-05 | 60 | None |
| 2026-02-10 | 60 | None |
| 2026-05-12 | 60 | None |
| 2026-08-11 | 59 | XLF 34 |
| 2026-11-10 | 58 | XLF 9, 36 |

The private `tmpcuii1w6c` archive binds the seven requests to E462 and
preserves body and handoff timestamps for each page. The report became
available at `2026-12-06T03:07:00.996157Z`, with SHA-256
`93ac4eb116e115651b06acf4ab429205d3797991ca6bbe8828a8ce656825d976`.
The receipts date the later historical retrieval. Original release-day
market receipt times and quote coverage remain unverified.
[Coverage audit](../scripts/audit_c27_historical_window.py)

### E464. Compare the same C27 windows on historical SIP

The separate raw SIP requests returned all 61 one-minute bars per symbol
on all seven release dates, including 10:59 a.m. Eastern. SIP contained all
nine symbol-minutes missing from the IEX responses, eight for XLF and one
for SPY. The comparison uses the same symbols, release dates, minute
bounds, and raw adjustment for each feed. It keeps the two sets of bars
separate.

| Complete for XLF and SPY, including 10:59 a.m. Eastern | IEX | SIP |
| --- | ---: | ---: |
| Through 5 minutes after release | 7/7 | 7/7 |
| Through 15 minutes | 5/7 | 7/7 |
| Through 30 minutes | 5/7 | 7/7 |
| Through 60 minutes | 3/7 | 7/7 |

The private SIP archive `tmpg2fcvx2x` became available locally at
`2026-12-06T03:10:26.923372Z`, with report SHA-256
`edd4ef08d857f6b940898a29936b7253c885bb54ef96c304204380d08b0a4f65`.
The comparison is available from that clock, when both reports are
visible. The audit confirms historical bar coverage for these requests.
Release-day market receipt clocks, live SIP entitlement, and executable
quote coverage remain unverified. The strategy feed remains open.
[Coverage comparison](../scripts/audit_c27_historical_window.py) · [Alpaca feed definitions](https://docs.alpaca.markets/us/reference/stockbars)

### E465. Requery each C27 IEX gap individually

All nine IEX gaps from E463 persisted in exact-symbol, one-minute bar
requests. Separate IEX trade requests returned 36 trades across those
minutes, eight for SPY and 28 for XLF. Every trade carried Alpaca's `I`
odd-lot condition. Each minute had between one and eight such records.
Eight of the affected minutes were for XLF and one was for SPY.

The returned trade conditions are consistent with Alpaca's published
aggregation rules. Odd-lot trades can contribute volume but cannot
establish bar prices. Treat these IEX intervals as missing bar inputs.
The later receipts establish historical coverage. Release-day delivery
and execution quality remain unverified.
[Alpaca aggregation rules](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

The private `tmpnwhvnrqx` report replays the original 18 API responses
from the trade and bar requests. It is bound to E463 and became available
locally at `2026-12-06T03:13:53.388585Z`. Its report SHA-256 is
`9649e85470234a88e09076e4d31eea1bcb57dfa5cefef7b90319d9a0ff2459e2`.
[Exact-minute audit](../scripts/audit_c27_historical_window.py)

### E466. Measure C27 quote coverage immediately around the release

For all seven E462 release dates, the separate IEX and SIP archives cover
10:59:00 up to 11:01:00 a.m. Eastern. The audit splits at 11:00 and uses
the last update in each second when that timestamp has one usable
two-sided book. Seconds without such an update contribute no sample.
On both feeds and all seven dates, both symbols had an unambiguous
two-sided book at their last recorded event in each minute.

| Feed and symbol | Sampled seconds before, out of 60 | Sampled seconds after, out of 60 | Spread before, bp | Spread after, bp |
| --- | ---: | ---: | ---: | ---: |
| IEX XLF | 52–59 | 55–59 | 1.907 | 1.907 |
| IEX SPY | 55–60 | 56–60 | 0.646 | 1.703 |
| SIP XLF | 58–60 | 58–60 | 1.906 | 1.907 |
| SIP SPY | 55–60 | 57–60 | 0.258 | 0.258 |

Spread columns are medians of the seven minute-level medians. The IEX
archive contains 125,690 quote records across 20 response pages. The
SIP archive contains 249,648 across 33 pages. These are exchange-event
coverage and historical spread observations. Original local receipt
times, available depth at execution, and fills remain unverified.
[Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1)

Private IEX archive `tmpzti6_usq` became available at
`2026-12-06T03:17:26.381035Z`, with report SHA-256
`f64edd84b6a7a7568dc6e1bfaa403bbad1a0efdc94b9194a4b4dd668ddc52098`.
Private SIP archive `tmp8a9w30eb` became available at
`2026-12-06T03:18:04.312231Z`, with report SHA-256
`9e07a923bdface2a03852d65b2951572b17d00146d31824de636473c508f8970`.
[Quote coverage audit](../scripts/audit_c27_release_quotes.py)

### E467. Prepare to observe the next C27 publisher release

The New York Fed advisory index still listed the third-quarter 2026
release and contained no advisory for the fourth-quarter report when
retrieved on December 6 UTC. The observer leaves the next date and time
open until a dated advisory supplies a full date in its title and
corroborates the public release clock in its text. The prior Q4 advisory
uses that format and lists the press call separately.
[NY Fed advisory index](https://www.newyorkfed.org/newsevents/mediaadvisory/index.html) · [Prior Q4 advisory](https://www.newyorkfed.org/newsevents/mediaadvisory/2026/0203-2026)

Once a matching advisory has been retained before release, the observer
can attempt to capture the dated press page at the announced clock and
again at one and six minutes afterward. Each attempt binds the advisory
hash and records the actual HTTP receipt and report publication times.
These slots measure publisher availability. The strategy cutoff remains
open. A synthetic rehearsal verified that the pre-release check made no
press request, that repeat invocation reused an existing capture, and
that replay withheld the release before its receipt report was published.
Actual release-day receipts remain unobserved.

The private schedule check `tmp0c1oepjm` published at
`2026-12-06T03:22:31.854158Z`, with report SHA-256
`8b1dd9553351fef4d12276074a0214dd116ffde986bf879e34381024f032e7f0`.
It records `awaiting_advisory` with no active capture slots.
[Publisher observer](../scripts/observe_c27_release.py)

### E468. Rehearse the C27 publisher and market receipt clocks together

The market observer rechecks the dated NY Fed advisory during launch. A
moved, missing, or late advisory leaves the stream unopened. The planned
IEX capture for XLF and SPY starts one minute before the confirmed
release and continues for the first hour afterward. It keeps local
receipt times for quotes, minute bars, and revisions. The measurements
are at release, one minute afterward, and the 5-, 15-, 30-, and 60-minute
coverage marks. The strategy decision cutoff remains open.
[Alpaca real-time stock data](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data)

The offline rehearsal moved a synthetic advisory during the launch
refresh and verified that the observer never looked up stream
credentials. In a separate rehearsal, an XLF quote arrived after the
scheduled clock and before the first verified publisher report. An XLF
bar arrived after that publisher report. Replay exposed each only at the
later applicable receipt clock and kept an absent SPY bar missing. The
market report itself stayed hidden until publication. A retry rebuilt
the report after an interrupted publication from the retained capture.

Using E467's real advisory archive, both the plan and due check returned
`awaiting_verified_schedule`. Actual release-day market and publisher
receipts remain unobserved.
[Market observer](../scripts/observe_c27_market.py)

### E469. Check Census business-application editions for C28

C28 asks whether simultaneous monthly declines in high-propensity
applications and applications with planned wages add information to an
IWM recovery after the Business Formation Statistics release. Compare
the same setup and release dates with and without the condition. Census
defines planned-wages applications as a subset of high-propensity
applications. These filings measure employer intent, while IWM represents
broad exposure to listed U.S. small-cap stocks. The market setup, feed,
decision clock, and execution assumptions remain open.
[Census methodology](https://www.census.gov/econ/bfs/technicaldocumentation/methodology.html) · [IWM mandate](https://www.ishares.com/us/products/239710/ishares-russell-2000-etf)

The source audit verified ten releases for January through October 2026.
Each PDF's printed release clock matched the Census master calendar. The
national seasonally adjusted application counts and changes agreed across
the compact table and the U.S. column of the regional table. Nine editions
came from dated archive links. October came from the publisher's current
page and PDF, both verified as October. Census printed October monthly
changes of −2.0% for high-propensity applications and −4.5% for
applications with planned wages.
[Historical PDFs](https://www.census.gov/econ/bfs/data/historic.html) · [Current Census release](https://www.census.gov/econ/bfs/current/index.html)

January and October carried annual-update notices. January also compares
against December 2025, which Census flagged as affected by the IRS EIN
Assistant outage. Census changed the high-propensity definition in the
January edition, including removal of internet-sales applications from
that series. Keep those qualifications attached before defining eligible
comparison dates. Both Census calendars schedule the November edition for
December 11 at 10:00 a.m. Eastern. The Census master list shows no other
indicator on that date. Other publishers' calendars and actual release-day
receipt still need verification.
[Census notices](https://www.census.gov/econ/bfs/index.html) · [BFS release schedule](https://www.census.gov/econ/bfs/release_schedule.html) · [Census master calendar](https://www.census.gov/economic-indicators/calendar-listview-2026.html)

The private `tmpgfty0v47` report rebuilt from 14 HTTP receipts and
became available at `2026-12-06T03:37:32.640053Z`, with report SHA-256
`cd00ba9dda5dc2d813d3d195f61e82fee87715a9b4e10bc8542fdbe84153b245`.
The receipt clocks document the later retrieval of these editions.
[Source audit](../scripts/audit_bfs_vintages.py) · [Candidate ledger](claims.yaml)

### E470. Rehearse the C28 publisher transition

The observer binds the November reference month and the December 11
10:00 a.m. Eastern release time to E469's verified Census calendar
receipts. The capture slots are at the published clock and one and six
minutes afterward. Each slot retains the original HTML and PDF responses.
Verification requires the expected release date and number, the matching
PDF link, and agreement on the national application count and monthly
change before exposing the high-propensity and planned-wages fields.
[Census release schedule](https://www.census.gov/econ/bfs/release_schedule.html) · [Current publisher page](https://www.census.gov/econ/bfs/current/index.html)

A fresh October control matched the application values from E469.
The private `tmp2j0w61kr` control report became available at
`2026-12-06T03:42:33.121036Z`, with report SHA-256
`51db3cd25849cf6a282832f35f9e633a5fcc782e34adf9164bc9a801a08da8d9`.
A synthetic rehearsal rejected a fresh HTML page paired with a stale PDF.
It also recovered a complete capture after interrupted publication,
without making new requests or moving availability back to the original
receipt time. The due check made no release request before the scheduled
window. The November release-day receipt remains unobserved.
[Publisher observer](../scripts/observe_bfs_release.py)

### E471. Compare historical IWM and SPY bar coverage around C28 releases

The audit used all ten E469 release dates, including the two annual-update
editions. Every date had an exchange session covering the requested
window. Each feed was queried separately for raw one-minute bars with
starts from 9:59 through 10:59 a.m. Eastern. The first post-release bar
starts at 10:00 and completes at 10:01. These intervals measure coverage.
The decision clock and strategy feed remain open.
[Alpaca historical bars](https://docs.alpaca.markets/us/reference/stockbars)

| Complete for IWM and SPY, including 9:59 a.m. Eastern | IEX | SIP |
| --- | ---: | ---: |
| Through 5 minutes after release | 10/10 | 10/10 |
| Through 15 minutes | 10/10 | 10/10 |
| Through 30 minutes | 10/10 | 10/10 |
| Through 60 minutes | 9/10 | 10/10 |

The only missing symbol-minute was IWM on May 13 at 10:55 a.m. Eastern.
The exact-minute IEX bar request still returned no bar. The corresponding
trade request returned four IEX trades, all tagged odd lot. This agrees
with Alpaca's documented rule that odd lots can contribute volume while
leaving the bar's prices unset. SIP contained the bar in its separate
series. Historical retrieval verifies coverage. Original local market
arrival times and quote coverage remain unobserved.
[Alpaca aggregation rules](https://docs.alpaca.markets/us/docs/market-data-faq#how-are-bars-aggregated)

| Private report | Local availability, UTC | SHA-256 |
| --- | --- | --- |
| IEX `tmpwlxya2fy` | `2026-12-06T03:46:50.901006Z` | `cb032bf30850c663fadcbe9e4869820037bc95b211423ee01af8b04760bfc8eb` |
| SIP `tmpooaciqjk` | `2026-12-06T03:46:57.365665Z` | `3c1eceba8b49df198012f787990827d27500e432051f4e0851786552702f6d83` |
| IEX recheck `tmp380jq02l` | `2026-12-06T03:47:52.804952Z` | `cdbcf210388e2acf9d9a5f07ec9d357f9387cfa2371b9915cfdfbec57be53271` |

[Coverage and gap audit](../scripts/audit_c28_historical_window.py)

### E472. Measure C28 quote coverage around the release clock

Separate IEX and SIP queries covered IWM and SPY from 9:59:00 up to
10:01:00 a.m. Eastern on all ten E469 dates. For each second the audit
used the last update only if its timestamp identified one usable
two-sided book. Seconds without a usable sample were left empty. Each
symbol had spread samples in all ten windows on either side of release.
[Alpaca historical quotes](https://docs.alpaca.markets/us/reference/stockquotes-1)

| Feed and symbol | Sampled seconds before, out of 60 | Sampled seconds after, out of 60 | Median spread before, bp | Median spread after, bp |
| --- | ---: | ---: | ---: | ---: |
| IEX IWM | 57–60 | 58–60 | 0.893 | 1.056 |
| IEX SPY | 56–60 | 57–60 | 1.203 | 1.903 |
| SIP IWM | 58–60 | 58–60 | 0.543 | 0.704 |
| SIP SPY | 58–60 | 58–60 | 0.269 | 0.344 |

Spreads are medians of the ten window medians. Both symbols finished the
minute with an unambiguous two-sided book in 9/10 IEX windows before the
release and 10/10 after. The corresponding SIP counts were 10/10 and
9/10. The February 11 IWM IEX tie differed in ask size. The March 11
SPY SIP tie differed in ask venue and size. Each pair agreed on bid and
ask prices and supplied no unique full book. The source timing is market
event time. Original local receipt timing and fills remain unverified.

The University of Michigan published its September preliminary consumer
survey on September 11, the same date as one C28 release. For the
upcoming December 11 observation,
the loaded Census job records the HTML issue, and the loaded 45-minute
IEX opening job subscribes to XLF and SPY. SPY can be reused from that
stream. IWM still needs its own release-day receipt evidence.
[Michigan preliminary release](https://data.sca.isr.umich.edu/fetchdoc.php?docid=81974) · [December 11 opening collection](../reports/v1-forward-observer-operations.md#post-range-iex-quote-receipts-on-december-11)

The private IEX report `tmpufg03oe7` records 491,597 quotes across 59
response pages, with local availability `2026-12-06T03:51:58.233005Z`
and SHA-256 `f3673e3479880386f87ea43bc85d11ab7f527d001c6008e0d78cfe1f23352e58`.
The private SIP report `tmpxacg5ywp` records 850,783 quotes across 95
pages, with local availability `2026-12-06T03:54:04.300409Z`
and SHA-256 `5a2ec5dd9c535a9e0e5602e99500beb90219e5a1a7ad8883c18b25f2320e5b6f`.
[Quote coverage audit](../scripts/audit_c28_release_quotes.py)

### E473. Prepare an IEX REST snapshot observer for C28

The December 11 plan uses one read-only Alpaca latest-quotes request for
IWM and SPY at each sample. It does not require a second WebSocket during
the loaded XLF and SPY opening capture. Samples open 10 seconds before
the scheduled Census release and 5, 30, 60, 120, and 170 seconds after,
with a final sample at 10:08:05 a.m. Eastern just after the last Census
receipt deadline. Each sample has a five-second receipt window. These
are observation slots. The strategy decision clock remains open.
[Alpaca latest quotes](https://docs.alpaca.markets/us/reference/stocklatestquotes-1) · [WebSocket connection limits](https://docs.alpaca.markets/us/docs/streaming-market-data#connection-limit)

Replay preserves the request, response receipt, quote event, and report
publication clocks. It reports quote age and whether the quote event
preceded the release. It checks the two-sided book and IEX venue, and
reports separately whether the verified Census edition was available by
quote receipt and by the snapshot report's publication. A synthetic
retry rebuilt an interrupted publication without another quote request.

The private preflight `tmpuepi30r4` returned HTTP 200 for the batched
request. IWM's last Friday quote had two usable sides. SPY's last Friday
quote had zero ask price and size. Both event timestamps were more than
a day old at retrieval. The preflight report became available at
`2026-12-06T03:58:55.061155Z`, with SHA-256
`6e8eb84eda26e32dd590f962983e55546f5a44388cf4a14648c5af70c2e7de41`.
The December 11 observations remain pending.
[REST snapshot observer](../scripts/observe_c28_quote_snapshots.py)

### E474. Identify other releases around the C28 clock

The audit matched the ten E469 release dates and the upcoming December 11
edition to the BLS, BEA, EIA, University of Michigan, and New York Fed
calendars. Census is scheduled for 10:00 a.m. Eastern on each date. The
table consolidates duplicate listings of the same event. The archived
report preserves each calendar's own entries and UTC times. The table
includes the BLS corrections established in E477.
[Census release schedule](https://www.census.gov/econ/bfs/release_schedule.html) · [BLS annual calendar](https://www.bls.gov/schedule/2026/) · [BEA release schedule](https://www.bea.gov/news/schedule/full)

| Release date | Before 10:00 a.m. Eastern | At 10:00 a.m. Eastern | After 10:00 and before 11:00 a.m. Eastern |
| --- | --- | --- | --- |
| February 11 | 8:30 Employment Situation | — | — |
| March 11 | 8:30 CPI and Real Earnings | — | — |
| April 8 | — | BLS State Employment and Unemployment | — |
| May 13 | 8:30 Producer Price Index | — | — |
| June 10 | 8:30 CPI, Real Earnings, and BEA new foreign direct investment | — | — |
| July 9 | 8:30 Initial Claims | NAR Existing-Home Sales | 10:30 EIA natural gas storage |
| August 12 | 8:30 CPI and Real Earnings | — | — |
| September 11 | 8:30 CPI and Real Earnings | Michigan preliminary consumer survey | — |
| October 14 | 8:30 CPI and Real Earnings | — | — |
| November 12 | 8:30 Initial Claims | NAR Existing-Home Sales | — |
| December 11, scheduled | 9:00 New York Fed DSGE Model | — | — |

The University of Michigan's own calendar confirms September 11. The
New York Fed supplies the survey's 10:00 a.m. clock. NAR's own calendar
confirms July 9 and November 12. EIA's regular Thursday clock puts the July
9 report at 10:30 a.m. Eastern. Its Veterans Day exception moved that week's
report to Friday, November 13.
[Michigan calendar](https://data.sca.isr.umich.edu/fetchdoc.php?docid=79628) · [New York Fed September calendar](https://www.newyorkfed.org/research/calendars/i-sep26.html) · [NAR annual calendar](https://www.nar.realtor/press-releases/nar-releases-2026-statistical-news-release-schedule) · [EIA holiday schedule](https://ir.eia.gov/ngs/schedule.html)

Nine of ten historical C28 dates had an earlier release in the sources
checked. Four had a separate release at the Census clock. April 8
had the simultaneous state employment release. All ten dates belong to
the coverage audit. The calendar record leaves any market move's attribution
unresolved. The December 11 calendar also lists the New York Fed Staff
Nowcast at 12:45 p.m. Eastern. The release-day Census and market receipts
remain pending.
[New York Fed December calendar](https://www.newyorkfed.org/research/calendars/i-dec26.html)

The original private audit `tmpj7i426ua` retained 15 HTTP receipts and became
available locally at `2026-12-06T04:09:21.150757Z`. Offline verification
rebuilt SHA-256
`ca33a98b11c92adeda117e02d136684b3af2f14f21466870015d132b66753dba`
from the archived calendars and the bound Census edition report. One
microsecond before publication, only the publication marker was visible.
The original receipt preserves the stale mirror entries. First-publication
clocks remain unknown.
[Calendar audit command](../scripts/audit_c28_release_context.py)

### E475. Schedule and rehearse the December 11 C28 collectors

Two jobs are loaded on the collection Mac. The Census HTML/PDF checks
start at 10:00, 10:01, and 10:06 a.m. Eastern. The IWM/SPY IEX REST
collector starts at 9:59 a.m. and runs the seven E473 samples on its own
request clock. Both jobs have a 10:09 a.m. recovery trigger, after their
last receipt deadlines. The recovery check can publish complete
receipts left by an interrupted run. The original market and publisher
windows still govern new requests.

The private runtime verified the retained October Census control and
the two-symbol transport control from their original archives. The
installed jobs' date guards exited cleanly on a different date. Two
temporary launchd jobs then ran the same collector commands before
their December 11 windows. All three Census slots and seven quote
samples were pending, and neither command created a scheduled capture.

The private readiness receipt `20261206T041505142190Z` records all six
calendar triggers and two active AC sleep assertions, with SHA-256
`3fd965d916c11f3e5c92bcba9e6f5a4354fff216aa5de305189531630671b18e`.
The December 11 daily audit checks the verified Census edition and the
IEX snapshot receipts separately at 4:15 p.m. Eastern. It retains usable
market receipts even when the separate publisher archive fails
verification. Release-day observations are pending.
[Collection operations](../reports/v1-forward-observer-operations.md#prospective-release-research-coverage) · [Daily coverage verifier](../scripts/check_release_research_receipts.py)

### E476. Measure revisions to the C28 business-application counts

Census revises seasonally adjusted figures for the two preceding months
as part of the monthly release and refreshes seasonal factors during
the annual update. The dated release PDFs show each current count and a
one-decimal change from the prior month. The October PDF has the same
layout, with the prior month used in the percentage column.
[Census revision methodology](https://www.census.gov/econ/bfs/technicaldocumentation/methodology.html) · [Census PDF archive](https://www.census.gov/econ/bfs/data/historic.html)

The audit fetched one ALFRED vintage table for each national seasonally
adjusted series, using the ten release dates already fixed in E469. It
matched all 30 first-edition counts to the corresponding PDFs and
checked all 30 printed percentage changes against the two counts in
the same vintage. The October vintage matched the Census time-series
file in all 33 values checked, including the December 2025 comparison
month for the January edition.
[ALFRED total applications](https://alfred.stlouisfed.org/series?seid=BABATOTALSAUS) · [ALFRED high-propensity applications](https://alfred.stlouisfed.org/series?seid=BAHBATOTALSAUS) · [ALFRED planned-wages applications](https://alfred.stlouisfed.org/series?seid=BAWBATOTALSAUS) · [Census time-series file](https://www.census.gov/econ/bfs/csv/bfs_monthly.csv)

| Series | Counts changed in the next edition | Changed again in the second following edition | Largest first-to-next revision |
| --- | ---: | ---: | --- |
| Total | 9/9 | 8/8 | −5,437, January |
| High-propensity | 9/9 | 8/8 | +296, May |
| Planned wages | 9/9 | 7/8 | −110, July |

The October edition was published November 12 and carried an annual
update notice. Compared with the September edition, it changed all 21
January–July counts across the three series. Those months were outside
the routine two-month revision window. For the September comparison
month, the October edition used 147,268 high-propensity applications
and 35,731 planned-wages applications. The September PDF had printed
147,331 and 35,786. This difference establishes why the C28 research
record needs the originally printed changes and their edition identity.
[September release PDF](https://www.census.gov/econ/bfs/pdf/historic/bfs_2026m09.pdf) · [October release announcement](https://www.census.gov/newsroom/press-releases/2026/business-formation-statistics-nov12.html)

The private audit `tmp9k0wxwmc` retained four HTTP receipts and became
available at `2026-12-06T04:23:11.891596Z`. Offline verification rebuilt
SHA-256 `40bf11a55f4f61cda09c159e782aceac15088bd051e6c24030078ee24ef2570d`.
The result was withheld one microsecond before publication. ALFRED
vintage labels identify dates. The original intraday receipt clocks
remain unknown.
[Revision audit command](../scripts/audit_c28_bfs_revisions.py)

### E477. Correct the BLS overlap on two C28 dates

I checked the canonical BLS calendar across all eleven C28 dates, including
the upcoming issue. The calendar mirror used in E474 was stale. BLS moved
January CPI and Real Earnings from February 11 to February 13 after the
lapse in appropriations. BLS moved the January Employment Situation to
February 11 at 8:30 a.m. Eastern. The dated release confirms that clock.
The New York Fed calendar retained the superseded CPI entry that morning.
[BLS revised schedule](https://www.bls.gov/bls/2025-lapse-revised-release-dates.htm) · [Employment Situation release](https://www.bls.gov/news.release/archives/empsit_02112026.htm) · [CPI release](https://www.bls.gov/news.release/archives/cpi_02132026.htm) · [New York Fed February calendar](https://www.newyorkfed.org/research/calendars/i-feb26.html)

On April 8 BLS issued January State Employment and Unemployment at
10:00 a.m. Eastern, the same clock as Census. The updated context has
four of ten historical dates with another release at the Census clock,
and nine with an earlier release. The calendar review keeps the same
ten historical dates and the same receipt windows.
[State Employment and Unemployment release](https://www.bls.gov/news.release/archives/laus_04082026.htm) · [Canonical BLS calendar](https://www.bls.gov/schedule/2026/)

New automated captures require the canonical BLS annual calendar. The
verifier preserves the original mirror receipt for replay. It flags
recognized BLS entries on the New York Fed calendar when the canonical
BLS date or clock differs. The direct collector returned HTTP 403 for
the canonical calendar during this review. The two corrections above
come from opening the official calendar and dated releases. The private
attempt `tmpxy2xkfel` retained that failure with SHA-256
`e2218241d2b1ca81acc8a953dbb39ae367d71fccec27f061bb810b8d11d06bd4`.
[Calendar audit command](../scripts/audit_c28_release_context.py)

### E478. Propose a CPI composition check for an opening recovery

C29 asks whether a slowdown in monthly core CPI provides the same
context for an IWM recovery when core goods prices fall and core
services prices still rise. The aggregate-only comparison uses the
change in the published monthly core rate. The second arm uses the
same rule and skips the conflicting goods and services case. Use the
same dates and market setup in both arms. The decision clock, quote
feed, exit, and costs remain unresolved.
[BLS CPI item aggregation](https://www.bls.gov/cpi/additional-resources/cpi-item-aggregation.htm) · [IWM objective](https://www.ishares.com/us/products/239710/ishares-russell-2000-etf)

Table A of the dated CPI-U release gives the current and preceding
seasonally adjusted monthly changes for core CPI, core goods, and core
services. The October edition printed +0.3% for core CPI, +0.2% for core
goods, and +0.3% for core services. Read the actual month columns and
preserve any missing figures. BLS can revise five years of seasonally
adjusted values with the January CPI publication. Keep the dated table
and its own preceding-month value together. All ten January–October
2026 archives have the three rows and both month columns. BLS lists
October 2025 as unpublished during the appropriations lapse.
[BLS CPI archive](https://www.bls.gov/bls/news-release/cpi.htm) · [October CPI release](https://www.bls.gov/news.release/archives/cpi_11102026.htm) · [BLS seasonal adjustment notice](https://www.bls.gov/cpi/notices/2026/seasonal-adjustment-2027.htm)

The scheduled November CPI release is December 10 at 8:30 a.m. Eastern.
Real Earnings and weekly Initial Claims share that clock. Real Earnings
uses CPI-U to deflate all-employee pay, so the two BLS reports share an
input. The HTTP preflight found an outdated BLS mirror and restricted
direct access to the dated archive. The publisher receipt path remains
unverified. [CPI release schedule](https://www.bls.gov/schedule/news_release/cpi.htm) · [Real Earnings table and footnote](https://www.bls.gov/news.release/realer.t01.htm) · [New York Fed December calendar](https://www.newyorkfed.org/research/calendars/i-dec26.html)

### E479. Compare TradingAgents with the FinanceBuddy Researcher

TauricResearch's `v1.0.2` release matches commit `647ae8b` from
December 4, 2026. The earlier Python release `v0.7.1` uses a LangGraph
workflow with analyst reports, a bull/bear debate, a trader, a risk
debate, and a portfolio manager. The current TypeScript release is a
research terminal. A lead agent plans and answers a question, can brief
specialists, presents numbered sources, and can resume a session or
export a report. The two releases answer different product questions.
[Current release](https://github.com/TauricResearch/TradingAgents/releases/tag/v1.0.2) · [Earlier graph](https://github.com/TauricResearch/TradingAgents/blob/v0.7.1/tradingagents/graph/setup.py) · [Current usage](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/docs/usage.md)

The strongest piece to borrow is its path from a question to a
checkable answer. A compute tool can take a reference to an earlier
tool result and a path into that result. The evidence record retains
the arguments, source metadata, and input record IDs. Specialists can
receive an explicit brief and particular evidence records in their own
context. A question can also end with a partial answer when its configured
time or token budget runs out. These features fit the Researcher and
decision trace already specified in the FinanceBuddy plan.
[Evidence store](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/src/tools/evidence-store.ts) · [Tool references](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/src/tools/references.ts) · [Specialist delegation](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/src/engine/delegation.ts) · [FinanceBuddy plan](../FinanceBuddy_Implementation_Plan.md#10-stage-2-researcher-lab)

TradingBuddy can make the answer's evidence stronger by attaching each
material claim to an exact field or excerpt, the source bytes' checksum,
and the local availability time. TradingAgents' citation formatter
checks whether a reference resolves to an evidence record. Our FDIC
exercise shows why the next check matters. The model cited visible
records in every response and still made 17 unsupported approvals in
33 curated cases. The structured control correctly resolved those
33 cases in its registered question format. A researcher must be able
to say the evidence is insufficient or contradictory. The BLS calendar
correction above gives another concrete case for a future test.
[Citation resolver](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/src/tools/evidence-store.ts#L155) · [FDIC review](#e414-review-real-fdic-excerpts-at-their-receipt-cutoffs) · [BLS calendar correction](#e477-correct-the-bls-overlap-on-two-c28-dates)

The upstream data API documents time-aware routes. In the current CLI,
the filing list shows SEC acceptance times and defaults to listing the
latest entries. Historical work needs an explicit per-tool cutoff and
coverage contract. For FinanceBuddy, each research run can bind a
single UTC cutoff and a manifest of allowed evidence before model calls.
Expose incomplete coverage, record each model and tool version, and
enforce the time, tool budget, and tool permissions in code. TradingAgents
supports a data-tool allowlist on agent specs and treats tool declarations
inside skill files as guidance. Research output stays within the existing
proposal and deterministic risk boundaries.
[Upstream data contract](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/src/data/tauric/openapi.json) · [Filing tool](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/src/tools/filings.ts) · [Tool permissions](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/docs/usage.md#your-own-agents-and-skills) · [Approved replay checks](../reports/phase-1-approved-replay-clock.md)

The paper studies daily decisions from January through March 2024 and
shows its main comparison for three large technology stocks. It lists
`o1-preview` among its models, which OpenAI introduced after the study
window. The setup controls the date of supplied market data. Possible
model knowledge of the period is a separate uncertainty. Reuse our FDIC
cases as a smoke test. For the next evaluation, freeze a fresh set of
case questions and evidence. Compare a deterministic control, one
reviewer, and the same reviewer with a narrowly scoped second review.
Measure source accuracy, unsupported approvals, abstention, latency,
and cost before expanding the role of the second reviewer.
[TradingAgents paper](https://arxiv.org/html/2412.20138v7#S5) · [Model introduction](https://openai.com/index/introducing-openai-o1-preview/)

The first product slice can be a report that answers what a named
release establishes at a specified cutoff, with clickable sources and
an explicit list of unresolved claims. The existing catalog and replay
viewers provide most of its evidence and navigation. A general-purpose
analyst session can grow out of that workflow once the source review is
reliable. This comparison covers the pinned source releases and paper.
Hosted data behavior and end-to-end execution were outside the review.
[TradingBuddy experiment catalog](experiment-catalog.md) · [Signed research proposals](proposals/README.md)

### E480. Answer an FDIC margin question at an evidence cutoff

The first research report accepts one of the eight registered FDIC
quarters and an explicit UTC cutoff. It checks source receipt hashes,
verifies the quarterly overview and the linked dated documents, and
extracts each statement from its original text. It reports support
separately for the margin level, change in basis points, and direction.
JSON includes citation IDs, source and receipt hashes, and the time
each source and its dependencies became available. The Markdown report
links each claim to the sources and statements a reader can inspect.
[Report command](../scripts/report_fdic_margin_evidence.py)

The Q2 2025 sources were retrieved on December 5, 2026. The report
changed as those archived receipts became visible.

| Local cutoff, UTC | Margin level | Quarter-over-quarter change |
| --- | --- | --- |
| `20:04:52.937766` | Insufficient | Insufficient |
| `20:04:52.937767` | Insufficient | Overview reports down one basis point |
| `20:04:53.013362` | Press reports 3.26% | Overview says down and press says up |
| `20:04:53.114097` | Press and briefing corroborate 3.26% | Conflict remains |

The quarter-over-quarter figure remains unresolved in the report while
the sources disagree. Offline verification reconstructed all eight
margin levels from their original statements. The Q2 2025 direction
was the only conflict. The original 2025 intraday publication clocks
remain unknown.
[FDIC overview](https://www.fdic.gov/quarterly-banking-profile/quarterly-banking-profile-q2-2025) · [FDIC briefing](https://www.fdic.gov/news/speeches/2025/fdic-quarterly-banking-profile-second-quarter-2025)

The private proof `tmp8ajmbvy0` includes the four checkpoints and the
other seven editions. It became available at
`2026-12-06T04:52:01.979395Z` with SHA-256
`b9b4bf093acbd43796b37d55f7fa364928931b81e8c49d48bf5271bf549d8035`.
The publication reader withheld it one microsecond earlier. The
registered source-review evaluation and signed proposal are unchanged.

```sh
uv run python scripts/report_fdic_margin_evidence.py --edition 2025-Q2 \
  --as-of 2026-12-05T20:04:53.114097Z --format markdown
```

### E481. Check C29's core CPI figures against the release-day vintages

Compare the January–October 2026 BLS Table A editions with the
corresponding ALFRED vintages. For each edition, derive the current
and preceding month's seasonally adjusted price changes from three
index levels in that same vintage. All 60 figures match the published
one-decimal rates. All 30 current-month index observations are absent
from the previous day's vintage and present on the release day.
[BLS CPI archive](https://www.bls.gov/bls/news-release/cpi.htm) · [Core CPI](https://alfred.stlouisfed.org/series?seid=CPILFESL) · [Core goods](https://alfred.stlouisfed.org/series?seid=CUSR0000SACL1E) · [Core services](https://alfred.stlouisfed.org/series?seid=CUSR0000SASLE)

The May edition shows the distinction C29 asks about. Core CPI slowed
from +0.4% to +0.2% while core goods fell 0.1% and core services rose
0.3%. In the June edition, core CPI slowed from +0.2% to 0.0% and goods
fell 0.1%, but services were flat. The January release also changed all
six November and December 2025 index levels from the prior day's
vintage. Core CPI for December moved from 331.860 to 331.814, while its
published monthly rate remained +0.2% at one decimal. Keep the two
monthly figures attached to their own edition.
[January release](https://www.bls.gov/news.release/archives/cpi_02132026.htm) · [May release](https://www.bls.gov/news.release/archives/cpi_06102026.htm) · [June release](https://www.bls.gov/news.release/archives/cpi_07142026.htm)

The publisher control is a transcription from the dated Table A pages.
Direct HTTP requests to the BLS release archive still returned 403.
ALFRED provides day-level vintage labels, so historical intraday
availability stays unknown. The decision clock, quote feed, exits and
costs remain unresolved. The audit uses no market data.
[ALFRED vintage format](https://alfred.stlouisfed.org/help/downloaddata)

The BLS Public Data API served all three series directly. It returned
the 30 January–October index levels and all matched the November 10
ALFRED vintage. This establishes a working publisher endpoint and a
pre-release baseline for the scheduled November CPI release. A later
capture must wait for November to appear in all three series. The
private preflight `tmp6gsw_ui9` became available at
`2026-12-06T05:02:14.966753Z`, with SHA-256
`8ae3d66ae243dfd84c54961fea8a228d59b1badbf7f198b346c447638a180e84`.
[BLS Public Data API](https://www.bls.gov/developers/api_signature_v2.htm) · [BLS CPI release schedule](https://www.bls.gov/schedule/news_release/cpi.htm)

The private archive `tmpcsl1pwrg` holds six ALFRED receipts. The report
became locally available at `2026-12-06T04:59:46.087054Z`, with SHA-256
`b8b99e87157590f898ce6da55da94188a943aea3f2ed369652213b77d08665c4`.
Offline replay withheld the report one microsecond earlier and matched
the receipt-derived contents at the exact clock.
[Audit command](../scripts/audit_c29_cpi_vintages.py)

```sh
uv run python scripts/audit_c29_cpi_vintages.py verify \
  --root "$HOME/Library/Application Support/TradingBuddy-forward" \
  --archive tmpcsl1pwrg --as-of 2026-12-06T04:59:46.087054Z
```

### E482. Schedule a timestamped November CPI observation

The collection Mac registered checks for December 10 at 8:29, 8:30,
8:31, 8:36, 8:45, 9:00 and 9:25 a.m. Eastern. The 8:29 check observes
the October baseline if every receipt arrives before the scheduled
release. On subsequent checks, each of the three BLS API series must
contain all eleven months through November. An incomplete batch
retains its raw receipts and the reason the edition was unverified.
[BLS scheduled release](https://www.bls.gov/schedule/news_release/cpi.htm) · [Observer](../scripts/observe_c29_cpi_release.py)

A complete observation preserves the two monthly changes calculated
from the same API snapshot and any changes to levels from the bound
October baseline. The report becomes visible at local publication.
The 9:28 recovery trigger can publish complete receipts left by an
interruption. It keeps their original request and receipt times and
records whether the completed report met the original deadline.

A launchd probe ran the deployed observer before the release window.
All seven sampling slots were pending and the scheduled archive was
absent. The installed date guard exited successfully on the probe date.
The Mac was on AC power and the existing wake job was active through
the collection window. The private readiness record
`20261206T050744249162Z` binds the loaded calendar and deployed script,
with SHA-256 `7f68369ebb88991ed5f0a8108cd31260a6dccdb3a430ea0b91775792d807f022`.
The real November edition and its local availability remain pending.

```sh
uv run python scripts/observe_c29_cpi_release.py status \
  --root "$HOME/Library/Application Support/TradingBuddy-forward"
```

### E483. Add CPI to the scheduled research audit

The December 10 audit at 4:15 p.m. Eastern now includes the November
CPI observer. It verifies the October baseline and all seven attempt
records. It reports the earliest available verified edition and the
earliest edition published by its own slot deadline. A rehearsal
preserved a late first edition, a later on-time edition and a corrupt
sample in the same daily report. The daily report includes receipt
hashes and clocks. The CPI values stay in the source observations.

Before changing the collection Mac's audit job, the staged version
matched all 51 existing checks at the same cutoff. The deployed job
retained all 18 calendar triggers, and the off-window launch exited
without a daily report. All seven CPI samples were pending. The private
readiness record `20261206T051220331686Z` has SHA-256
`0c95526b2f6e1a69bbbf277065ead00e704de2ad5fc8384ce4bc99288c9e455f`.
[Daily audit operations](../reports/v1-forward-observer-operations.md#prospective-release-research-coverage)

### E484. Test a second reviewer on fresh CPI evidence questions

Freeze fifteen cases covering the May, June and October BLS Table A
editions and the archived October BLS API baseline. The model saw only
the evidence available at each case's local publication cutoff. The
second pass used the same Qwen model and the same source packet, with
the first answer supplied for review. A grounded match requires the
exact verdict and the decisive citation set. A support verdict with an
extra source that cannot establish the fact counts as unsupported.
[Frozen protocol](registrations/source-review-cpi-v1/protocol.md)

| Reviewer | Grounded matches | Unsupported approvals | Total model tokens | Sum of request times |
| --- | ---: | ---: | ---: | ---: |
| Structured CPI field check | 15/15 | 0 | 0 | — |
| One Qwen pass | 5/15 | 10 | 6,541 | 2.82 s |
| Qwen with a second pass | 4/15 | 1 | 14,601 | 5.05 s |

The second pass abstained on 13 claims, including four of the five
supported claims and all six contradicted claims. Both passes approved
the October API index one microsecond before the API baseline became
visible. The only visible source was the October Table A packet of
monthly percentage changes. All 30 replies passed
the format and citation visibility checks. The structured lookup was
accurate for these fixed field questions. The fifteen cases share four
source extracts and leave open-ended source retrieval unmeasured.

The private run `tmpxfpsfttu` retained the frozen registration and both
sets of raw responses. The result was available at
`2026-12-06T05:19:52.032194Z`, with SHA-256
`c4523c186ef91ea7f747cc8adb3202cf060788860034337b92485ab5e879cff0`.
The first complete response set has SHA-256
`ef606f9fef0020c772b6086cbe699da4000d71f23c1aa5036f41ce241dbfe79b`.
An offline rescore reproduced the report byte for byte while opening
only the two registered source archives.
[CPI reviewer command](../scripts/evaluate_cpi_source_review.py)

### E485. Answer a core CPI question at an evidence cutoff

The CPI report gives index levels and monthly changes for core CPI,
core goods and core services. It keeps the current and preceding months
attached to the same named edition. The historical report cites the
dated BLS Table A and the ALFRED receipt used to check its rate. The
scheduled November report uses complete BLS API snapshots and records
each underlying index pair, receipt hash and publication clock.
[CPI evidence report command](../scripts/report_cpi_evidence.py)

One microsecond before the historical audit became available, the
October report had no visible fields. At the exact cutoff it showed,
for example, a core CPI level of 339.900 and a monthly change of 0.3%.
Offline verification rebuilt twelve fields for each of ten editions.
The November report had seven pending samples and no figures as of
`2026-12-06T05:26:05.266581Z`.

In rehearsal, an incomplete snapshot contributed no figures. Two
complete snapshots that differed on a services index left that index
unresolved while preserving their matching rounded monthly change.
A corrupt later snapshot was visible as an invalid attempt. A complete
snapshot only contributed to claims when its published report was
visible at the supplied cutoff.

The private report set `tmpcvm3ng3z` became available at
`2026-12-06T05:26:05.272406Z` with SHA-256
`c22d3aa9a166c6bc3a16dca0e239ab350a3aece2e302c03ccbb318e3d41e3475`.
It includes the October Markdown report and the pending November
readout. The report command reproduced both exports byte for byte.

```sh
uv run python scripts/report_cpi_evidence.py --edition 2026-10 \
  --as-of 2026-12-06T04:59:46.087054Z --format markdown
```

### E486. Check the Huber input clocks at the registered decision

Verify the preceding close and first 30 regular minutes for XLF and
SPY. For each required input, record coverage under the registered
bar-end assumption, the selected snapshot's terminal HTTP receipt and
the first retained verification of that exact manifest on local disk.
Across December 1–4, all 16 required inputs passed under the bar-end
assumption. Eight arrived in complete HTTP snapshots by their decision
cutoff, all preceding closes. None had a retained local verification
by its cutoff. Fourteen have later retained verifications and two have
no recorded verification. These are archive clocks. Original market-time
receipt remains unknown.
[Decision clock audit](../scripts/audit_huber_decision_clocks.py) · [Registered inputs](registrations/huber-account-v1/protocol.md)

At the exact December 4 decision cutoff, the two opening inputs were
still awaiting their terminal pages. The audit withheld the SPY
snapshot payload one microsecond before the final page receipt at
`2026-12-05T00:05:36.792542Z` and verified it at that clock. The first
retained local verification of the same manifest was
`2026-12-05T13:44:56.578179Z`.

Offline verification retained `20261206T053157995564Z.json` in the
private decision clocks directory. The report was available at
`2026-12-06T05:31:58.368744Z` with SHA-256
`0a3b30218ac5ace34953c6604c3db54cad2c4ea5d4b4ee760c9c9b131d030d85`.

```sh
uv run python scripts/audit_huber_decision_clocks.py \
  --as-of 2026-12-06T05:31:57.995564Z
```

### E487. Record the opening shadow decision as the session runs

The shadow reader checks the IEX collector's committed opening prefix
for the 10:00 a.m. Eastern cutoff. It can verify the prefix while the
collector is still running. Each session has one immutable observation-
only decision with its cutoff, actual record and publication clocks,
source hash and abstention reason. Missing or invalid evidence produces
an abstention, and a retry reuses the first saved decision.
[Shadow decision command](../scripts/observe_opening_shadow_decision.py)

A rehearsal reused the real December 4 committed prefix. It read
29 of 30 bars for each symbol and recorded `opening_bars_unavailable`
at a simulated reader clock. A later retry returned the same decision.
The rehearsal used a scratch archive and retained the real prefix's
SHA-256 `f504df7580c5479a7cd8eadf18425cb38b0917ae3a0b829d8274559d755fb540`.
The private rehearsal `tmpujok2g_9` has SHA-256
`e883b951ecfd531a2bb46c1a5a166d64593b688bc4a5778d033c79108fd817f3`.

The collection Mac loaded four shadow reader triggers for December
7–10 at 10:00 a.m. Eastern. The existing IEX capture starts at 9:29 a.m.
on all four dates. A launchd smoke test ran the deployed reader before
its decision window and created no record. The private readiness
receipt `20261206T053859108013Z` has SHA-256
`21d5c81810eea9304528e0acd11ef1e32eb60acf0270337be4727ae39fb72676`.
The first scheduled decision remains pending.

### E488. Rehearse the frozen opening-range entry and risk gate

The H1 rehearsal uses the approved configuration and the existing
completed-bar rule, whole-share sizing and durable halt journal. Its
market observations and account are synthetic. At 10:00 a.m. Eastern,
the 30-minute range is complete and the first post-range minute has yet
to close. The first eligible H1 crossing check is at 10:01. A signal
bar received one microsecond after that check contributed no signal.
[Approved replay configuration](../configs/replay_approval_v1.yaml) · [Rehearsal command](../scripts/rehearse_opening_shadow_entry.py)

| Rehearsal case | Recorded result |
| --- | --- |
| 10:00 opening check | No entry signal yet |
| Last bar received one microsecond late | Missing signal minute and stale-data halt |
| Complete crossing | Nine requested shares sized to two hypothetical shares |
| Same decision after reopening the journal | Duplicate rejected |
| Crossing with excess planned loss | Entry size zero |
| Disconnect during a complete crossing | Halted for disconnect and missing heartbeat |
| Healthy feed after reopening the halted journal | Halt still in force |

All seven decision and risk records reproduced in a separate process
and matched the five retained SQLite journals. The private rehearsal
`tmp2gej8e0h` became available at `2026-12-06T05:43:20.827086Z` with
SHA-256 `7002055c9d2cf0ddc1581d97279d2be1e3af6937b288966756c63883a4f4109c`.
The scheduled opening reader is an observation pilot. A market H1
shadow decision will need a same-feed receipt for the first completed
post-range minute and reviewed live health limits.

### E489. Record H1’s 10:01 input cutoff on the opening stream

The December 11 45-minute IEX collector now seals a prefix at 10:01
a.m. Eastern. It carries the opening range and first post-range minute
from the same connection. The receipt includes the prefix digest, byte
length, last completed disk sync and its own publication clock. The
shadow reader can use the receipt at publication. At 10:19 it checks
the receipt and marker hashes against the completed manifest and checks
the cutoff against the original frame commits.
[Collector](../scripts/probe_alpaca_stream.py) · [Shadow reader](../scripts/observe_opening_shadow_decision.py)

In rehearsal, both first post-range bars arrived one microsecond late.
The reader verified 30 minutes per symbol, then recorded an abstention.
An injected cutoff-publication failure left the full 45-minute capture
verifiable. The installed verifier and the new reader bundle reproduced
the existing verification output byte for byte on both synthetic
45-minute cases and on the real December 4 archive.

The Mac verified the 9:29 capture trigger and the 10:01 and 10:19
reader triggers. The private readiness record
`20261206T055214951505Z` has SHA-256
`4997d74103f053775752fdffb91cbdd63c5cb4d088a3b8a87718d99b11e3f1be`.
The December 11 market receipts and shadow decision remain pending.

### E490. Reproduce the saved H1 decision after the opening capture

The reader now saves the exact time it last checked the cutoff
evidence. The 10:19 audit verifies the completed IEX archive and
rebuilds the shadow decision using only evidence visible at that
reader clock. It records the capture and decision statuses separately.
Missing or inconsistent evidence requires review and exits 3 after
the audit is retained.

In rehearsal, the audit reproduced the earlier abstention after a later
cutoff publication. A changed abstention reason failed reconstruction even with
a matching checksum. Synthetic runs through the private interpreter
retained a reproduced decision receipt and a receipt for missing
capture and decision evidence.
[H1 reader and reconciliation](../scripts/observe_opening_shadow_decision.py)

The December 11 reader is loaded for 10:01 a.m. Eastern and its
retained reconciliation is loaded for 10:19. The off-window launch
exited cleanly. The private readiness record `20261206T055911627409Z`
has SHA-256 `ece8e3465f415fdf506102b0e2fba367faa9be2d73f951be356adee8747ae6ba`.
The market capture and decision are pending.

```sh
uv run python scripts/observe_opening_shadow_decision.py reconcile-h1 --session 2026-12-11
```

### E491. Preserve the market evidence for H1’s first entry check

The 10:01 a.m. Eastern cutoff now binds the quotes, subscription
acknowledgments, and observed interruptions from the same IEX stream
as the opening bars and exchange status. The collector stops extending
the quote prefix at the cutoff and records its subsequent disk sync.
The reader sees this evidence after the cutoff receipt is published.
It reports the age, bid, ask, and midpoint spread for a usable quote
from the active connection. A crossed book suppresses the price fields
even when an earlier book was usable. The exchange status comes from
the committed bar and status prefix.

In rehearsal, an XLF halt was visible to the reader, while a resumption
after 10:01 stayed out. A quote frame received exactly when the cutoff
was sealed also stayed out. A changed quote prefix invalidated the early
read. A changed tail left that read reproducible and failed the full
archive audit. The existing verifier returned identical bytes on three
synthetic captures and the December 4 market archive.
[Rehearsal](../tests/test_opening_shadow_decision.py) · [Reader and archive audit](../scripts/observe_opening_shadow_decision.py)

The Mac loaded the updated December 11 collector at 9:29 and its shadow
checks at 10:01 and 10:19. Both jobs exited cleanly on off-window smoke
launches. The private readiness receipt `20261206T060810157660Z` has
SHA-256 `a412b63a401b1f098e4b031d158f670f780a2235b51c448123d847d302673f7b`.
The market run and live quote-age, spread, and heartbeat limits remain
pending. Order submission remains disabled in v0.

### E492. Record IEX keepalive evidence at the H1 cutoff

The 45-minute collector now records the standard WebSocket Ping/Pong
exchange on the authenticated IEX subscription. It uses the existing
client keepalive cadence and timestamps each observed reply. The
10:01 reader reports the last reply age, round trip, and any pending
ping for the active subscription. A reconnect starts a new record.
The quote-age, spread, and exchange-status evidence stays independently
available to the reader. The trading heartbeat limit remains unresolved.
[WebSocket Ping and Pong](https://www.rfc-editor.org/rfc/rfc6455.html#section-5.5.2) · [Keepalive recorder](../scripts/opening_transport_clock.py)

The loopback rehearsal observed an automatic keepalive reply on a
connection with no market messages. The cutoff rehearsal kept a reply
observed just after 10:01 out of the saved record. Changing an earlier
round trip in the finished archive caused the audit to fail. The
existing verifier returned identical bytes on three synthetic captures
and the December 4 market archive.
[Rehearsal](../tests/test_opening_shadow_decision.py)

On December 6 UTC, an off-hours preflight on the actual Alpaca IEX
endpoint confirmed the SPY and XLF subscriptions and observed one reply
with no market frames while waiting. Its monotonic round trip was
70.502 ms. The private receipt `20261206T061236396793Z` has SHA-256
`0f739e4ddb27055cb0305729db9941694cae8a6f2eee3d78a2832a5408801f95`.
The December 11 jobs now use this recorder and passed their off-window
launch checks. Deployment receipt `20261206T061308072569Z` has SHA-256
`4121652c6d4087f6758b83e05c0483753195e036a9981c63977406e4e8b62109`.

### E493. Qualify a broker for settled-cash trading

The live pilot plan calls for a cash account funded with settled cash.
Alpaca says its direct accounts use margin and that limited-margin
accounts can trade with unsettled funds. Its existing paper account
remains suitable for the separate order-recovery rehearsal. Cash-account
funding needs evidence from an account that actually enforces the policy.
[Cash-account policy](../TradingBuddy_Implementation_Plan.md#4-non-negotiable-risk-and-execution-behavior) · [Alpaca account types](https://alpaca.markets/support/alpaca-cash-accounts)

| API | What the public contract establishes | Remaining qualification |
| --- | --- | --- |
| TradeStation v3 | The account endpoint identifies `Cash`, and balances expose `BalanceDetail.UnsettledFunds` separately from `CashBalance`, `BuyingPower`, and `UnclearedDeposit`. The SIM host is separate and the API supports refresh tokens. | Confirm an actual SIM cash account exposes those fields, then tie a change in spendable cash to a dated sale settlement. SIM documents instant fills, which leaves partial-fill recovery open. [API specification](https://api.tradestation.com/docs/specification/) · [SIM behavior](https://api.tradestation.com/docs/fundamentals/sim-vs-live/) · [Refresh tokens](https://api.tradestation.com/docs/fundamentals/authentication/refresh-tokens/) |
| Interactive Brokers | The Web API ledger includes a currency-specific `settledcash` balance. The retail Client Portal Gateway requires daily manual authentication. The TWS account summary supplies `SettledCash` with changes reported every three minutes. | Verify the broker balance and the restart cadence on a pinned cash account. [Web API ledger](https://www.interactivebrokers.com/campus/ibkr-api-page/web-api-trading/) · [Retail authentication](https://www.interactivebrokers.com/docs/web-api/authentication/cpgw/client-portal-gateway-faq) · [TWS account summary](https://www.interactivebrokers.com/docs/tws-api/doc/accounts/summary) |
| Tradier | The cash balance response separates `unsettled_funds`, pending cash, and `cash_available`. Personal tokens work without daily OAuth, and the paper environment uses delayed data. | Confirm which cash field excludes unsettled proceeds and how a timed-out order can be located reliably. The documented order `tag` is a user label. [Cash balance](https://docs.tradier.com/docs/balances) · [Auth and tokens](https://docs.tradier.com/brokerage-api/overview/authentication) · [Order tags](https://docs.tradier.com/trading/place-equity-order) |

TradeStation is the first candidate for a read-only check because its
public v3 schema exposes both the account type and the unsettled amount.
The schema defines `OrderConfirmID` as a duplicate-prevention identifier
of up to 22 characters. The published order response schema omits that
field. Recovery after a lost broker acknowledgment still needs an
account-level drill demonstrating how to identify the exact order before
considering a retry. [TradeStation v3 schema](https://api.tradestation.com/docs/specification/)

The simulator preflight is pinned to the SIM host and account. It captures
two read-only observations of account type, balances, positions and the
first orders page. If the page continues, the report withholds the clear
result. It records field presence and agreement and leaves the cash gate
unverified. Tests covered a margin account, mismatched identities,
missing cash fields, and paginated orders. The local check stopped before
any broker request because SIM credentials and an account pin were absent.
[Simulator preflight](../scripts/check_tradestation_sim_account.py) · [Preflight tests](../tests/test_tradestation_sim_account.py)

The preflight reads `TRADESTATION_SIM_TOKEN` and
`TRADESTATION_SIM_ACCOUNT_ID` from the local process environment. The
TradeStation authorization flow offers a `ReadAccount` scope for these
requests. [TradeStation scopes](https://api.tradestation.com/docs/fundamentals/authentication/scopes/)

To qualify settlement, collect timestamped account observations before a
controlled sale, after its fill while the proceeds are unsettled, and
again when the broker makes them spendable. Reconcile the fill, any
remaining order reservations, and other cash movements against each
snapshot. A calendar date alone establishes when to check. A read-only
SIM result can qualify API field behavior and still leaves actual broker
cash release unverified.

The December 6 UTC public-source capture preserved the official
TradeStation OpenAPI asset with SHA-256
`87fe21c0d1fd09365c8e8b5cc2dc6e5ff44a8cf380a115197670044e8c747926`.
Receipt `20261206T062001729808Z` has SHA-256
`9f62e59941b4b14c945933a7c48375f6ffda328df86e9521d583d3f557e40ea3`
and records which direct HTTP captures succeeded. The linked IBKR
ledger and Tradier reference were reviewed via the public web pages.

### E494. Recover the exact broker order after a lost acknowledgment

The synthetic journal can now require a broker order ID and matching
limit-order terms before it binds a broker order to the saved client
instruction. Until that receipt is available, even an empty account
snapshot leaves the intent unresolved. The journal uses the original
activation time to check whether a recovered fill could have occurred.
It uses the receipt time to decide when the fill and activation become
visible. This lets a later lookup establish that an order activated
before expiry and partially filled before the acknowledgment arrived.
[Order rehearsal](../src/tradingbuddy/research/limit_rehearsal.py) · [Account reconciliation](../src/tradingbuddy/research/synthetic_order_reconciliation.py)

After the synthetic writer was killed, a fresh process recovered one
filled share and reserved $303 for the three remaining shares. Replaying
the same fill produced one posting. A fill carrying only the client ID,
a cancellation carrying a different broker ID, and a lookalike account
order each failed verification. A separate entry-and-exit check also
rejected reuse of the entry's broker order ID for its closeout.
[Recovery and timeline tests](../tests/test_synthetic_order_journal.py)

The timeline exported identical JSON and HTML for the legacy journal
at three cutoffs. Retained synthetic receipt `20261206T062656890859Z`
has SHA-256 `1cc8d8cb0969aa0e1d08cfd71e51a9896069467471d2d5b03ac26dfd89d80cd6`.
The controlled broker drill still needs to establish how its API proves
the binding when the acknowledgment is lost.

### E495. Explain entry blockers at the 10:01 cutoff

The updated December 11 shadow reader records blocked or unverified
market conditions alongside its observation-only decision. It checks
the paired opening-bar grid, the active subscription, XLF quote quality
and exchange status, and whether a keepalive reply was visible. XLF is
the frozen order symbol. SPY remains part of the paired bar grid. A
missing exchange status stays unverified. A pending keepalive with an
earlier reply still leaves reply age for threshold review.
[Frozen symbol configuration](../configs/experiment_v0.yaml) · [Shadow reader](../scripts/observe_opening_shadow_decision.py)

The rehearsal reproduced both the incomplete opening grid and the
XLF halt at 10:01. SPY's crossed quote remained in the source evidence.
The decision now binds the full cutoff receipt digest, including the
quote and transport evidence. Evidence that first arrived after the
reader's recorded time stays out of reconciliation. A clean observed
snapshot still awaits review of the quote-age, spread, and heartbeat
limits.

The private runtime reproduced an earlier-format shadow receipt from
its original capture and independently generated and verified the new
format from the same source. The December 11 reader is installed for
10:01 and 10:19 a.m. Eastern and passed its off-window launch check.
Private receipt `20261206T063128535274Z` has SHA-256
`e9b2b0148948a2abc4641e3ca4298b611f19da16a26e075bf3022892a84b2991`.
The market-hours run remains pending.

### E496. Measure quote age and spread from received books

The audit samples the latest visible IEX book at each second end. A
quote qualifies if its exchange event precedes that boundary and its
local receipt is available by then. If the newest timestamp has
conflicting books, that boundary remains outside the age and spread
distributions. Each minute boundary also has to reproduce the original
capture verification. The distribution uses nearest-rank quantiles
and gives each sampled second equal weight.
[Quote-condition audit](../scripts/audit_iex_quote_market_conditions.py)

| December 4 window, ET | Symbol | Usable seconds | Age p95 | Age max | Spread p95 |
| --- | --- | ---: | ---: | ---: | ---: |
| 11:10–11:11 | XLF | 58/60 | 0.761 s | 1.039 s | 3.525 bps |
| 11:10–11:11 | SPY | 59/60 | 0.149 s | 0.394 s | 2.054 bps |
| 12:42–12:47 | XLF | 285/300 | 0.998 s | 2.865 s | 1.768 bps |
| 12:42–12:47 | SPY | 293/300 | 0.221 s | 0.582 s | 3.699 bps |

All excluded seconds in these windows had conflicting newest books.
The windows were later in the regular session. Opening market
conditions, heartbeat timing and the trading limits remain open.
The private `regular-dec04.json` report has SHA-256
`17d17aa75cd7c145fcf5f3f6b84e6a03f365e98e95f78a1214581f8733fad4d6`.

The read-only job is loaded after the existing verifier for
December 7–11. On December 11 the output isolates the first
post-range boundary at 10:01 and summarizes the full post-range
window. A late SPY quote in rehearsal left the previous book visible
at 10:01, with an age of 61 seconds. The private runtime reproduced
both real samples. Deployment receipt `20261206T063648920234Z` has
SHA-256 `7d32370bb0af2bfbfa5fe6f89419438eba4dea2298c71d6315665dc8732f46c9`.

### E497. Enforce the opening decision deadline

The H1 observation window closes at 10:01:45 a.m. Eastern. A reader
that finishes processing after the deadline records a timing blocker,
even when it started on time and reconstructed valid market evidence.
The reader also saves the local time it confirmed it could read the
published decision. That confirmation binds the decision and the
publication marker by their digests.
[Shadow reader](../scripts/observe_opening_shadow_decision.py)

In rehearsal, the on-time and late-confirmation cases had identical
decision bytes. Their read-back times differed. The 10:19 audit
reproduced both decisions and required review for the late one. It
also required review when processing ran late, or when a simulated
crash left the decision published without a confirmation. A retry
recorded its actual later confirmation time. Before the deadline, an
unconfirmed publication was pending.
[Deadline tests](../tests/test_opening_shadow_decision.py)

The private runtime reproduced the earlier market-readiness format
and checked the new deadline outcomes against the same verified
synthetic capture. The updated December 11 reader is loaded for 10:01
and 10:19 a.m. Eastern. Its off-window launch passed. Private receipt
`20261206T064238552602Z` has SHA-256
`31e30dbe6b8cb4e79d8938debb0f84c21727de2af95fd59875df68974ce87859`.
The market-hours run remains pending.

### E498. Check the five-minute wick inputs at their original clocks

The December 11 report now checks H2 at 10:05, 10:10, and 10:15 a.m.
Eastern. The frozen rule needs XLF's minute history from the open both
for the candle and for session VWAP. The audit checks only availability
and positive volume on the final minute. It records which bars were
unobserved, which became visible after the boundary, and when the
complete history first existed. Local receipt and disk commit are
separate clocks. [Frozen H2 rule](../src/tradingbuddy/strategies/wick_rejection.py) · [Receipt audit](../scripts/check_opening_research_receipts.py)

In the real December 2 and 4 IEX captures, the last required XLF bar
arrived late at all twelve five-minute boundaries through 10:00.
Delays ranged from 52.585 to 228.635 ms. Those captures ended before
the 35-minute H2 warmup. The private `dec02-dec04-warmup-context.json`
receipt has SHA-256
`d30d82c5d8a47837be18aff21ae91c4b1d7861b844feae46b983a6975a7393e8`.

The extended synthetic IEX capture reproduced the complete H2 history
one microsecond after each scheduled boundary, with all three original
cutoffs missing their final minute. A second case received the final
minute at the cutoff and committed it one microsecond later. The two
views then disagreed at that cutoff. These observations leave the
registered strategy clock in force.

The private runtime replayed three previous reports and the new
scoped preflight. The loaded 10:53 a.m. Eastern job passed its
off-window launch check. Deployment receipt `20261206T064850879410Z`
has SHA-256 `2e94206133e67fff7509cda24b375526891c1f6d5b325ffe40c60980d11fe4b6`.
The market-hours H2 input result remains pending.

### E499. Surface the H1 deadline result in the opening report

The 10:53 a.m. Eastern research report now checks the independently
published H1 reconciliation. It prefers an audit begun during the
10:19 scheduled minute. It verifies that the audit was visible to
the report when it ran, then rebuilds the audit at the recorded time.
A late audit remains visible with a timing flag. The saved report
includes the H1 deadline result and the source audit digest.
[Opening research report](../scripts/check_opening_research_receipts.py)

All three integrated rehearsals verified the same opening quote
capture. The on-time decision passed. The late decision confirmation
and the missing audit each produced a retained report with exit code
3. A test also rejected an edited audit whose publication checksum
had been updated. The operational exit code reflects the H1 audit;
market-data coverage still appears in its own report section.
[Opening report tests](../tests/test_opening_research_receipts.py)

The December 11 job is loaded with the H1 audit scope and passed its
off-window launch. The private runtime also replayed three prior
reports without the new scope. Deployment receipt
`20261206T065341775480Z` has SHA-256
`dbb6f13360756ae46dab63ce0ba5f0cf90d4066319ae172b54b5ccd8839f1ee1`.
The December 11 market-hours report remains pending.

### E500. Rehearse full-window quote load against the decision deadline

The installed H1 reader verified and published a shadow decision in
9.423 seconds against a 218.8 MB synthetic quote checkpoint. With the
same checkpoint first visible at 10:01:44 a.m. Eastern, the reader
finished after the 10:01:45 deadline and recorded
`opening_cutoff_deadline_missed`. The post-capture audit reproduced the
decision and marked it `requires_review`.

| Checkpoint | Quote frames | Bytes | Elapsed from cold start | Deadline result |
| --- | ---: | ---: | ---: | --- |
| Repeated five-minute sample | 105,294 | 54,698,123 | 2.847 s | On time |
| Fourfold repetition | 421,170 | 218,790,413 | 9.423 s | On time |
| Fourfold repetition, one second remaining | 421,170 | 218,790,413 | 9.544 s | Processing finished late |

The fixture repeats the timing and messages of the verified December 4
IEX sample from 17:42 to 17:47 UTC over a synthetic 31-minute decision
window. It uses the existing synthetic opening bars and status frames.
Elapsed time includes startup, checkpoint verification, publication,
and confirmation on the installed runtime. The December 11 market run
will supply the actual opening workload and scheduler timing.

Private receipt `20261206T065807875202Z` has SHA-256
`93508f4b9b7a1a1dbf2e024d953a251cc340f229eb09763bfcbe3e9e8cba0dc2`.

### E501. Trace the collector-to-reader handoff in the opening report

The 10:19 a.m. Eastern H1 audit and 10:53 report now show when the
collector observed and published the cutoff, when the reader checked
for it, and the 10:01:45 decision deadline. If the checkpoint is
missing, the audit checks the matching capture manifest for a
publication error and binds the result to the manifest digest.
[H1 audit](../scripts/observe_opening_shadow_decision.py) · [Opening report](../scripts/check_opening_research_receipts.py)

The installed runtime replayed four synthetic handoffs. The on-time
checkpoint and the earlier audit format both passed. A checkpoint
published at 10:01:46 and a simulated checkpoint sync failure both
led to a saved abstention and operator exit 3. The former reported a
late checkpoint and the latter retained the collector error. The
opening quote archive still verified in all four cases.

The reader and opening report jobs are loaded for December 11. Both
passed an off-window launch. Private deployment receipt
`20261206T070454766651Z` has SHA-256
`d09a3efe45c3610626241713f32f34feed786a3b8cc28f4ebcc46b845d10f8b7`.
The market-hours handoff remains pending.

### E502. Preserve a conflicting execution receipt across restart

The synthetic execution journal now saves the first delivery that
reuses a fill or order-update ID with different event details. The
refused receipt stays separate from the committed order history.
An ordinary redelivery keeps the original availability time and
adds no receipt. A matching account snapshot cannot clear a recorded
conflict, and the shutdown status command withdraws an earlier flat
report when the conflict is discovered.
[Order journal](../src/tradingbuddy/research/synthetic_order_journal.py) · [Shutdown status](../scripts/check_synthetic_shutdown_status.py)

The regression test records the conflict at the same clock as an
earlier decision. Both readiness decisions still reproduce from the
evidence each had at the time. A separate offline drill killed the
writer immediately after the conflict committed. A fresh process
reopened the journal, found the same two admitted order updates, and
blocked a new decision with `order_receipt_conflict`.

Private drill receipt `20261206T071008021100Z` has SHA-256
`5f25e15886241d81379eaca5496234d0e23688d892d7e686037fac0bcd959131`.
The supervised paper-broker recovery drill is still pending.

### E503. Reconcile an explicitly rejected instruction after a timeout

A restart with an unresolved synthetic order still blocks a new
entry, even when the account reports no positions or open orders.
The journal can now resolve the instruction from an explicit rejection
that identifies the broker order, matches the client ID and order
terms, and reports zero fills. The gate then requires a matching
account snapshot from the rejection receipt time or later. A
contradictory acceptance or fill is recorded as a conflict and blocks
the run after restart.
[Order state transitions](../src/tradingbuddy/research/limit_rehearsal.py) · [Restart audit](../scripts/audit_synthetic_readiness.py)

The offline drill reproduced four decisions. An empty account after
a timeout and a snapshot taken before the rejection both stayed
blocked. The exact rejection plus a fresh matching snapshot cleared
the account gate. A contradictory fill then blocked it again after
reopening the journal. Chrome rendered the Rejection checkpoint and
Rejected order state at both 390 and 1,200 pixels.

Private drill receipt `20261206T071508766755Z` has SHA-256
`0cc3f0b6401924f0fe65ff583271ea84ccc95712f30b4183b6f45e6d4b0cbba8`.
Actual broker recovery remains for the supervised paper drill.

### E504. Detect a missing or unfinished opening report

The opening report publisher now saves a start receipt before it
checks the archives and a completion receipt after it publishes the
report. A separate local job checks the first visible attempt. It
distinguishes a missing start, an unfinished or late attempt, and a
published report with required sections that need review. It checks
the receipt hashes and replays the archived report at the publisher's
original clock.
[Opening report publisher](../scripts/check_opening_research_receipts.py) · [Operator check](../scripts/watch_opening_research_receipts.py)

The private runtime distinguished an absent publisher from a process
killed immediately after publishing its start receipt. Two synthetic
published reports both verified the opening quotes. The report with
an on-time H1 decision exited zero, but the operator check still
flagged its missing research sections. The late H1 case kept its
separate review status. Three earlier saved reports also reproduced.

Both publishers and the operator job passed their off-window launch
checks. The operator job runs at 10:52 a.m. Eastern December 7–10 and
11:00 a.m. December 11. Its output stays local to the Mac. Private
deployment receipt `20261206T072058909674Z` has SHA-256
`fabc899fe673e0a68ff38c7b08230ad6ecda5c10f52a4520d3fdbd6764757835`.
The market-hours results remain pending.

### E505. Measure when H1’s exact bar inputs become available

The December 11 report now checks XLF’s first 30 opening bars and the
two completed bars used at each H1 crossing check from 10:01 to 10:15
a.m. Eastern. It records missing minutes and the first clock at which
all required bars were observed. Local receipt and disk commit are
reported separately. A gap between the range and the crossing pair
can leave H1’s inputs complete while breaking H2’s continuous history.
[H1 rule](../src/tradingbuddy/strategies/opening_range.py) · [Input timing audit](../scripts/opening_reference_windows.py)

Across the verified December 2 and 4 IEX captures, all 120 XLF and
SPY opening bars arrived after their nominal closes. Local delays
ranged from 22.452 to 327.072 ms. XLF’s bar that closed at 10:00 arrived
98.831 ms later on December 2 and 224.659 ms later on December 4.
Both captures ended before the first H1 crossing minute completed.

In the extended synthetic capture, the first H1 inputs were complete
at 10:01:00.000001, within the 10:01:45 observer deadline. The audit
retained the unavailable result at 10:01, and the saved abstention
reproduced. The December 11 publisher and operator check are loaded
with the new audit scope. Three earlier reports still reproduced.
Private receipt `20261206T072526442888Z` has SHA-256
`0e49d4b896d2022063288376ecb62ac3462d1b34837e5ffc7f809c3623cb2f53`.
The market-hours H1 result remains pending.

### E506. Release settled cash one confirmed sell fill at a time

The synthetic journal can now require a settlement receipt for each
sell fill. It verifies the fill and broker order IDs, net proceeds,
due date, and the time the release became visible. Dated proof for
one fill releases only that fill’s proceeds. A carried credit without
a matching fill remains pending even when it has the same amount and
settlement date. The remaining credits and settled balance must still
match an independent account snapshot.
[Account reconciliation](../src/tradingbuddy/research/synthetic_order_reconciliation.py)

The restart drill began with two $100 sale fills and a separate $100
carried credit. It sized zero shares before either sale settled and
blocked a claimed cash release without a receipt. It sized one share
after the first confirmation and two after the second. The carried
$100 stayed pending. A separate process reproduced all four checks.
Private receipt `20261206T073100093803Z` has SHA-256
`f5fe721c7a484460f550c03da703ccbec8a919cac913b3786ea612cc8eced744`.

IBKR documents execution and order IDs with a settlement date in its
trade-confirmation export. Its Statement of Funds exposes trade and
transaction IDs for the cash ledger. The TWS settled-cash feed reports
currency totals by date and describes future values as cumulative.
These fields suggest a way to reconcile executions, cash movements,
and the current balance. An authenticated account observation must
still show when the credited proceeds actually became spendable.
[IBKR trade confirmation fields](https://www.ibkrguides.com/reportingreference/reportguide/trade%20confirmation%20configuration.htm) · [IBKR Statement of Funds](https://www.ibkrguides.com/reportingreference/reportguide/statement%20of%20fundsfq.htm) · [IBKR settled cash updates](https://www.interactivebrokers.com/docs/tws-api/doc/accounts/updates#settledcashbydate)

### E507. Reproduce the current USD settlement balance from IBKR callbacks

The offline reader checks the pinned account and waits for its account
download to finish. It requires the first dated balance to match the
current Eastern date and keeps later cumulative balances separate. For U.S.
equities it defaults to the securities balance and requires the
explicit USD callback. The account aggregate must be requested
explicitly. A reset or disconnect invalidates the download until a
fresh subscription completes.
[IBKR account updates](https://www.interactivebrokers.com/docs/tws-api/doc/accounts/updates) · [Callback audit](../scripts/audit_ibkr_cash_updates.py)

The rehearsal replayed the provider’s published numeric balance example
inside synthetic callbacks. The prior balance stayed hidden before the
download completed, during a reset, and after disconnection. The next
complete download restored the current value. The stale copy also stayed
unusable after the calendar advanced. The read-only audit records when
the balance first became visible and hashes the callback prefix.
Private receipt `20261206T073502584622Z` has SHA-256
`6d44881055ba5aaf505e2fff22038e82a6783f2c357d95ffb1b9ea7a21c4ab0e`.

The current balance is one piece of the broker evidence. The cash
account type, order reservations, and release of individual sell fills
remain to be verified against an authenticated account observation.

### E508. Prepare the opening check for an independent observer

The Mac’s scheduled operator check now saves a compact export of its
first result for each session. The export contains the outcome, known
reason codes, clocks, and the hash of the saved local report. Detailed
diagnostics and market data stay in the private archive. A standalone
receiver can pull the export over SSH using an existing trusted host
key. It distinguishes an unavailable source, a missing result, and a
result that fails verification.
[Mac operator check](../scripts/watch_opening_research_receipts.py) · [Independent receiver](../scripts/opening_operator_delivery.py)

The local transport rehearsal reproduced all three distinctions and
verified that the received hash matched the retained Mac report. The
scheduled Mac job passed an off-window launch with export enabled for
December 7–11. The Pi answered at its known address, but rejected the
Mac’s SSH authentication. Receiver installation and on-device
delivery therefore remain unverified.

Private deployment receipt `20261206T074200155965Z` has SHA-256
`55c9699cc9795a349fceeb2d3dc5713015506a5b4c920ba9de938e35663efc73`.

### E509. Check for an IEX quote after the H1 bar commits

The December 11 report now checks whether the collector received an
unambiguous two-sided XLF quote after all required H1 bars were
committed. Both the exchange event and local quote receipt must be
strictly after the last bar commit. The check stays on the same
subscription through the 10:01:45 observer deadline and records the
quote frame hash, waiting time and spread.
[Quote handoff audit](../scripts/opening_quote_handoff.py)

The 45-minute archive records quote receipt times but lacks per-frame
quote disk commit times. The audit shows what reached the collector
and when. The saved H1 decision continues to use its original cutoff.
In rehearsal, a quote received at 10:01:04 appeared in the audit, and
a quote received at 10:01:46 did not. Both cases reproduced the saved
10:01 abstention. A real December 4 IEX quote arrived 33.106 ms after
the fixed 17:44:30 UTC preflight anchor. That preflight measured quote
receipt timing alone.

The December 11 publisher and operator check are loaded with the new
scope. The prior H1 input report also reproduced. Private receipt
`20261206T074714858234Z` has SHA-256
`16dc3b76d18f6c3cef2e0ac6ea125c70e230058a7d52367fe772f5e0d9180ac1`.
The real opening quote handoff remains pending.

### E510. Verify a later H1 quote from a separate process

A separate reader now starts at 10:01 a.m. Eastern on December 11.
It uses the published H1 checkpoint to read the quote archive after
the nominal cutoff. It checks that it can read and sync the required
XLF bars, then accepts a two-sided quote whose event and receipt clocks
are later than the bar read-back. The observer saves the input and
quote hashes and reads its own published observation back. The
opening report verifies those hashes against the completed capture
and its original bar commit and subscription records.
[Independent quote reader](../scripts/observe_opening_h1_quote_visibility.py)

In a synthetic rehearsal, a separate writer exposed a partial quote
frame and then delivered its terminator. The reader waited for a
complete frame, read and synced it at 10:01:04.203302, and confirmed
the observation at 10:01:04.204646. The finished archive reproduced
the observation, and the operator report showed `verified_on_time`.
The earlier report with collector-only quote timing also reproduced.

The independent reader, opening report, and operator check passed
off-window launch checks. Private deployment receipt
`20261206T075506716162Z` has SHA-256
`498b07c600f8327b2aefafb7c19d5f0149ea48cb68011336ed3fa0d76dac2822`.
The market-hours observation remains pending.

### E511. Re-request the first four active quote tapes

Alpaca returned a byte-for-byte match for all 29 pages in the archived
December 1–4 XLF SIP active windows. Each new receipt records the
December 6 retrieval and the exact page hash. The original tape and
manifest files were preserved. Their original receipt and publication
times remain unknown. These matches establish that the archive can be
reproduced. The December 11 capture will test what a separate process
can actually read during the H1 decision window.
[Recheck command](../scripts/recheck_huber_active_receipts.py)

Through December 4, the forward archive passed checks for 10 of 10
daily symbol snapshots, 15 of 15 calendar quote windows, and all four
due active quote tapes. The approved XLF/SPY historical replay inputs
also reproduced 129,360 paired minutes across 334 exploration sessions
and 32,370 paired minutes across 83 validation sessions. This audit
measured source integrity and coverage.
[Observer operations](../reports/v1-forward-observer-operations.md#independent-verification-of-the-first-four-active-xlf-tapes)

### E512. Reconcile reported fills before confirming a cancellation

In the offline restart rehearsal, a broker-bound cancellation reported
one filled share before the individual fill reached the journal. The
old check accepted a snapshot showing zero shares and no open orders.
The recovered-account and shutdown checks now block on missing fills
reported by the cancellation. A closeout decision also waits for all
reported entry fills. The journal applies each late receipt at its
observed availability, and the shutdown check then requires a fresh
account snapshot. In the rehearsal that snapshot showed one share
still held and shutdown reported unresolved exposure.

When the cancellation and individual fills give irreconcilable share
counts, the journal retains the contradiction across restart in either
receipt order. Older fixtures with no reported fill count still use
their individual fill receipts and independent account snapshot. This
was exercised with synthetic receipts. The supervised Alpaca drill is
still pending.
[Order recovery regression tests](../tests/test_synthetic_order_journal.py)

### E513. Separate late publisher completion from late market inputs

The operator check uses its scheduled start as the publisher completion
deadline. In the rehearsal, a report completed one microsecond after
that deadline was absent at the scheduled check. A check started later
could reproduce it and labeled the publisher late. Completion at the
deadline itself passed. A publisher that completed on time could still
report a late SIP candle or late confirmation of the independent H1
quote observation. The redacted export preserves these distinctions.

The updated Mac job retained all five December 7–11 triggers. Its
off-window launch exited zero and read-only preflights for December 7
and 11 both returned pending. Private deployment receipt
`20261206T080816251880Z.json` has SHA-256
`4f2e8981ee3dc6dbde538a7206a2a98ccbd5f498b90a8672271db843f17317f1`.
The market-hours checks and Pi delivery remain unverified.
[Operator check](../scripts/watch_opening_research_receipts.py) · [Independent receiver](../scripts/opening_operator_delivery.py)

### E514. Deliver the opening check to SV Pi

The Mac can authenticate to the Pi with the existing SSH key. The
reverse connection is refused, so the Mac now pushes only the redacted
operator export. The Pi verifies the digest, records when it received
the bytes, and keeps that first clock when the same export is retried.
Its independent systemd timer checks after the two-minute delivery
window. A Pi check can flag a missing result even if the Mac is offline.

A synthetic result sent over the authenticated connection matched
the retained export hash. The on-device rehearsal used disposable
inboxes and checked missing, on-time attention, and late arrival, plus
deduplication of a retry. The Mac's five scheduled triggers were
preserved and the Pi timer is enabled and active. The first check is
December 7 at 10:54 a.m. Eastern. Market-hours delivery and human alert
delivery are still pending.

Private deployment receipt `20261206T081446054773Z.json` has SHA-256
`16fc9eaab7d112f07d05fe5d1c68ad7b3b4a24ef60fbf3a92a59b7e374937bf4`.
[Pi receiver](../scripts/opening_operator_delivery.py) · [Operator runbook](../reports/v1-forward-observer-operations.md#opening-report-operator-check)

### E515. Catch up on missed Pi checks

The Pi service now checks every due session without a saved check.
It keeps the first result with the scheduled and actual check times.
If a delivery arrives afterward, the inbox records the arrival and the
first check stays on disk. The service flags a check after its own
scheduled minute even when the export had arrived on time.

On the Pi, a separate persistent systemd timer was stopped through
its scheduled instant and restarted afterward. It ran the checker
against two older synthetic sessions and a future session. The
checker recorded the first older report as missing and the second as
received, flagged both delayed checks, and left the future session
pending. After a late delivery, a fresh read showed the arrival and
the saved missing check was byte-for-byte unchanged.

The updated Pi service passed its off-window launch. All five market
triggers remain loaded, with the first due December 7 at 10:54 a.m.
Eastern. Private deployment receipt `20261206T081919649980Z.json`
has SHA-256 `ab881e65abdb7f6fb1118e85386297995ec2f38b3f88265c4a1f57bd95fcc4e2`.
[Operator runbook](../reports/v1-forward-observer-operations.md#opening-report-operator-check)

### E516. Check a claim against the exact release field

TradingAgents can point a tool at a specific field in an earlier
result. The Researcher now has a read-only command that checks one
structured CPI or FDIC claim at a named cutoff. Each citation identifies
the release edition and exact field, with the receipt checksum and
availability time. A supplied citation set must match the fields that
resolve the claim. The result distinguishes support, contradiction,
conflict, and insufficient evidence.
[TradingAgents field references](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/src/tools/references.ts) · [Release claim checker](../scripts/verify_release_claim.py)

Seven checks against the retained publisher evidence reproduced the
cutoff and field distinctions. The October core CPI change of 0.3%
became supported at the local audit's publication instant. A citation
to the index level in the same snapshot failed the citation check.
The FDIC Q2 2025 overview initially contradicted an increase of one
basis point. Once the dated press release and briefing were visible,
the checker returned a conflict with the opposing direction fields.
The margin level was independently checkable.

The tool covers registered CPI and FDIC fields. Researchers can use it
to check a specific numeric or directional statement before citing it.
The check uses the archived local clocks. The historical intraday
publication times remain unknown.

```sh
uv run python scripts/verify_release_claim.py --edition 2026-10 \
  --cpi core 2026-10 monthly_change_percent --expected 0.3 \
  --as-of 2026-12-06T04:59:46.087054Z \
  --cite '2026-10/vintage-core#core/2026-10/monthly_change_percent'
```

Private rehearsal `20261206T082343085137Z.json` has SHA-256
`b28705ec8c014d19ac00e6302f26049981d8d5c1348a035c9409b0084dca16b6`.

### E517. Withhold IBKR cash through broker reconnects

IBKR distinguishes a broker-server interruption from an API socket
closing. The cash audit now reads both types of notice and also
recognizes an ended or rejected account subscription. A restoration
notice alone leaves the cash unavailable. The audit requires a new
pinned subscription and account download with a current USD securities
balance. Market and historical data-farm notices leave the cash
check alone.
[IBKR error codes](https://www.interactivebrokers.com/docs/tws-api/doc/error/codes) · [IBKR account updates](https://www.interactivebrokers.com/docs/tws-api/doc/accounts/updates)

Nine command-line checks replayed a synthetic callback stream around
the broker's documented balance example. The prior balance was
available one microsecond before the interruption and withheld at the
interruption. A later buying-power update, a restored connection, and
a completed download containing the base-currency alias each left the
cash unavailable. An explicit USD balance in the new download restored
the observation. A subsequent subscription cancellation withheld it
again.

Private rehearsal `20261206T082803602099Z.json` has SHA-256
`87e9453e85954a57585bbd7f43f84d977176ad8f27dcb8860a300dd97c2c677d`.
An authenticated cash-account observation and proof of order reserves
and sale settlement remain pending.
[Offline callback audit](../scripts/audit_ibkr_cash_updates.py)

### E518. Gate the forward summary on verified market data

The final summary now verifies the exact provider pages, bar grid,
receipt clocks and replay input checksums before showing the strategy
results. The previous preview could display results after a mismatch,
and the same warning could be written into the final Markdown. The
preview now identifies the suspect date and symbol, and the scheduled
publisher stops before writing the file. An identical retry preserves
the original publication.

The deployed preview returned pending, and a direct publication attempt
exited 2 while the registered window remained open. The follow-up job
exited 0 while waiting, and all 22 Huber registration hashes still
matched the checkout. Private deployment receipt
`20261206T083059669601Z.json` has SHA-256
`ffc9b65d58046d7d9630eec60ae6f57378bdc0eab4fe47db5ec090f27685274e`.

In scratch storage a process killed before publication left the final
path absent. A process killed after publication left a complete file
and the retry retained the same inode. Both retries exited zero. The
crash rehearsal receipt `20261206T083125825809Z.json` has SHA-256
`b7f9c7dd3932270d9f538ff2c8fff89529ea2bf4da8dde4cc9aa06507e172a01`.
The registered forward outcome remains pending.
[Final report verification](../reports/v1-forward-observer-operations.md#verify-the-snapshots-used-by-the-final-report)

### E519. Measure spread and displayed depth in the XLF active interval

Rebuild the same December 1–4 SIP tapes and sample the latest event
within each second of 10:01–10:30 a.m. Eastern. Of 6,960 seconds,
6,936 support a spread and 6,897 support unambiguous depth. There
were 39 seconds with price agreement and ambiguous displayed books,
and 24 with no update. All 240 first-minute seconds supported a
spread. The median spread across each full interval ranged from
1.740 to 1.777 basis points. Among the unambiguous depth samples,
each session's minimum displayed ask was 100 shares. The 10th
percentiles ranged from 4,800 to 8,800 shares.

These are historical quote conditions for reviewing the execution
assumptions. The original local receipt times, queue position, and
broker fills remain unknown. The diagnostic follows the registered
window and leaves the replay assumptions frozen.

The private `displayed-liquidity.json` under the December 4 audit has
SHA-256 `001d8ff324145179175a2d6ca667a5a2abf1581b01e16237463a3c3d2bc691ee`.
The earlier coverage report retained its original digest.
[Daily quote conditions](../reports/v1-forward-observer-operations.md#active-interval-sip-quote-coverage-by-event-time)

### E520. Compare XLF quote conditions at midday and near the exit clock

Use the four December 1–4 sessions already inspected for entry quote
coverage. Take five-second windows starting at noon and the registered
15:53 exit-decision clock, and read the existing 15:55 windows. The
calendar selects the samples independently of any decisions or fills.

The collection saved eight new SIP snapshots and verified all twelve
windows against the original provider responses. Every one of the 60
sampled seconds had one unambiguous latest two-sided book. Median
spreads were between 1.744 and 1.772 basis points. The minimum sampled
bid size was 800 shares at noon on December 4. The smallest bids in
the later windows were 33,800 shares at 15:53 and 16,700 at 15:55.
Each window covers five seconds. The samples leave continuous midday
stop coverage and fills unresolved.

Read-only replay reproduced the new report. The private calendar plan
SHA-256 is `99be8a9dcb7f4a741f5a5979de35d6c3837aa92bcf0ea7ca0659b0e9320afadb`.
The private `quote-context.json` SHA-256 is
`3aa17a526bb683618146f2acfb0e042ef04aed1bb42ce0ac1b60ba328f994c5e`.
[Calendar-selected quote comparison](../reports/v1-forward-observer-operations.md#calendar-selected-exit-quote-comparison)

### E521. Check paper account evidence at the H1 cutoff

A separate job begins a GET-only check of the pinned Alpaca paper
account at 10:00 a.m. Eastern on December 11. The opening report
records whether the redacted receipt was visible by 10:01. A result
published after that cutoff contributes its publication clock and
digest, while its account details stay outside the cutoff view. The
timing check leaves cash-account eligibility unverified.

In rehearsal, publication exactly at the cutoff was visible. The
same account response published one microsecond later was missing at
the cutoff and classified as late at the later read. An interrupted
publication resumed from the original bytes and received its actual
recovery clock. The report replay reproduced the account section and
an earlier report without it.

The after-hours preflight verified the same pinned account twice,
with no positions, orders, or fills. Alpaca returned buying
power and omitted settled cash on those reads. The collector, summary,
and operator jobs passed off-window launches. The December 11 account
observation is pending.

Private preflight `20261206T084246978988Z.json` has SHA-256
`7bcdfecb847377e91553490a222858aa791b04cdca85130c5ba0946275dba255`.
Private deployment receipt `20261206T084346501197Z.json` has SHA-256
`504adeaac13ed9ea128f1219cc73878f35fe1b11df3f745105df6311f96dc931`.
[Paper account recorder](../scripts/observe_h1_paper_account.py)

### E522. Halt on a second broker acceptance for the same client order

In rehearsal, a second acceptance carried the same client order ID and
validated order terms with a different broker order ID. The first order
had already been canceled and the account had been checked as flat.
Previously the second acceptance failed with a generic activation error
and left no durable conflict. The journal now records the refused receipt
at its availability time. A receipt with a different client order ID
failed validation without creating this conflict.

An independent timeline replay recovered the refused receipt. Earlier
cutoffs still reconstruct the original account state. The readiness
audit verified the evidence and showed readiness move from `ready` to
`blocked`. The independent shutdown check reported `account_unverified`
after reopening the journal. Redelivery preserved the first conflict and
its original time. These checks used synthetic broker receipts. The
supervised Alpaca recovery drill remains pending.

Private `second-broker-order-vw5jhxtm/rehearsal.json` has SHA-256
`df5eee4dc7ccc090eeeeca4931244dcf8e75cd7b15cb9b69e6bbab90bd10884c`.
[Journal recovery test](../tests/test_synthetic_order_journal.py)

### E523. Reconcile fill totals reported separately from cancellation

The recovery journal used to discard a follow-up to a cancellation
before checking its cumulative fills. If the original report gave no
fill count, a later report for the same broker order and cancellation
time can now supply that count. When this count says a fill is missing,
the next account check blocks until the individual fill arrives. The
replay then shows the shares still held and the unfilled remainder
canceled with zero reservation. The later report only affects cutoffs
where it was available.

If two explicit totals disagree, the conflicting receipt survives a
restart and blocks entries through the readiness gate. The standalone
shutdown status command exits 3 with `account_unverified`, even if a
previous check found the account flat. A report for a different broker
order ID does not change the verified order or latch this conflict.
The independent timeline, readiness audit, and operator status outputs
are in private `cancel-fill-total-zonqzbrz/rehearsal.json` with SHA-256
`8860bcb44f8559712bc6f0c827a197b77b451cd1b6295ec532a45f0ee36c552c`.
[Recovery operations](../reports/v1-forward-observer-operations.md#a-conflicting-order-receipt-across-restart)

The separate paper-drill worktree also passed a fresh local fake-broker
run at `0d553ca`. The supervisor withheld the acknowledgment and killed
the executor after observing a one-share partial fill. Three fresh
processes agreed on one share filled and one outstanding with entries
blocked. The independent broker database recorded one submission. The
supervised Alpaca drill remains pending. Private receipt
`fake-partial-fill-6rkhg7gn/supervisor.jsonl` has SHA-256
`c0adf5aee66e6afac66ab4a1ea7c0c427e42e9ea5e2999c31d704358f8d03904`.

### E524. Capture a pinned IBKR settled-cash download

Added a read-only recorder for a local Trader Workstation or IB Gateway
session. It waits for the API handshake and the managed-account list,
then starts one account download only if the expected full account hash
matches uniquely. It stores locally timestamped cash and account-health
callbacks privately. The redacted manifest records the callback hash,
SDK version, request window and audit outcome.
[IBKR handshake](https://www.interactivebrokers.com/docs/tws-api/doc/connectivity/verify-api-connection) · [Account update contract](https://www.interactivebrokers.com/docs/tws-api/doc/accounts/updates) · [Capture command](../reports/v1-forward-observer-operations.md#inspect-an-offline-ibkr-cash-update-capture)

Nine SDK test-double runs verified both handshake orders, absent and
ambiguous account IDs, an unexpected callback account, a disconnect,
an unready account, wrong currency and a missing API handshake. The two
successful captures replayed in a separate offline audit process. A
standalone attempt with the SDK absent exited 3 before creating a capture.
Private `read-only-sdk-boundary-a8tob4df/rehearsal.json` has SHA-256
`2fea79868c1b4332c4bcf29ebee41c7b23edf131bac17663d6159d6b666e6e86`.

The local TWS and IB Gateway default TCP ports were closed and the
TradeStation simulator connection variables were absent. An actual
IBKR download still needs an authenticated read-only session with the
account pinned. IBKR describes `AccountType` as the account structure
and `TradingType-S` as an account-type field without listing the values
in this contract. Cash account classification, order reserves and the
release of actual sale proceeds all need separate evidence.
[IBKR account value keys](https://www.interactivebrokers.com/docs/tws-api/doc/accounts/updates)

### E525. Measure the wait for both opening minute bars

Replayed the four regular sessions from December 1–4 using native
opening-capture verification. December 2 and 4 each had 30 original IEX
bars per symbol. The other two dates had no full-opening capture. For
each minute, use the later local availability time of the XLF and SPY
initial bars. All 60 observed pairs became available after their own
minute close. Both captures had 29 of 30 bars per symbol at 10:00 a.m.
Eastern.

| Session | Median pair delay | Slowest pair | Final pair |
| --- | ---: | ---: | ---: |
| December 2 | 116.355 ms | 207.468 ms | 98.831 ms |
| December 4 | 187.310 ms | 327.072 ms | 224.659 ms |

The December 4 live cutoff receipt independently verifies a committed
prefix of 29 bars per symbol. Neither full capture retained individual
frame commit clocks. The final-pair delays above measure local frame
receipt. The fixture distinguishes a final pair received exactly at
cutoff from the same pair committed one microsecond later.

Keep the registered 10:00 decision cutoff. Collect the same timing
evidence from the next scheduled full-opening captures before assessing
any separately registered delayed-entry clock. Two observed sessions
establish that abstention was correct on those dates. The distribution
of future arrival times remains unmeasured.

The independent read reproduced the saved report and withheld it one
microsecond before publication. Private
`2026-12-01--2026-12-04-20261206T090106703813Z.json` has SHA-256
`7d606b39970af44b4ee526faab60a8d226a54c94cae240ca9e49d608d23a402b`.
[Arrival audit](../scripts/audit_iex_opening_arrival_delays.py)

### E526. Bind the independent H1 quote to its connection

The December 2 and 4 full-opening IEX captures subscribed to bars
without quotes, so they leave the bar-to-quote timing unobserved. The
prospective December 11 check uses the 45-minute capture that includes
quotes. Its independent reader previously used only the connection times
in the 10:01 checkpoint. That left it unable to identify a replacement
connection until the completed archive became available.

H1 quote frames now carry the subscription receipt time of the
connection that delivered them. The collector flushes new frames during
the existing 45-second reader window so the reader can sync the quote
while capture is still running. The reader checks the connection marker
against the published checkpoint. A different connection or missing
marker cannot confirm quote visibility. The final replay checks the same
evidence against the completed connection timeline.

The writer fixture confirmed the frame was visible before any final
manifest existed. Reader fixtures confirmed a quote from the expected
connection, preserved the late-sync outcome, and withheld confirmation
for both a replacement connection and missing provenance. The staged
scripts passed all 19 related checks. Four Mac jobs kept all eight
calendar triggers and passed off-window launches. The market-hours
observation is pending.

Private `opening-h1-quote-connection-v1.944kl2yy/deployment.json` has
SHA-256 `35ae4b55e0bf9ac617772fdb690992ef1a8ad81c0a7c476098ec4d85073ea82e`.
[Independent quote reader](../scripts/observe_opening_h1_quote_visibility.py)

### E527. Compare paper quote limits and measure the IEX heartbeat cadence

Use the existing paper drill's two-second quote age and ten-basis-point
spread limits as a reference. At each one-second boundary, replay the
latest usable IEX book and compare both limits jointly. A quote must have
positive sizes and usable prices before it can enter the comparison.
This uses the existing clock and windows and measures input availability.
[Paper drill source](https://github.com/hoverdart/TradingBuddy/blob/0d553cae7d4ad773fdbf13dec4c94e9b1c5aab49/drills/recovery.py) · [Quote conditions audit](../scripts/audit_iex_quote_market_conditions.py)

| December 4 XLF window, Eastern | Pass both | Age only | Spread only | No usable book |
| --- | ---: | ---: | ---: | ---: |
| 11:10–11:11 | 58 | 0 | 0 | 2 |
| 12:42–12:47 | 283 | 2 | 0 | 15 |

The unusable books were conflicts. An independent replay from the raw
frames matched every count for XLF and SPY. The original conditions
receipt reproduced byte for byte. The companion report is now scheduled
for December 7–11, with all five triggers retained and an off-window
launch verified. The opening limits still need market-hours evidence at
the opening clock.

The installed IEX collector recorded four confirmed Pongs on one
authenticated off-hours connection. The three inter-reply intervals
were 19.999806, 20.001289 and 20.001794 seconds. There were no market
frames. Across those intervals, 24.999% of elapsed time was within
five seconds of the latest reply. The paper drill's five-second limit
checks a REST broker clock timestamp. Applying it to this WebSocket
reply age would block most of a normally responsive interval. The live
heartbeat limit still needs its own definition and market-hours evidence.
[WebSocket keepalive cadence](https://websockets.readthedocs.io/en/latest/topics/keepalive.html)

| Private receipt | SHA-256 |
| --- | --- |
| `regular-dec04-paper-quote.json` | `3decd2a376850b053afa86c61bdaa78334f5001f3c4bc9250830a65730872256` |
| `iex-quote-paper-reference-v1.8n7f2t4d/deployment.json` | `d05d53c59222cb2bdb3a51cf70fd166657afcd65c1785722f7fccd17b9cad804` |
| `iex-keepalive-cadence-preflight/20261206T091145992798Z.json` | `baea07c9f4b8769fd69da075b730eb0e105c355430d494e69deac32a4e47854b` |

### E528. Check for an initial IEX status before the opening subscription

IEX's native TOPS specification describes a premarket broadcast of
each security's trading and operational halt status. The TOPS SNAP
specification also includes the latest available status fields and a
snapshot sequence number. A direct-feed implementation would need a
valid snapshot and continuity into the subsequent updates. Alpaca
documents the event schema without a guarantee that its IEX WebSocket
relays the initial broadcast. Nasdaq's public notice feed can add halt
context. An empty notice board gives no positive status evidence.
[IEX TOPS and TOPS SNAP specifications](https://www.iex.io/resources/trading/market-data) · [Alpaca status messages](https://docs.alpaca.markets/us/docs/real-time-stock-pricing-data#trading-status) · [Public notice evidence](reviews/2026-12-04-exchange-status-rehearsal.md#current-public-halt-notices-and-their-receipt-times)

The new read-only observer keeps one XLF/SPY IEX subscription from
7:20 through 8:05 a.m. Eastern, spanning IEX's 8:00 premarket start.
It stores the raw status frames and local receipt times, reporting
silence separately from a failed connection. Fixtures covered an
explicit trading-status message, silence and a disconnect. A frame
received after the deadline stayed outside the capture. The decoder
also rejected modified frame bytes.
[IEX trading hours](https://www.iex.io/resources/trading/trading-hours-holidays) · [Probe](../scripts/probe_iex_premarket_status.py)

An authenticated 15-second off-hours run verified the subscription and
received no status messages. The installed interpreter reproduced it
from the saved archive. The December 11 job passed an off-window
launch, and the existing AC assertion covers the observation window.
The native sample download returned HTTP 401. The market-hours
broadcast and direct-feed entitlement remain unverified.

| Private receipt | SHA-256 |
| --- | --- |
| `public-source-check-8l4tw78s/source-check.json` | `b4b608cc955f3091c75e9057bc2c1c72080bf72b4ee8c6ca910ab5f5641c6c` |
| `20261206T091558819734Z-ytf1jf3d/status-observation.json` | `d5eaf7ce0a0e50f8164758d219a44dbd3b00397b76f11ceee787edb1871d8bb6` |
| `iex-premarket-status-v1.35jxdmlc/deployment.json` | `902ebafad774f2c717cc9d8f5ed5f7d56de2f8c27c8ca635ef0d74602bb23d30` |

### E529. Join the December 11 evidence at the original clocks

The scheduled report now shows the decision result and abstention
reason, first complete XLF input commit, independent quote read-back
deadline and result, and paper-account publication status together.
The premarket observation retains its separate subscription and
publication time. The quote-limit comparison is labeled as a later
replay of locally received quotes. Both are independently reconstructed
from their archived inputs and bound by the retained report hashes.

A premarket report published one microsecond after the decision cutoff
supplies its publication time and digest while its symbol observations
stay outside the cutoff view. The quoted limits and cash-account
eligibility preserve their unreviewed and unverified statuses. The
rehearsal also returned operator attention when the scheduled publisher
omitted the required readout, when the item needed review, and when
saved quote evidence was altered.

The staged bundle passed 96 relevant tests. The 10:53 publisher and
11:00 operator check passed off-window launches with all six existing
calendar triggers preserved across December 7–11. The installed
preflight showed the December 11 sources as pending and reproduced
the earlier regular-session quote comparison. The live session still
has to supply its own evidence.

Private `opening-h1-cutoff-readout-v1.6fh3zcy9/deployment.json` has SHA-256
`ca19573d64fe9aa579c031bc4ec3361ca1b34a281d8abed7df4f1f833b604452`.
[Opening report](../scripts/check_opening_research_receipts.py) · [Operator check](../scripts/watch_opening_research_receipts.py)

### E530. Require terminal state in the frozen validation evidence

A copy of the saved validation report still passed the CLI after the
processed-session count, halt flag and unresolved-position flag were
removed from a halted scenario. All three fields are now required for
the current evidence format and must have their original JSON types.
The execution-only verifier checks unresolved exposure against the
fill ledger and requires an unresolved position to halt the scenario.
The source verifier reconstructs the session count and halt verdict
from the approved minutes. Earlier formats can still verify the fields
they retained.

The altered validation report now exits 2 before source access. The
separate read-only input audit verified 129,360 XLF bars across 334
exploration sessions and 32,370 bars across 83 validation sessions.
That process opened only the manifest and normalized page for each
selected split and refused order submission and strategy startup.

The guarded source audit also verified the 32 scenarios in each original
report, including all 64 unresolved-position flags. It read the selected
approved manifest and bar page for each split. No new scenario evaluation
ran. Private `phase2-terminal-evidence-b71t_27v/handoff.json` binds both
verification receipts and the committed validation summary. Its SHA-256
is `83b36a88dc53c26fa65c0be3db5d0e0d3116a6be82ae38eae5a61bf388a889c5`.

The committed validation summary concludes that the frozen H1 and H2
results do not support promotion. The replay approval covers exploration
and validation. The final holdout remains outside that approval.
[Frozen protocol and validation summary](../reports/phase-2-replay-protocol-draft.md#approval-and-verification)

### E531. Verify the final forward verdict before publication

The forward publisher already checked that the result files used the exact
archived SIP snapshots. It could still print an incorrect stored verdict.
The publisher now checks each verdict against the registered gate, matches
closed trades to unique exchange sessions in the study, and checks unresolved
exits against the event ledger. The signed-volume comparison requires the
same controls and the registered strict improvement over the combined model.
Scratch tests rejected a premature pass, a trade outside the study, an
unresolved exit missing from the terminal state and different controls.
The installed preview returned pending. A direct publication attempt
exited 2 and created no file while the study is open. The deployment
receipt `forward-report-gates-zmmr5jt5/deployment.json` has SHA-256
`cfed1628a2e7a538db1cdaaf166d359c8e2ab5c23865d1061d91e02c0a7f5e3d`.

The live IEX readback independently found 29 of 30 opening bars per symbol
at 10:00 a.m. Eastern on December 2 and 4. The first complete receive grids
were 98.831 ms and 224.659 ms late. December 3 had no verified full-opening
capture in this audit. The final SIP report now states that time-of-decision
bar and quote evidence is required separately for paper readiness.

The pinned Alpaca paper account passed the read-only identity, permissions
and empty-book checks on December 6. The broker showed the session closed
and reported December 7 at 14:30 UTC as the next open. In a temporary fake
broker run, the supervisor killed the executor after a partial fill and
reconciled one submission with zero duplicates. The supervised broker drill
still requires an operator in a foreground terminal during the regular session.
[Final report verification](../reports/v1-forward-observer-operations.md#verify-the-snapshots-used-by-the-final-report) · [Broker readiness](../reports/v1-forward-observer-operations.md#read-only-paper-account-check)

### E532. Keep an IEX outage visible at the H1 decision cutoff

In a synthetic 45-minute capture, the first IEX connection failed one
millisecond before 10:01 a.m. Eastern and its close finished one
millisecond after. The collector previously recorded the error after
teardown. It now records it when the capture sees the failure. The
saved cutoff showed no active subscription, XLF quote or transport
reply. The completed manifest still recorded the new connection.

The new shadow record also blocks an entry if a reconnect completed
before the cutoff and fresh inputs made the connection look healthy.
The continuous opening subscription is checked separately from the
latest quote, exchange status and keepalive reply. The original
decision scopes still reproduce at their original deadlines. This
rehearsal did not use a live feed or send an order.

The December 11 collector, shadow reader, reconciliation, and opening
report now point to the new runtime copies. The four affected jobs
imported successfully and were loaded with their original calendar
entries. Private `opening-h1-continuity-v4-in7n9co1/deployment.json`
has SHA-256
`ec56bed7dd7f2f1700d191bfe2f6cbcb5593d205f4defe71c70174028ca25775`.
The market-hours observation is still pending.
[Shadow observer operations](../reports/v1-forward-observer-operations.md#december-11-h1-cutoff-readout)

### E533. Reproduce the paper drill from its committed journals

The new offline audit matches the supervisor's order and pre-kill fill
observation to the original intent and both committed restart reads. It
checks the fault sequence, the withheld acknowledgement and the fill
and cash identities. In a fresh fake-broker run it recovered one share
twice and counted one request in the fixture's separate broker ledger.
Fixtures rejected a duplicate request, a conflicting committed recovery
and a partial-fill claim based only on a cancellation with shares.

The pinned paper journal still reported zero intents and zero submission
attempts. The audit reproduced both outcomes without credentials or
network calls. It will verify the locally retained evidence after the
approved broker drill. A separate broker read is needed to confirm the
actual order and fill state.

The private `supervised-paper-local-audit-fn39wpyg/audit.json` has SHA-256
`f25b1f1be7f13bc00e3ae010385c09c8306680b4c42ecde13a3bb88ac2b67780`.
[Audit command](../scripts/audit_paper_recovery_drill.py) · [Operator notes](../reports/v1-forward-observer-operations.md#verify-the-supervised-recovery-journal)

### E534. Cross-check the supervised drill against the paper broker

The optional broker audit makes two read-only observations of the pinned
paper account. A completed local sequence is checked against the order
looked up by client ID, the account order list, fill activities, position,
and cash. The broker evidence can reflect later IOC completion while
preserving the committed fills. A changed terminal state, an extra order,
or inconsistent fills and positions block verification. The audit also
checks that the local journals stayed unchanged during both reads.

On December 6 the authenticated broker preflight verified zero orders,
fills and positions and found no order under the drill's client ID. The
matching local journal had zero intents and submission attempts. The
audit returned `awaiting_submission`. A fixture exercised the completed
broker branch and rejected an extra order, a missing fill and unmatched
exposure. The completed broker branch still needs the supervised
market-hours run against Alpaca paper.

Private `paper-broker-audit-preflight-qo2p4fif/audit.json` has SHA-256
`6249578dabb4d2e081e9503169b6321724fd3c28a4336c60676dedd40c99e95e`.
[Read-only broker audit](../reports/v1-forward-observer-operations.md#verify-the-supervised-recovery-journal)

### E535. Verify which claims edition reported a number

TradingAgents tool calls can cite a field from an earlier result. Our
release claim checker now applies the same idea to seasonally adjusted
jobless claims, with a reference Saturday and a UTC availability cutoff.
The November 25 DOL release first reported 189,000 initial claims for
the week ending November 21. The December 3 release revised that week
to 191,000 and reported 181,000 for the week ending November 28. A
citation to the November release fails when offered for the December
revision, even if the answer gives the correct revised count.
[TradingAgents field references](https://github.com/TauricResearch/TradingAgents/blob/v1.0.2/src/tools/references.ts) · [November 25 DOL release](https://oui.doleta.gov/press/2026/112526.pdf) · [December 3 DOL release](https://oui.doleta.gov/press/2026/120326.pdf)

Seven read-only checks used the existing archive. The prior-week
revision received an insufficient verdict one microsecond before the
archive's recorded local publication and support at the boundary.
The checker rejected the correct count assigned to the wrong week and
verified the separate continuing-claims revision for November 14.
The December 10 prospective edition remained insufficient. A scratch
test also reproduced a field conflict when its second scheduled
receipt became visible. This evidence establishes what the releases
reported at the research cutoff. A C26 decision still needs the
separate archived market inputs and registered decision rules.

```sh
uv run --no-sync python scripts/verify_release_claim.py --edition 2026-12-03 \
  --jobless initial_claims previous_revised --week-ending 2026-11-21 \
  --expected 191000 --history-archive tmpvbebmo68 \
  --as-of 2026-12-06T01:46:36.726155Z \
  --cite '2026-12-03/tmpvbebmo68#initial_claims/previous_revised'
```

The private `jobless-claim-field-replay-1vcwgik6/rehearsal.json` has SHA-256
`e68459338d3c39fd89a9eec28383848f8711c1736545fcacae098c6061478941`.
[C26 operations](../reports/v1-forward-observer-operations.md#prospective-release-research-coverage)

### E536. Carry source disagreements into the C26 opening readout

The 10:00 a.m. Eastern research readout now includes the exact initial
and continuing claims figures and their citations. A reader can trace
each original prior count to its own earlier edition and each revised
prior count to the current one. The published weekly change keeps the
current edition's revised baseline.

Two captures can both reconcile with the prior edition while reporting
different current counts. The release audit now withholds the pair
when such a disagreement becomes visible and identifies the affected
series and fields. It also checks the prior edition's first estimate
across captures. In a rehearsal, a conflict arriving after 10:00
blocked the later view and left the 10:00 readout and earlier market
snapshots intact. A conflict present at the query cutoff blocked the
matched-edition coverage check even when both pairs had reconciled
individually.

The installed observer and release audit both replayed December 24 and
31 before their captures. Each showed 66 pending market samples and
three pending C26 audit components. The two jobs kept their original
calendar triggers. Private
`c26-claims-cutoff-evidence-b9cr13u8/deployment.json` has SHA-256
`31b47f4e38b41aeaac687c7ec1f4d4d3c14ed382c0d7c3999478e3d3d2d01fcc`.
[C26 opening observer](../scripts/observe_ui_claims_market.py) · [Release coverage](../reports/v1-forward-observer-operations.md#prospective-release-research-coverage)

### E537. Count historical dates on both sides of the C26 claims condition

The 2025 Department of Labor archive fixes 46 release dates. The cohort
audit uses each edition's published weekly changes for initial and
continuing claims. Both changes must be strictly positive to qualify.
The comparator includes the other verified pairs. January 2 lacks a
preceding edition inside the archive. November 20 has a reference-week
gap. Both dates remain visible as unmatched. [DOL release archive](https://oui.doleta.gov/unemploy/archive.asp)

| Input coverage | Both increased | Other verified pair |
| --- | ---: | ---: |
| All verified consecutive pairs | 8 | 36 |
| Regular sessions with verified pairs | 8 | 34 |
| Complete 30-minute regular-session IEX opening | 6 | 31 |
| Complete 30-minute regular-session SIP opening | 8 | 34 |
| Complete regular-session opening in both feeds | 6 | 31 |

IEX missed IWM opening minutes on two dates in the both-increased
group, January 23 and May 29. Each feed keeps its own coverage. The
six complete IEX examples are spread across the first three quarters
as 3, 1, and 2. Fourth-quarter coverage includes five complete
regular-session openings in each feed, all in the other group.

These counts support a data and protocol rehearsal. An isolated
release study still requires a historical screen for simultaneous
announcements and a separate, frozen evaluation. The original market
receipt clocks are unknown. This audit uses the recorded historical
REST responses and leaves strategy outcomes unevaluated.

```sh
uv run --no-sync python scripts/audit_c26_historical_openings.py cohort \
  --claims-archive tmp9cl4mf0g --iex-archive tmpv5ypdjtg --sip-archive tmpp5ji0ptz
```

The three archives reproduced the cohort at the last source's local
publication boundary. One microsecond earlier the result was unavailable.
The verification blocked network activity and reads outside the three
selected data archives. Private `c26-2025-input-cohort-afdm5rif/cohort.json`
has SHA-256
`ba11b5c718e75e0058e32c9147536886f031004c2da9670bc6b5cddd5f94a137`.
[C26 cohort audit](../scripts/audit_c26_historical_openings.py)
