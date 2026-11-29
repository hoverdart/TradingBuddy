# Opening-model score ranking

Register before computing. Use the saved one-share prediction rows for
the combined and signed-volume models. Within each examined research
split, sort sessions by prediction, breaking ties by date. Divide
the sorted list into five groups of nearly equal size. Compare mean
observed net by group, including zero for expired entries, and report
Spearman rank correlation using average ranks for ties. Use these
groups solely for diagnosis. The decision threshold stays fixed at
zero. No new bars or forward or holdout observations are used.

## Results

Means are one-share net per eligible date, with groups listed from
lowest to highest predicted net.

| Fit | Split | Rank correlation | Group 1 | Group 2 | Group 3 | Group 4 | Group 5 |
|---|---|---:|---:|---:|---:|---:|---:|
| Combined | Exploration | 0.092 | −$0.142 | −$0.109 | −$0.181 | −$0.145 | −$0.025 |
| Combined | Validation | 0.056 | −$0.123 | −$0.202 | −$0.156 | −$0.161 | −$0.030 |
| Signed volume | Exploration | 0.145 | −$0.150 | −$0.149 | −$0.139 | −$0.129 | −$0.035 |
| Signed volume | Validation | 0.037 | −$0.109 | −$0.227 | −$0.159 | −$0.091 | −$0.087 |

The highest scoring fifth had the smallest losses in all four
comparisons. Rank associations were weak, especially in validation,
and each highest-score group still lost money after costs. The
positive-score trades comprise a much smaller subset. This audit
gives no basis for loosening entry eligibility. Reproduce with
`uv run --no-sync python data/v1-opening-score-ranking/audit.py`.
