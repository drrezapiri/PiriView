# 65.1   Repeat seven threshold runs

**Lung exercise 15 · Change one parameter.** Start from the uncropped Study Signal, Sides both, original alignment. For detailed counts use [exercise 14](lungstats.md). All thresholds here are arbitrary teaching values.

1. Set each Cutoff below in order. Generate once per row. Identify each new result and record both counts before advancing. Do not apply a package.
2. In every row total classified count = **80,072** and total volume = **160.144 mL**. Multiply each count by 0.002 mL. Compare with Checks.json.

| Cutoff | Defect | Normal | Low mL | High mL | PD% |
|---|---|---|---|---|---|
| 10 | 571 | 79,501 | 1.142 | 159.002 | 0.7131 |
| 15 | 2,546 | 77,526 | 5.092 | 155.052 | 3.1796 |
| 19.5 | 3,061 | 77,011 | 6.122 | 154.022 | 3.8228 |
| 20 | 3,565 | 76,507 | 7.130 | 153.014 | 4.4522 |
| 20.5 | 4,067 | 76,005 | 8.134 | 152.010 | 5.0792 |
| 25 | 4,649 | 75,423 | 9.298 | 150.846 | 5.8060 |
| 30 | 4,649 | 75,423 | 9.298 | 150.846 | 5.8060 |

![Figure 224. Actual generated labels at 10, 20 and 30. The ring expands while the central high area remains green.](../assets/manual/l-sweep.png)

3. If totals move, restore the same mask, source and alignment. If the same counts recur, check the selected identity as well as the distribution.

[Read the curve](sweepplot.md) · [Independent check](lungverify.md)
