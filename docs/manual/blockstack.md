# 110.3   Read one stack and its individual slices

Choose **Slice range + per-slice table**, **Axial**, first 5 and last 8. Both endpoints count. Keep the Per-slice table enabled during [export](blockexport.md). Select CSV tables in ZIP for this exercise.

![Figure 371. A stack spanning four native planes, with a row set for each plane.](../assets/manual/b-stack.png)

| Axial slice | A mean | B mean | C mean |
|---|---|---|---|
| 5 | 101.5 | 195 | 294.5 |
| 6 | 111.5 | 205 | 304.5 |
| 7 | 121.5 | Empty | Empty |
| 8 | 131.5 | Empty | Empty |

Filter **results_long.csv** by Scope. Separate the stack total from the four plane results. Adding both counts the data twice. In B and C the last planes exist but contain no Block. The mean is unavailable with reason **empty region**.

For the stack mean, sum each plane mean times its finite count and divide by the total finite count. B gives (195 × 20 + 205 × 20) / 40 = 200. Entering zeros for the two empty planes gives a misleading 100.

[Measure a single native plane](blockslice.md) · [Reconcile positions, coverage and values](blockcoverage.md)
