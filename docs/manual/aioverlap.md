# 150.2   Interpret errors in the correct direction

Read **Per-case comparison**. Select Case_001 Core. Compare with the [column diagram](aireview.md). Each column contributes 10 rows × 10 slices. Eight shared columns give 800 true positives. One extra gives 100 false positives and two missed give 200 false negatives.

![Figure 478. Enlarged count and direction columns from the original synthetic comparison. The prediction is the comparison operand.](../assets/manual/a-counts.png)

| Measure | Substitution and interpretation |
|---|---|
| Dice | 2 × 800 / (1,000 + 900) = 0.842105. Symmetric overlap. |
| IoU or Jaccard | 800 / (800 + 100 + 200) = 0.727273. Intersection divided by union. |
| Precision | 800 / 900 = 0.888889. What fraction of proposed foreground is supported? |
| Recall | 800 / 1,000 = 0.800000. What fraction of true foreground was found? |

Swapping operands preserves overlap but exchanges precision and recall. A predictor that always chooses background can agree with many voxels while missing every positive. Report foreground support, missing classes and failure counts alongside ratios. For multiple models, hold the subjects, reference versions, label definitions and evaluation rule constant.

[Match subjects, visits and labels](aieval.md) · [Interpret millimetres and missing structures](aisurface.md)
