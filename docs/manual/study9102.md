# 91.2   Interpret the seven overlap metrics

For a valid pair, let A be foreground reference voxels, B comparison voxels and N the number of reference-grid positions. Counts are in voxels. All four ratios are unitless and range from 0 to 1. See [the formula table](study9101.md).

| Column | Meaning and direction |
|---|---|
| TP | Shared positives, 0 to min(A,B). More coverage is better at fixed size. |
| FP | Comparison only, 0 to N − A. Lower is better. |
| FN | Reference only, 0 to A. Lower is better. |
| Dice | Twice the intersection over the summed sizes. Higher is better. |
| IoU | Jaccard similarity, intersection over union. Higher is better. |
| Precision | Fraction of predicted positives supported by reference. Higher is better. |
| Recall | Sensitivity, fraction of reference positives detected. Higher is better. |

Specificity, FP and FN physical volumes, absolute and relative volume differences are not separate comparison columns. On the common Case_001 grid an **external** check gives FP volume 200 mm³, FN volume 400 mm³, absolute volume difference 200 mm³ and signed change relative to Reference −10%. A zero reference volume makes that percentage undefined.

If geometry or calculation fails, preserve the reason or failed status. Do not apply [empty-mask conventions](study9301.md) to missing inputs.
