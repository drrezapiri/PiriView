# 87.3   Reconstruct a mean from unequal slices

Use **Case_012** from Range.xlsx. This shape narrows abruptly. Verify counts against the NIfTI array. Voxel size is 1 × 1 × 2 mm. The three rows cover all positive Core positions.

| Slice | Count | Mean | Volume mm³ |
|---|---|---|---|
| 5 | 100 | 84.5 | 200 |
| 6 | 100 | 94.5 | 200 |
| 7 | 20 | 96.0 | 40 |
| Combined | 220 | 90.090909 | 440 |

![Figure 300. External spreadsheet view of the PiriView range export. The outlined values show the combined stack first, then individual slices.](../assets/manual/c-300.png)

**Independent check.** Giving each section equal weight yields (84.5 + 94.5 + 96) / 3 = 91.666667. Weighting by valid samples gives (8,450 + 9,450 + 1,920) / 220 = 90.090909. Because all positions are finite and voxel size is constant here, volume weighting gives the same answer.

For missing samples use the intended finite denominator. Across unequal grids, decide whether subjects, sampled positions or physical volumes should carry equal weight. These are different research questions.

[Check exported values](study9706.md) · [Cohort aggregation](study9303.md)
