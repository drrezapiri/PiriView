# 25.9   Measure overlap on a common grid

In [Batch Statistics](batchmetrics.md) a reference defines the comparison lattice. For a numerical check use Truth’s Ramp and Shift’s Shifted ramp. Both are on the Field grid. Each contains 400 positions. Shifting the 10-column block by two columns leaves 8 × 8 × 5 = 320 positions shared.

| Displayed measure | Formula | Result |
|---|---|---|
| True positives (TP) | Shared positions | 320 voxels |
| False positives (FP) | Comparison only | 80 voxels |
| False negatives (FN) | Reference only | 80 voxels |
| Dice | 2TP / (2TP + FP + FN) | 0.80 |
| Intersection over union (IoU) | TP / (TP + FP + FN) | 320 / 480 = 0.6667 |
| Precision | TP / (TP + FP) | 0.80 |
| Recall | TP / (TP + FN) | 0.80 |

These four ratios have no units. Swapping the masks exchanges the meanings of Precision and Recall. A difference in mask volume alone would miss this displacement entirely.

## Geometry and emptiness

For equal native grids with an approved identity mapping compare codes directly. Otherwise a supported reviewed relationship maps comparison labels to reference centres using nearest cells. A missing relationship leaves metrics unavailable. Equal dimensions cannot establish alignment.

With one empty mask Dice and IoU are zero. With both empty, pairwise Dice and IoU are 1 under the recorded agreement convention. Such pairs are counted separately and excluded from foreground macro Dice and IoU. Precision or Recall with a zero denominator is unavailable. An absent surface cannot yield a distance.

[Compare boundaries](surfacescore.md) · [Independent references](verifylab.md) · [Check 12 comparisons](study9904.md)
