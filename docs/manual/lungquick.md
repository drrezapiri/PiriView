# 64.1   Reconstruct the displayed percentage

**Lung exercise 13 · Verify the fraction.** Start with [exercise 12](lungmake.md). Select Lung perfusion for Study Signal, without edits.

1. Expand **Quick Perfusion Defect**. Check **Selected segmentation**. Wait for Calculating… to clear. Expect **4.5%**.
2. Retrieve counts in [exercise 14](lungstats.md). The physical volume of a voxel is the absolute determinant of the three grid steps. On this orthogonal grid it is 1 × 1 × 2 = 2 mm³.

![Figure 223. Original and the separate three-step result introduced later. Recheck the selected segmentation before recording the percentage.](../assets/manual/l-quick.png)

3. Vdefect = 3,565 × 2 / 1,000 = 7.130 mL. Vnormal = 76,507 × 2 / 1,000 = 153.014 mL. Total classified volume = 160.144 mL.
4. **PD% = 100 × Vdefect / (Vdefect + Vnormal)**. Here 100 × 3,565 / 80,072 = 4.452243%. Quick displays one decimal place. Preserve unrounded counts for comparisons.

The implementation counts the two identified integer codes on one native grid. A shared, constant voxel volume cancels in the ratio. Across different grids add physical volumes after checking overlap and units. Do not pool unequal-volume voxel counts as if interchangeable.

[Exceptional cases](quickedge.md) · [Smaller denominator](coverage.md)
