# 93.6   Check the influence of a large structure

This **independent example** uses four of the supplied Core pairs and a hypothetical failed fifth entry. It differs from the complete twelve-case PiriView export.

| Case | TP | FP | FN | Dice |
|---|---|---|---|---|
| 002 large | 1,320 | 120 | 120 | 0.916667 |
| 003 small | 9 | 18 | 18 | 0.333333 |
| 006 empty reference | 0 | 1,000 | 0 | 0 |
| 007 empty prediction | 0 | 0 | 1,000 | 0 |
| Failed | Missing | Missing | Missing | Missing |

On the first two cases mean Dice is 0.625. Pooled Dice is 2,658 / 2,934 = 0.905930. The larger structure dominates. With the two one-sided misses included, mean Dice falls to 0.3125 and pooled Dice to 2,658 / 4,934 = 0.538711. The failed entry contributes neither a zero nor a count.

Adding 008 would add no pooled voxels and would be excluded from macro Dice. Its individual score of 1 must not inflate the macro average. Large background regions can make a raw accuracy seem high even for a missing small target. Inspect positive cases and false positives separately.

[Denominator policy](study9303.md) · [AI study](study9904.md)
