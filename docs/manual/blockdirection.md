# 115.3   Distinguish excess from missed foreground

Keep Ref on the left. Precision answers “How much of Test is inside Ref?” Recall answers “How much of Ref did Test recover?” Both use TP in the numerator.

| Case | TP | FP | FN | Precision | Recall |
|---|---|---|---|---|---|
| A | 256 | 64 | 64 | 0.8 | 0.8 |
| B | 40 | 0 | 0 | 1 | 1 |
| C | 16 | 0 | 16 | 1 | 0.5 |

![Figure 390. On plane 6 of C, one half of Block is shared. The other half belongs to the reference alone.](../assets/manual/b-slicec.png)

## Work through C

All 16 Focus voxels are in the 32-voxel Block. Precision = TP / (TP + FP) = 16 / 16 = 1. Recall = TP / (TP + FN) = 16 / 32 = 0.5. Dice is 32 / 48 ≈ 0.66667. IoU is 16 / 32 = 0.5.

Reverse just C in a new plan on this identical grid. Precision becomes 0.5 and recall becomes 1. Dice and IoU stay fixed. Preserve the original direction across a cohort.

For each Marker row expect 18 true positives, zero FP and zero FN. A disagreement there is a reason to check case pairing, label identity and geometry.

[Calculate Dice and Jaccard by hand](blockoverlap.md) · [Interpret empty labels and missing results](blockempty.md)
