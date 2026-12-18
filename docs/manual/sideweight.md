# 69.2   Weight by classified volume

![Figure 248. Right, Left and both labels. The regions differ in size as well as in their low-value pattern.](../assets/manual/l-side.png)

| Selection | Defect n | Normal n | Total mL | PD% |
|---|---|---|---|---|
| Right | 3,080 | 43,916 | 93.992 | 6.5537 |
| Left | 485 | 32,591 | 66.152 | 1.4663 |
| Both | 3,565 | 76,507 | 160.144 | 4.4522 |

Right contributes 6.160 mL defect and Left contributes 0.970 mL. Sum the defect volumes and divide by the sum of the classified volumes. Multiply by 100. The larger side contributes more weight.

**Combined PD% = 100 × (6.160 + 0.970) / (93.992 + 66.152) = 4.4522%.** The simple mean of the regional percentages is about 4.0100%. It gives the smaller side too much weight for a combined-volume question.

Only add disjoint regions measured under consistent conditions. Overlapping masks double-count shared positions. Different support at a mask edge or a shape operation across the union can also break additivity. Compare the union directly and check both sums before reporting.

[Regional workflow](sides.md) · [Unequal coverage](coverage.md)
