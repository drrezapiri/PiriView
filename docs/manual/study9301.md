# 93.1   Compare empty and missing labels

**Batch exercise 20 · Distinguish zero from missing.** Use Cases 006–010. Keep both label sidecars beside each map. In **Map labels…** pair Core only and run with all metrics.

1. Inspect **Per-case comparison**. Hover unavailable cells. Compare Cases 006, 007 and 008 with 009, where both structures exist but do not overlap.

2. Inspect 010 separately. Prediction contains Extra and lacks Branch. Record Branch as missing in the study log. Do not pair it with Extra.

![Figure 314. Only Core has a matching target in this example. Extra cannot establish Branch performance.](../assets/manual/c-314.png)

| Case | Dice and IoU | Precision | Recall |
|---|---|---|---|
| 006 only prediction | 0 | 0 | Undefined |
| 007 only reference | 0 | Undefined | 0 |
| 008 both empty | 1 | Undefined | Undefined |
| 009 disjoint | 0 | 0 | 0 |

**Check.** 008 has TP = FP = FN = 0. An absent denominator gives empty_denominator. Distances and Surface Dice are unavailable for 006–008. A missing label cannot be scored by inventing empty voxels. Recover its verified definition or analyse a documented subset.

[Denominators](study9303.md) · [Check unusual results](study9302.md)
