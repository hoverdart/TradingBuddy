# Opening model trained on filled entries

Register before fitting. Train the ten-feature, stop-aware ridge
model on only those 2022–2024 opportunities with a simulated fill.
Use the existing capital and cost assumptions. A posted order that
expires has zero modelled net. Since multiplying conditional net
by a positive probability of fill preserves its sign, use the
positive conditional-net score as the decision rule without adding
a separate fill model.

Retain all eligible evaluation dates and count expired entries at
zero. Require positive one-share net and better net per eligible date
than always attempt in exploration and validation before portfolio
replay. Keep later, forward and original holdout data outside scope.

The screen passed at +$0.20 on nine exploration trades and +$0.44 on
one validation trade. Register the unchanged portfolio runner and
independent $1,000 accounts. Require positive net, higher net per trade
than always attempt, and no terminal halt in both splits.

## Results

The fit used 468 filled training opportunities, excluding 27 expiries.
The portfolio finished at −$1.58 on nine exploration trades and
+$1.82 on one validation trade. Both accounts completed without a
halt. The additional exploration attempt on March 7, 2025 produced
the entire deterioration versus the original portfolio. Validation
matched the original exactly. The challenger failed the exploration
gate. The fit and replay are under
`data/v1-opening-fill-conditional-model/`.
