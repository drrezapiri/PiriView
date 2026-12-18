# 92.3   Repeat at five tolerances

**Batch exercise 19 · Separate grid spacing from overlap.** Select Case_004 and Case_005. Use the Core mapping and check the three surface measures. Start each run with no pair override.

1. Set **Surface Dice tolerance for this run** to 0 mm. Choose **Run selected cases**. Record both rows and job time.

2. Repeat at 1, 2, 3 and 5 mm. Check **Tolerance (mm)** each time. The control accepts 0–1,000 mm with three decimal places. A specific pair value replaces the global value.

![Figure 311. Independent graph of area fractions. The two rows at each sampled tolerance matched the PiriView results.](../assets/manual/c-311.png)

| Tolerance | Case_004 | Case_005 |
|---|---|---|
| 0 mm | 0.533333 | 0.600000 |
| 1 mm | 0.660000 | 0.600000 |
| 2 mm | 1.000000 | 0.740000 |
| 3 mm | 1.000000 | 0.760000 |
| 5 mm | 1.000000 | 1.000000 |

**Check.** Increasing tolerance admits additional faces. Neither HD nor overlap changes. If a column is flat across all runs, check for a fixed override or an unchanged history selection.

[Review the actual rows](study9204.md) · [Inspect tolerances](study9001.md)
