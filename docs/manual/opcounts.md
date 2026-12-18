# 67.6   Audit all eight individual steps

**Exercise 17 checkpoint.** Each row starts with the same 3,565 low voxels, 7.130 mL and 4.4522%. Radius or sigma is 2 mm, removal uses 60 mm³, filling is unlimited. Total volume stays 160.144 mL across 80,072 classified centres.

| Operation | Low n | High n | Low mL | PD% | Pieces |
|---|---|---|---|---|---|
| Original | 3,565 | 76,507 | 7.130 | 4.4522 | 5 |
| Erode | 1,304 | 78,768 | 2.608 | 1.6285 | 6 |
| Dilate | 6,185 | 73,887 | 12.370 | 7.7243 | 5 |
| Opening | 2,714 | 77,358 | 5.428 | 3.3894 | 5 |
| Closing | 3,934 | 76,138 | 7.868 | 4.9131 | 5 |
| Fill holes | 3,636 | 76,436 | 7.272 | 4.5409 | 5 |
| Remove small | 3,520 | 76,552 | 7.040 | 4.3960 | 2 |
| Keep largest | 3,065 | 77,007 | 6.130 | 3.8278 | 1 |
| Smooth | 3,118 | 76,954 | 6.236 | 3.8940 | 2 |

**Pieces** counts six-connected defect components in the independent array calculation. Normal volume equals High n × 0.002 mL. For example, Erode yields 157.536 mL normal. A smaller volume can have more pieces if a bridge breaks.

For each row compare the entire saved integer array as well as the sum. A translation can preserve both class counts while moving every border. If a row disagrees check True 3D, parent ID, spacing and exact parameter units.

[Reproduce independently](lungverify.md) · [Order comparison](orderlung.md)
