# Overlap, boundary distance and aggregation

Let T be true positive positions, P false positives and M missed reference positives. PiriView evaluates [overlap on the reference grid](../manual/blocklattice.md). These counts change if you alter the mapping.

| Quantity | Formula and interpretation |
|---|---|
| Dice | 2T / (2T + P + M). Twice the overlap relative to the sum of both sizes. |
| Jaccard or IoU | T / (T + P + M). Shared fraction of the union. |
| Precision · Recall | T / (T + P) and T / (T + M). Reversing the pair exchanges these meanings. |
| Surface Dice | Sum face areas within tolerance divided by total face area in both directions. State tolerance in mm. |
| HD100 · HD95 | Maximum and linearly interpolated 95th percentile of the combined two-way nearest face-centre distances in mm. Each distance has equal weight for HD95. |

[Case_001](../manual/study9101.md) gives T = 800, P = 100 and M = 200. Dice is 0.842105 and Jaccard 0.727273. For a [pooled score](../manual/blockmicro.md) sum counts first. For an equal-case summary average available case scores. Report contributing cases separately.

Both defined masks empty gives Dice and IoU of one. Precision or recall with no denominator is unavailable. Boundary measures require two surfaces. A missing class, geometry failure or exceeded limit needs its own reason. [Surface definitions](../manual/study9202.md) explain why no average surface distance can be recovered from HD95.
