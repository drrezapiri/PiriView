# 91.1   Count agreement by hand

**Batch exercise 17 · Check the seven overlap values.** Use the Case_001 Core pair and the saved comparison, or reproduce [exercise 15](study8901.md).

1. Confirm the same 10 × 10 cross-section. Reference spans columns 5…14, Prediction 7…15 in zero-based file coordinates. Eight columns overlap. The denominators are 1,000 and 900.

2. Under **Reported metrics** retain dice, iou, precision, recall, tp_count, fp_count and fn_count. Run and check **Per-case comparison**.

![Figure 309. PiriView reports intersections and one-sided errors beside the ratios. Verify the reference direction.](../assets/manual/c-309.png)

| Column | Independent formula | Recorded |
|---|---|---|
| TP | 8 × 10 × 10 | 800 |
| FP | 900 − TP | 100 |
| FN | 1,000 − TP | 200 |
| Dice | 2TP / (2TP + FP + FN) | 0.842105 |
| IoU | TP / (TP + FP + FN) | 0.727273 |
| Precision | TP / (TP + FP) | 0.888889 |
| Recall | TP / (TP + FN) | 0.800000 |

**Check.** All seven matched the independent calculation. If FP reads 200, check direction. If Dice reads 1, verify the label and case.

[Metric limits](study9102.md) · [Empty masks](study9301.md)
